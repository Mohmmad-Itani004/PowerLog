# PowerLog - DESIGN (v1)

Design for `SPEC.md` R1-R5. Built with FastAPI; one Python package, in-memory store.

## 1. Data model
- **Report**: `id` (int, 1, 2, 3...), `building_id` (str), `status` (`EDL` | `GENERATOR` | `NONE`),
  `reported_at` (time-zone aware datetime, Asia/Beirut).
- **Store**: one list of reports in arrival order, a global id counter, and a lock.
  At most 50,000 reports are kept (oldest dropped) so memory cannot grow without limit.
- A **change** is a report whose status differs from the previous report of the same building.
  "since" (R3) and the timeline (R4) are both computed from the changes.
- **Daily reset:** before every read or write, reports from earlier days (Beirut date) are
  deleted, so history starts fresh at midnight (R4, A10).

## 2. Screens
- `/` (home): a box to type the building's name and open its page; a link to the `demo` building.
  The name is turned into a valid code (lower case, spaces become "-", other characters removed),
  so "Ghalayini Building" and "ghalayini building" open the same page.
- `/buildings/{id}` (R5, phone first): today's date (dd/mm/yyyy), current status in large
  text, "since" time, today's history, three large buttons (EDL / Generator / No power).
  Refreshes every 30 s.
  With no reports yet it shows "No reports yet" so the first student can report.

## 3. API / functions
| Endpoint | Input | Output | Errors |
| :--- | :--- | :--- | :--- |
| `POST /buildings/{id}/reports` | `{"status": ...}` | 201 + report (`id`, `building_id`, `status`, `reported_at`) | 422 bad id or status |
| `GET /buildings/{id}/status` | - | `{building_id, status, since}` | 404 no reports, 422 bad id |
| `GET /buildings/{id}/timeline` | - | `[{status, at}, ...]` today's changes, oldest first | 422 bad id |
| `GET /buildings/{id}` | - | HTML page | 422 bad id (readable HTML page, not JSON) |

Times are ISO 8601 with offset, e.g. `2026-12-10T08:00:00+02:00`.
**Clock:** all code asks `now()`; tests replace the clock with `set_clock(...)` (answers open question 1).
**Buttons:** a small script sends R1's JSON request with `fetch` and reloads the page (open question 3).

## 4. File layout
```
powerlog/main.py      app, store, clock, HTML pages
tests/test_api.py     one test per acceptance criterion (A1-A10)
requirements.txt      fastapi, uvicorn, httpx, pytest, tzdata
pytest.ini            lets tests import the powerlog package
```

## 5. Requirement map
| Req | Design part |
| :--- | :--- |
| R1 | `POST /buildings/{id}/reports`, Report model, id counter |
| R2 | Path pattern `^[A-Za-z0-9-]{1,30}$`, status `Literal` -> 422 |
| R3 | `GET .../status`, "since" = time of the latest change |
| R4 | `GET .../timeline`, today's changes; earlier days deleted at midnight |
| R5 | `GET /buildings/{id}` HTML page, meta refresh 30 s, 3 buttons |

## 6. Open questions answered / later
- Storage: in-memory for v1 (open question 2). Render's free plan erases memory when the app
  sleeps, so a hosted database is the first change for v2.
- Later (not designed): notifications, prediction, accounts.
