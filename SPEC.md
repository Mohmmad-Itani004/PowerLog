# PowerLog - SPEC (Milestone 1 draft)

PowerLog lets university students who live in apartment buildings in Beirut share
their building's current power status and see it at a glance.
**One core feature:** one tap to report the status, one glance to see it.

Status values: `EDL` (state electricity on), `GENERATOR` (generator on), `NONE` (no power).
All times are Beirut time and returned as ISO 8601 with offset (e.g. 2026-12-10T08:00:00+02:00).

## Requirements

R1  POST /buildings/{building_id}/reports stores {status}. Returns 201 and the report
    with an id (1, 2, 3...) and the server time it was received.
R2  building_id: 1-80 characters, letters, digits or "-" only. status: exactly EDL,
    GENERATOR or NONE (upper case). Anything else returns 422.
R3  GET /buildings/{building_id}/status returns the current status (the latest report)
    and "since": the time the status last changed. A building with no reports today
    returns 404.
R4  GET /buildings/{building_id}/timeline returns today's status changes (Beirut time),
    oldest first. A report with the same status as the one before it is not a change.
    History is per day: at midnight (Beirut) the previous day's reports are deleted.
R5  GET /buildings/{building_id} is an HTML page for phones: today's date (dd/mm/yyyy),
    the current status in large text, the time it last changed, today's history, and three
    report buttons (EDL / Generator / No power). It refreshes every 30 s.
    It shows when the data may be wrong: how long ago the last report was, a warning when
    that is 2 hours or more, and a red "Can't reach PowerLog" banner when a refresh or a
    report fails (the page keeps the last known status instead of breaking).
R6  Reports are saved in a database, so they survive the app restarting, sleeping or
    being redeployed.
R7  GET /stats (page) and GET /stats.json show usage counts: total reports, number of
    different buildings, days with reports, and reports and buildings per day. The counts
    are not cleared at midnight, and building names are never shown (no personal data).
R8  The home page asks for city, street and building name; together they make the
    building's code "city--street--building" (lower case, spaces become "-"), so two
    buildings with the same name on different streets get different pages. The building
    page shows the building name as its heading and "Street · City" under it.

## Acceptance criteria

A1  Empty store, POST {EDL} to b1 -> 201, id 1, and GET /buildings/b1/status -> EDL.
A2  status "SOLAR" -> 422.
A3  building_id of 81 characters -> 422.
A4  GET /buildings/nope/status -> 404.
A5  After EDL at 08:00 and NONE at 10:00: status -> NONE, since 10:00.
A6  After EDL at 08:00, EDL at 09:00, NONE at 10:00: timeline -> [EDL 08:00, NONE 10:00],
    and status since -> 10:00.
A7  After NONE at 23:30 yesterday and EDL at 07:00 today: timeline -> [EDL 07:00] only.
A8  Reports for b1 and b2 are separate: after EDL for b1 and NONE for b2,
    b1 status -> EDL and b2 status -> NONE.
A9  On 10/12/2026, after EDL for b1 at 08:00: GET /buildings/b1 -> 200 HTML that shows
    "10/12/2026", "EDL" and "08:00" and has three report buttons (EDL, Generator, No power).
A10 After EDL for b1 at 23:30 yesterday: today GET /buildings/b1/status -> 404 and the
    timeline -> [] (yesterday's reports are deleted at midnight).
A11 After EDL for b1 at 08:00, the app restarts (new connection to the same database):
    at 09:00 status -> EDL, since 08:00.
A12 POST {} (status missing) -> 422, and nothing is stored (GET status -> 404).
A13 After EDL at 08:00 and EDL again at 09:00: at 11:05 the page shows "since 08:00",
    "Last report 2 h 5 min ago (09:00)" and "This may be out of date".
A14 After 3 reports from b1 and b2 on 09/12/2026 and 1 from b1 on 10/12/2026: on 10/12
    GET /stats.json -> total_reports 4, total_buildings 2, active_days 2, and GET /stats
    shows "09/12/2026" but never "b1" or "b2".
A15 GET / has inputs for city, street and building name. After EDL for
    "beirut--hamra-street--ghalayini-building", its page has the heading
    "Ghalayini Building" and shows "Hamra Street · Beirut".

## Not in version 1
Outage prediction, notifications, user accounts, multiple buildings per user,
smart-meter hardware.

## Open questions (for the architect) - answered in DESIGN.md
- How do tests control "now" (needed for A5-A7)? A clock that tests can set.
- In-memory store or SQLite? (10 users, a few buildings.)
- How do the page's buttons send R1's JSON request (small script) without leaving the page?
