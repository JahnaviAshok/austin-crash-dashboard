"""A stand-in for the AI, so the tests are free, fast and always the same."""
import json
from types import SimpleNamespace

from analyst.agents import Plan, Query, Review
from analyst.llm import LLM

GOOD_SQL = "SELECT road, SUM(is_serious) AS serious_crashes FROM crashes WHERE road <> 'Other road' GROUP BY road ORDER BY 2 DESC LIMIT 5"


def plan(decision="answer", message="", chart="bar"):
    return Plan(decision=decision, message=message, meaning="Counting serious crashes on each named road.", steps=["Count them"], chart=chart)


def query(sql=GOOD_SQL):
    return Query(sql=sql)


def passed(answer="I-35 has the most serious crashes."):
    return Review(verdict="pass", problem="", answer=answer)


def rejected(problem="It counts all crashes, not serious ones."):
    return Review(verdict="fix", problem=problem, answer="")


class FakeClient:
    """Acts like the Anthropic client and gives back the replies it was handed, in order."""

    def __init__(self, *replies, stop_reason="end_turn"):
        self.replies, self.stop_reason, self.requests = list(replies), stop_reason, []
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **request):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        text = reply if isinstance(reply, str) else json.dumps(reply.model_dump())
        usage = SimpleNamespace(input_tokens=1000, output_tokens=500, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=self.stop_reason, usage=usage)


def fake_llm(*replies, max_usd=1.0, **options):
    return LLM("claude-opus-5-6", client=FakeClient(*replies, **options), max_usd=max_usd)
