# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project
PowerLog (Team M2H, Special Topics Project 2): a shared live power status for
apartment buildings in Beirut. Users are university students. One core feature:
a student reports EDL / GENERATOR / NONE for their building with one tap, and
everyone in that building sees the current status, when it last changed, and
today's timeline.

- `SPEC.md`: the requirements (R1-R12) and acceptance criteria (A1-A25). Source of truth.
- `DESIGN.md`: data model, screens, API and file layout (the architect's output).
- `powerlog/main.py`: the FastAPI app. `tests/test_api.py`: one test per criterion.
- `.claude/agents/`: the one-page pitch (`pitch.pdf`) and the three agents: architect
  (writes DESIGN.md), tester (runs tests, read-only), reviewer (read-only review).
- `AI_USE.md`: log of AI use, required by the course.

## Stack
Python 3.10+, FastAPI, uvicorn, pytest with FastAPI TestClient, tzdata (Beirut time).
Database: Postgres on Neon via the `DATABASE_URL` environment variable (set on Render, never
committed); local runs and tests use SQLite.
Live on Render (free plan): https://powerlog-8rcm.onrender.com, redeployed on every push to `main`.

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q                 # 25 passed
uvicorn powerlog.main:app --reload  # http://127.0.0.1:8000
```

## Rules
- Build only what SPEC.md asks for. Anything else goes under "Not in version 1".
- Plan first (architect agent -> DESIGN.md), then code.
- One test per acceptance criterion, named test_A1_..., test_A25_...; expected values
  come from SPEC.md, never from the code. If a test fails, fix the code, not the test.
- Escape any user text shown in HTML.
- Small commits with clear messages; push at the end of every work session.
- Add a row to AI_USE.md whenever AI produces a meaningful part of the work.
