# PowerLog

**Know when the power is on.** A shared live power status (EDL / generator / no power)
for university students living in apartment buildings in Beirut.

Team **M2H**: Mohammad Itani, Hassan Dwedar, Hussein Haydar. Special Topics, Project 2.

## The problem
Power in a Beirut apartment building switches between EDL, the neighbourhood generator,
and nothing. Students miss the window to charge laptops and study because the only
information is scattered building WhatsApp messages.

## The one core feature
One tap to report the building's power status; one glance to see the current status,
when it last changed, and today's history (with today's date). History is cleared every
night at midnight. See [`.claude/agents/pitch.pdf`](.claude/agents/pitch.pdf).

## Live product
**https://powerlog-8rcm.onrender.com**

Open it on a phone or laptop, type your city, street and building name (or open the demo building),
and tap EDL / Generator / No power. Usage counts (no names): `/stats`.

> Free hosting note: the app sleeps after 15 minutes without visitors; the first visit
> after that takes about a minute while it wakes up. Reports are saved in a database
> (Postgres on Neon), so nothing is lost when it sleeps or redeploys.

## Run it locally
```bash
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q                 # 26 tests, one per acceptance criterion (A1-A26)
uvicorn powerlog.main:app --reload  # then open http://127.0.0.1:8000
```

## Deploy (Render, free plan)
New -> Web Service -> connect this repo, then:
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn powerlog.main:app --host 0.0.0.0 --port $PORT`
- Instance type: Free. Every push to `main` redeploys automatically.
- Environment variable `DATABASE_URL`: the connection string of a free Neon Postgres
  database (neon.com). Without it the app uses a local SQLite file, which Render erases.

## Repository
| Path | What it is |
| :--- | :--- |
| `SPEC.md` | Requirements (R1-R13) and acceptance criteria (A1-A26) |
| `DESIGN.md` | Data model, screens, API, file layout |
| `powerlog/main.py` | The app (FastAPI) |
| `CLAUDE.md` | Instructions for Claude Code |
| `.claude/agents/` | The 4 Milestone 1 deliverables: `pitch.pdf` and the architect, tester and reviewer agents |
| `tests/` | `test_api.py`: one test per acceptance criterion (A1-A26) |
| `AI_USE.md` | AI usage log |

## Status
- Milestone 1: pitch, SPEC draft, CLAUDE.md, AI_USE.md and 3 agent drafts.
- Milestone 2 (Live v1): working app, 13 acceptance tests, deployed on Render.
- Milestone 3: reviewer/tester/architect agents used, abuse limits, usage counter, city/street/building, WhatsApp share, Arabic/English, hours per status, and 2 changes from real user feedback (clear Arabic button, power-changed alert); 26 acceptance tests.

## Known limitation
The power-changed alert (R13) only works while the building page is open: the page checks every 30 seconds, and the phone stops the script when the tab is closed. Vibration works on Android only. Real push notifications are future work. Found by Hussein Haydar during team testing.


