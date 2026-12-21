# PowerLog - DESIGN (v1)

Design for `SPEC.md` R1-R6. Built with FastAPI; one Python package; reports saved in a database.

## 0. The 4 boxes
```
Device                 API                      Storage                  Dashboard
student's phone  --->  FastAPI                  Postgres (Neon) online   building page
(taps a button)        POST .../reports    -->  SQLite on a laptop  -->  status, since, last
                       GET  .../status          `reports` table          report age, today's
                       GET  .../timeline                                 history, 3 buttons
```
- **Device -> API:** `POST /buildings/{id}/reports` with `{"status": "EDL" | "GENERATOR" | "NONE"}`
  -> 201 + the stored report; bad or missing data -> 422 (never 500).
- **API -> Dashboard:** the page is served by the API itself (no CORS), and reads the same
  status and history the JSON endpoints return.
- **When it breaks:** the page shows how old the last report is, warns after 2 hours, and
  shows a red "Can't reach PowerLog" banner instead of a blank page when the server is down.

## 1. Data model
- **Report**: `id` (int, 1, 2, 3...), `building_id` (str), `status` (`EDL` | `GENERATOR` | `NONE`),
  `reported_at` (time-zone aware datetime, Asia/Beirut).
- **Store** (R6): one table `reports (id, building_id, status, reported_at, day)` in
  **Postgres on Neon** (free, no expiry) when `DATABASE_URL` is set, otherwise a local
  **SQLite** file; tests use in-memory SQLite. The same SQL runs on both.
  At most 50,000 reports are kept (oldest dropped) so storage cannot grow without limit.
- **Usage counts** (R7): table `usage_counts (day, building_id, reports)`, one row per building
  per day, updated on every report and never cleared at midnight. `/stats` shows only totals
  and per-day counts, never building names.
- A **change** is a report whose status differs from the previous report of the same building.
  "since" (R3) and the timeline (R4) are both computed from the changes.
- **Daily reset:** before every read or write, reports from earlier days (Beirut date) are
  deleted, so history starts fresh at midnight (R4, A10).

## 2. Screens
- `/` (home, R8): three boxes, city, street and building name, and a link to the `demo` building.
  Each part is turned into a code part (lower case, spaces become "-", other characters
  removed, at most 25 characters) and joined with "--": `beirut--hamra-street--ghalayini-building`.
  The building page splits the code back into "Ghalayini Building" and "Hamra Street · Beirut".
  Older codes without "--" still work and keep the heading "Building <code>".
- `/buildings/{id}` (R5, phone first): today's date (dd/mm/yyyy), current status in large
  text, "since" time, today's history, three large buttons (EDL / Generator / No power).
  Shows "Last report N min ago" and a warning after 2 hours without a report.
  A script refreshes every 30 s; if the server cannot be reached it keeps the page and shows
  a red "Can't reach PowerLog" banner (also when sending a report fails).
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
tests/test_api.py     one test per acceptance criterion (A1-A15)
requirements.txt      fastapi, uvicorn, httpx, pytest, tzdata, psycopg[binary]
pytest.ini            lets tests import the powerlog package
```

## 5. Requirement map
| Req | Design part |
| :--- | :--- |
| R1 | `POST /buildings/{id}/reports`, Report model, id counter |
| R2 | Path pattern `^[A-Za-z0-9-]{1,80}$`, status `Literal` -> 422 |
| R3 | `GET .../status`, "since" = time of the latest change |
| R4 | `GET .../timeline`, today's changes; earlier days deleted at midnight |
| R5 | `GET /buildings/{id}` HTML page, meta refresh 30 s, 3 buttons |
| R6 | `reports` table in Postgres (Neon) via `DATABASE_URL`; SQLite locally |
| R7 | `usage_counts` table; `GET /stats` page and `GET /stats.json` |
| R8 | Home page fields city / street / building; `building_title()` for the heading |

## 6. Open questions answered / later
- Storage (open question 2): first in memory, but Render's free plan erased it whenever the app
  slept, so reports now go to Postgres on Neon. The database password stays in Render's
  environment settings, never in the repo.
- Later (not designed): notifications, prediction, accounts.
