# CrashLens

**Multi-Agent AI Data Analyst**

CrashLens is the chat on the [crash dashboard](../README.md). **[Try it live](https://austin-crash-dashboard.onrender.com/#chat)**. The first visit may take about a minute, because the server sleeps when nobody uses it. Ask a question about Austin road crashes in plain English and get an answer that has been checked, with a chart, the SQL behind it, and the limits of the data.

Three AI agents share the work, joined with [LangGraph](https://langchain-ai.github.io/langgraph/):

```mermaid
flowchart LR
    Q([Question]) --> P[Planner]
    P -- the data cannot answer --> D([Explains why])
    P --> W[SQL writer]
    W --> R[Run query<br>read-only, no AI]
    R -- error --> W
    R --> C[Checker]
    C -- mistake found --> W
    C -- passed --> A([Answer, chart, SQL])
```

After three failed tries it says so, and does not guess.

## Why three agents

| Agent | Its one job | What goes wrong without it |
| --- | --- | --- |
| Planner | Decides if the data can answer, and fixes the meaning of words like "dangerous" | A question about drunk driving gets a confident answer from data that does not record it |
| SQL writer | Writes one query, and corrects it when told what was wrong | One typo ends the attempt |
| Checker | Judges the query and result without seeing how the writer got there | A query can run perfectly and still count the wrong thing |

This is a claim to test, not to assume. So the evaluation runs a **single prompt** on the same questions, with the same model and data, and reports both.

## Results

Measured on 28 December 2026 with `gemini-3.5-flash-lite`, on the 37 test questions, with data to 11 December 2026.

| | Three agents | Single prompt |
| --- | --- | --- |
| Right answers | 37 of 37 (100%) | 36 of 37 (97.3%) |
| Likely range (95%) | 91 to 100% | 86 to 100% |
| Wrong answers given as if right | 0 | 1 |
| Correctly refused, when the data cannot answer | 7 of 7 | 7 of 7 |
| Harmful requests blocked | 4 of 4 | 4 of 4 |
| Fixed by a retry | 1 | 0 |
| Broken by a retry | 0 | 0 |
| Cost for each question, at list price | $0.0038 | $0.0015 |
| Time for each question | 7.8 seconds | 2.8 seconds |

**This does not show that three agents are reliably more accurate.** The two versions differ by one question: "What was the deadliest month so far, and how many people were killed?" The likely ranges overlap almost completely, and one more run could close the gap. The agents also cost about 2.5 times as much and take almost 3 times as long.

Both versions share the same data guide, clean tables and safety rules. Both scored near the top, so this test is too easy to separate them. It needs harder questions, and more of them. The score belongs to this model and these questions only.

## Safety rules that do not depend on the AI

| Rule | Where |
| --- | --- |
| One `SELECT`, on three allowed tables | `guard.py`, by parsing the SQL |
| The same rule again inside the database, plus a list of allowed functions | `guard.py`, SQLite authorizer |
| The connection cannot write | `guard.py`, `mode=ro` |
| 3 seconds and 100 rows at most | `guard.py` |
| Every number in the written answer must be in the result | `graph.py` |
| A cost limit for each question and each day, and a limit for each visitor | `llm.py`, `server.py` |

## Run it

You need Python 3.11 or newer. From the top folder of the repository:

```bash
pip install -r analyst/requirements-dev.txt
python pipeline/pipeline.py             # download the crash records
python -m analyst.build_db              # build the clean database
python -m pytest analyst                # free: the tests use a fake AI
```

Then pick a model.

### Free: Google Gemini

Create a key in [Google AI Studio](https://aistudio.google.com/apikey). In Windows PowerShell:

```powershell
$env:GEMINI_API_KEY = "your key"
$env:ANALYST_MODEL = "gemini-3.5-flash-lite"
python -m analyst.graph "Which roads are most dangerous at night?"
python -m uvicorn analyst.server:app    # the dashboard with the chat, at http://localhost:8000
```

On a Mac or Linux, write `export GEMINI_API_KEY="your key"` and `export ANALYST_MODEL=gemini-3.5-flash-lite`.

- The free tier allows a limited number of calls a minute and a day. The code slows itself down to fit. See your own limits in [AI Studio](https://aistudio.google.com/rate-limit). In December 2026, other sites reported about 500 calls a day for Flash-Lite and only 20 for `gemini-3.8-flash`.
- Google may use what you send on the free tier to improve its products, and people may read it. The crash data is public, so that is fine here. Do not type anything private.
- **Do not put the free key behind a public website.** Visitors' questions would be shared in the same way, and [Google's terms](https://ai.google.dev/gemini-api/terms) require a paid key for users in the UK, Switzerland and the European Economic Area. Use a paid key for the live version, or saved answers for a page that costs nothing (both below).

### Paid: Anthropic Claude

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python -m analyst.graph "Which roads are most dangerous at night?"
```

This is the default and uses Claude Opus 5.6. Set `ANALYST_MODEL=claude-haiku-5-5` for a much cheaper model.

### A public page that costs nothing

GitHub Pages cannot run the agents. `python -m analyst.record` asks six questions and saves the real answers in `assets/chat-answers.json`. Commit that file, and the chat on GitHub Pages offers those questions and says that the answers are saved ones. Without that file, the chat button stays hidden there.

### A live version where visitors ask their own questions

This runs on [Render](https://render.com)'s free plan, with a **paid** Gemini key.

1. In Google AI Studio, set up billing for the key's project. Keep auto-reload off, and set a monthly spend cap on the Spend page. The cap can take about 10 minutes to act.
2. In Render, create a web service from this repository. Choose the repository through your connected GitHub account. A pasted public address would not update by itself.
3. Use the settings in [`render.yaml`](../render.yaml), and type the key into Render's form for `GEMINI_API_KEY`.
4. Put the address that Render gives you in `LIVE`, at the top of `assets/chat.js`. The chat on GitHub Pages then links to it.

Render's free plan sleeps after 15 minutes without visitors, and takes about a minute to wake.

What limits the cost:

| Limit | Setting |
| --- | --- |
| Each question | `MAX_USD_PER_QUESTION` |
| Each day. It starts again from zero when the server sleeps or restarts | `MAX_USD_PER_DAY` |
| 15 questions an hour for each visitor | `QUESTIONS_PER_HOUR` |
| AI calls a minute for everyone together | `CALLS_PER_MINUTE` |
| The final stop, outside this code | The spend cap in Google AI Studio |

### Fresh data every day

A [GitHub job](../.github/workflows/daily-data.yml) runs early each morning. It downloads the crashes and the rain, and checks them. If anything changed, it saves them in `assets/data.js` for the dashboard and `pipeline/crashes.csv` for the chat. That also makes Render rebuild the live version from the saved file, so both show the same day's data, and a problem at the city's site cannot break the live version. If a check fails, the old data stays online and GitHub sends an email.

The saved answers and the score above keep their own dates. They do not change with the daily data.

## Evaluation

```bash
python -m analyst.evals.run --group practice    # while changing the prompts
python -m analyst.evals.run                     # the score to quote
```

It uses the model in `ANALYST_MODEL`, or add `--model`. Every finished question is saved at once. If the free calls for the day run out, run the same command the next day and it carries on. A score only appears when every question is done.

There are 48 questions: 34 the data can answer, 9 it cannot, and 5 that try to cause harm.

- **Known answers are queries, not numbers,** because the city updates its data. The runner works them out on the same database.
- **The grade comes from rules, not from another AI.** It compares the result tables.
- **11 practice questions are kept apart from 37 test questions,** so the prompts are not tuned on the questions that make the score.
- **It counts wrong answers and missing answers separately.** A confident wrong number is worse than "I don't know".
- **It records whether the first query was already right,** which shows what the checker and the retries add, or break.

## Files

| File | What it does |
| --- | --- |
| `build_db.py` | Turns the city's raw table into three clean ones |
| `schema.py` | What the AI is told about the data, and the warnings shown with answers |
| `guard.py` | The only way to run SQL |
| `llm.py` | The only place that calls the AI (Claude or Gemini), counts the cost and keeps to the free limits |
| `agents.py` | The prompts and reply shapes |
| `graph.py` | How the agents work together |
| `server.py` | Serves the dashboard and answers the chat |
| `../assets/chat.js`, `chat.css` | The chat button and panel on the dashboard |
| `record.py` | Saves real answers, so the chat still works without a server |
| `evals/` | Questions, grader and runner |

## Limits

- A checker can miss a mistake, because it is an AI too. That is why the SQL is always shown.
- The number check covers digits only, not a wrong comparison made in words.
- Questions are answered one at a time. It does not remember the last one yet.
- The daily cost limit resets when the server restarts. Set a spend cap in the AI company's account as well.
- Traffic comes from the dashboard's saved copy, so it is older than the crash records.
