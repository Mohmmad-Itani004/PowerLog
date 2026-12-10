# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project
PowerLog (Team M2H, Special Topics Project 2): a shared live power status for
apartment buildings in Beirut. Users are university students. One core feature:
a student reports EDL / GENERATOR / NONE for their building with one tap, and
everyone in that building sees the current status, when it last changed, and
today's timeline.

- `SPEC.md`: the requirements (R1-R5) and acceptance criteria (A1-A8). Source of truth.
- `docs/pitch.pdf`: the one-page pitch (problem, user, core feature, 10 users).
- `.claude/agents/`: architect (writes DESIGN.md), tester (runs tests, read-only),
  reviewer (read-only review).
- `AI_USE.md`: log of AI use, required by the course.

## Stack (planned)
Python 3.10+, FastAPI, uvicorn, pytest with FastAPI TestClient.

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
python -m pip install fastapi uvicorn httpx pytest
python -m pytest -q
```

## Rules
- Build only what SPEC.md asks for. Anything else goes under "Not in version 1".
- Plan first (architect agent -> DESIGN.md), then code.
- One test per acceptance criterion, named test_A1_..., test_A8_...; expected values
  come from SPEC.md, never from the code. If a test fails, fix the code, not the test.
- Escape any user text shown in HTML.
- Small commits with clear messages; push at the end of every work session.
- Add a row to AI_USE.md whenever AI produces a meaningful part of the work.
