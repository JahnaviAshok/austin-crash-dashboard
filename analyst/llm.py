"""The only file that talks to an AI model. It returns checked data, counts the cost and respects the limits.

Two companies' models work: Claude (Anthropic) and Gemini (Google, which has a free tier). ANALYST_MODEL picks one.
"""
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass

from pydantic import ValidationError

# Per model: US dollars per million tokens for (input, output, input read from the cache), and calls per minute.
# Checked December 2026: platform.claude.com/docs/en/about-claude/pricing and ai.google.dev/gemini-api/docs/pricing
# Google's free tier charges nothing, so for Gemini these prices show what the same work would cost on a paid key.
# The calls per minute stay just under Google's free limits. None means we do not slow down.
MODELS = {
    "claude-opus-5-6": ((4.00, 20.00, 0.20), None),
    "claude-sonnet-5-6": ((2.00, 10.00, 0.10), None),
    "claude-haiku-5-5": ((0.10, 0.50, 0.01), None),
    "gemini-3.5-flash-lite": ((0.30, 2.50, 0.03), 12),
    "gemini-3.8-flash": ((1.50, 7.50, 0.15), 4),
}
MODEL = os.environ.get("ANALYST_MODEL", "claude-opus-5-6")
MAX_OUTPUT_TOKENS = 8000  # includes the model's own thinking
MAX_USD_PER_QUESTION = float(os.environ.get("MAX_USD_PER_QUESTION", "0.25"))


class LLMError(Exception):
    """The model gave no usable reply."""


class OverBudget(LLMError):
    """This question has already spent its allowance."""


class OutOfQuota(LLMError):
    """The free calls for today are used up. Trying again today will not help."""


@dataclass
class Reply:
    """What both companies' replies are turned into."""
    text: str
    problem: str  # why the reply is not usable, or empty
    new_input: float
    cached_input: int
    output: int


def ask_claude(client, model, instructions, message, reply_type):
    import anthropic
    try:
        client = client or anthropic.Anthropic(timeout=90)
        reply = client.messages.create(
            model=model,
            max_tokens=MAX_OUTPUT_TOKENS,
            # The instructions never change, so the API can cache them and charge less for repeats
            system=[{"type": "text", "text": instructions, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": message}],
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": anthropic.transform_schema(reply_type)},
            },
        )
    except anthropic.AnthropicError as error:
        raise LLMError(f"The AI service returned an error: {type(error).__name__}") from error
    except TypeError as error:  # this is how the SDK says that it found no key
        if "authentication" not in str(error):
            raise
        raise LLMError("No API key was found. Set ANTHROPIC_API_KEY first.") from error
    usage = reply.usage
    return Reply(
        text=next((block.text for block in reversed(reply.content) if block.type == "text"), ""),
        problem="" if reply.stop_reason == "end_turn" else str(reply.stop_reason),  # such as a refusal
        new_input=usage.input_tokens + 1.25 * (usage.cache_creation_input_tokens or 0),  # saving to the cache costs 25% more
        cached_input=usage.cache_read_input_tokens or 0,
        output=usage.output_tokens,
    )


def ask_gemini(client, model, instructions, message, reply_type, tries=4):
    import httpx
    from google import genai
    from google.genai import errors, types
    if not client:
        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            raise LLMError("No API key was found. Set GEMINI_API_KEY first.")
        busy = types.HttpRetryOptions(attempts=4, http_status_codes=[500, 502, 503, 504])  # Google's side is overloaded
        client = genai.Client(http_options=types.HttpOptions(timeout=90_000, retry_options=busy))
    config = types.GenerateContentConfig(
        system_instruction=instructions,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        thinking_config=types.ThinkingConfig(thinking_level="medium"),
        response_mime_type="application/json",
        response_json_schema=reply_type.model_json_schema(),
    )
    try:
        reply = client.models.generate_content(model=model, contents=message, config=config)
    except errors.APIError as error:
        if error.code != 429:
            raise LLMError(f"The AI service returned an error: {error.code}. {str(error.message)[:200]}") from error
        details = str(error.details)
        if "PerDay" in details:
            raise OutOfQuota("Today's free Gemini calls are used up. They come back at midnight Pacific time.") from error
        if tries <= 1:
            raise LLMError("Gemini is still asking us to slow down. Try again in a few minutes.") from error
        wait = re.search(r"'retryDelay': '(\d+)", details)
        time.sleep(min(int(wait.group(1)) + 1, 60) if wait else 30)
        return ask_gemini(client, model, instructions, message, reply_type, tries - 1)
    except httpx.HTTPError as error:  # the connection failed
        raise LLMError(f"The AI service could not be reached: {type(error).__name__}") from error
    usage, reason = reply.usage_metadata, reply.candidates[0].finish_reason if reply.candidates else "blocked"
    cached = usage.cached_content_token_count or 0
    return Reply(
        text=reply.text or "",
        problem="" if reason == types.FinishReason.STOP else str(getattr(reason, "value", reason)),
        new_input=(usage.prompt_token_count or 0) - cached,
        cached_input=cached,
        output=(usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0),
    )


class Pace:
    """Lets at most `per_minute` calls start in any 60 seconds. All questions share it."""

    def __init__(self, per_minute):
        self.per_minute, self.lock, self.starts = per_minute, threading.Lock(), deque()

    def wait(self):
        """Wait for a turn. Returns the seconds waited."""
        begin = time.monotonic()
        while True:
            with self.lock:
                now = time.monotonic()
                while self.starts and now - self.starts[0] >= 60:
                    self.starts.popleft()
                if len(self.starts) < self.per_minute:
                    self.starts.append(now)
                    return now - begin
                pause = 60 - (now - self.starts[0])
            time.sleep(pause)


# A paid key allows more calls than the free limits above, so the live version sets CALLS_PER_MINUTE higher
PACES = {model: Pace(int(os.environ.get("CALLS_PER_MINUTE") or per_minute)) for model, (_, per_minute) in MODELS.items() if per_minute}


class LLM:
    """Make a new one for each question. `spent` is the cost of that question so far."""

    def __init__(self, model=MODEL, client=None, max_usd=MAX_USD_PER_QUESTION):
        if model not in MODELS:
            raise ValueError(f"No price is listed for {model}, so its cost cannot be capped. Add it to MODELS in llm.py.")
        self.model, self.client, self.max_usd = model, client, max_usd
        self.spent, self.calls, self.waited, self.out_of_quota = 0.0, 0, 0.0, False

    def ask(self, instructions, message, reply_type):
        """Send one message and return a reply_type object. The API is told to answer in exactly that shape."""
        if self.spent >= self.max_usd:  # checked before each call, so one question can overshoot by one call at most
            raise OverBudget(f"This question reached its ${self.max_usd:.2f} limit.")
        if self.model in PACES:
            self.waited += PACES[self.model].wait()
        send = ask_gemini if self.model.startswith("gemini") else ask_claude
        try:
            reply = send(self.client, self.model, instructions, message, reply_type)
        except OutOfQuota:
            self.out_of_quota = True
            raise
        (price_in, price_out, price_cached), _ = MODELS[self.model]
        self.calls += 1
        self.spent += (reply.new_input * price_in + reply.cached_input * price_cached + reply.output * price_out) / 1_000_000
        if reply.problem:
            raise LLMError(f"The AI stopped early: {reply.problem}")
        try:
            return reply_type.model_validate_json(reply.text)
        except ValidationError as error:
            raise LLMError("The AI's reply was not in the expected shape.") from error
