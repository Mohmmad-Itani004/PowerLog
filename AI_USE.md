# AI Tool Usage Log

| Date | AI Tool Used | Purpose / Context | Key Outcome |
| :--- | :--- | :--- | :--- |
| Dec 7, 2026 | Claude (Opus 5.5) | Draft the one-page pitch (problem, user, one core feature, plan to find 10 real users) from the team's chosen idea. | Produced .claude/agents/pitch.pdf; revised to one clear user (students). |
| Dec 7, 2026 | Claude (Opus 5.5) | Draft the architect, tester and reviewer agents, each with one job and limited tools. | Produced .claude/agents/architect.md, tester.md, reviewer.md. |
| Dec 10, 2026 | Claude (Opus 5.5) | Milestone 1: draft SPEC.md (R1-R5, A1-A9), CLAUDE.md, README.md and restructure the repo. | SPEC draft and project guidance files; team to review the SPEC before design. |
| Dec 12, 2026 | Claude (Opus 5.5) | Milestone 2: DESIGN.md (architect role), FastAPI app for R1-R5, 9 acceptance tests (A1-A9), README run and deploy steps. | Live v1 code and tests. 9/9 tests passed on the first run on our laptop; deployed to Render (https://powerlog-8rcm.onrender.com). |
| Dec 12, 2026 | Claude (Opus 5.5) | Fix two UI bugs we found by testing the page by hand: invisible button labels (text colour equal to button colour) and building names with spaces giving a raw 422 JSON page. | Labels visible; names like "ghalayini building" now open /buildings/ghalayini-building; tests still 9 passed. |
| Dec 12, 2026 | Claude (Opus 5.5) | Our idea: a daily history that is cleared at midnight, and today's date (dd/mm/yyyy) on the page. Updated SPEC (R3-R5, A9, new A10), code, tests and docs. | Daily history with date shown; 10 acceptance tests. |
| Dec 12, 2026 | Claude (Opus 5.5) | Our feature request: keep reports when the free server sleeps. Compared Render Postgres (deleted after 30 days) and Neon (free, no expiry); moved storage to a database (Postgres via DATABASE_URL, SQLite locally); new R6/A11 and test. | Reports survive sleep and redeploys once DATABASE_URL is set on Render. |
| Dec 12, 2026 | Claude (Opus 5.5) | Checked our project against the Week 10 lecture (Device to Dashboard). Added the 4-box diagram to DESIGN.md, a missing-data test (A12), and broken-state handling on the page: last-report age, 2-hour warning and offline banner (R5, A13). | Matches the lecture's M2 checklist and "show when it's broken"; 13 acceptance tests. |
