# PowerLog - SPEC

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
    Usage is stored with a SHA-256 hash of the building code, never the code itself.
    At most 200 different buildings are counted per day; reports for further new buildings
    that day are still saved, but not counted.
R8  The home page asks for city, street and building name; together they make the
    building's code "city--street--building" (lower case, spaces become "-"), so two
    buildings with the same name on different streets get different pages. The building
    page shows the building name as its heading and "Street · City" under it.
R9  Limits against abuse. There are no accounts, so a client is its IP address: the first
    address in the X-Forwarded-For header, otherwise the connection's address.
    - A client may send at most 10 reports per minute.
    - A building accepts at most 500 reports per day (Beirut).
    Over a limit, POST returns 429 with a message that says which limit was reached and
    when to try again, and nothing is stored; the building page shows that message.
    Limits only refuse new reports; one building's reports never remove another building's.
R10 The building page has three share buttons, none of them a report button:
    - "Share on WhatsApp": a link to https://wa.me/?text= followed by the URL-encoded
      message "Is the power on in our building? Live status on PowerLog: <building page
      URL>". It opens in a new tab.
    - "Copy link": copies the building page URL to the clipboard and then shows
      "Link copied ✓". If copying fails, the page shows the link in a box so the user can
      copy it by hand.
    - "Share…": opens the phone's share menu (navigator.share) with the same message and
      URL. It is hidden unless the browser supports navigator.share.
    The building page URL uses the address the page was opened with (https when Render's
    proxy sends X-Forwarded-Proto https). Arabic: "شارك على واتساب", "نسخ الرابط",
    "تم نسخ الرابط ✓", "مشاركة…".
R11 Every page (home, building, stats, invalid-code page) is in English or Arabic, with a
    switch link: "عربي" on English pages, "English" on Arabic pages. ?lang=ar or ?lang=en
    chooses the language and remembers it in a cookie "lang"; without ?lang the cookie
    decides, otherwise English. Arabic pages have lang="ar" and dir="rtl", and every visible
    text is in Arabic (status labels: كهرباء الدولة, موتير, ما في كهرباء), including warnings,
    the page's messages, the 429 limit messages and the WhatsApp message. Not translated:
    names the users typed, the status code (EDL, GENERATOR, NONE), PowerLog, and the JSON
    API apart from the 429 message. Digits stay western and dates dd/mm/yyyy.
    The invalid-code page asks the user to go back and type the city, street and building
    name. The switch is a clearly visible button (class "lang-btn", with a globe icon), not a
    small link: a real user wrote "لا يوجد لغة عربية" because they missed the small link.
R12 The building page shows today's time per status, counted from the first report of the
    day until now (time before the first report is not counted; a repeated status is not a
    change). Order EDL, Generator, No power, joined with " · "; a status with no time today
    is not shown; with no reports today there is no summary. Whole minutes.
    English: "EDL 6h 20m · Generator 3h 10m · No power 1h 05m" (minutes always 2 digits).
    Arabic: "كهرباء الدولة 6س 20د · موتير 3س 10د · ما في كهرباء 1س 5د".
R13 From user feedback ("Notification when switching between EDL and Motor"): while a
    building page is open, if the status changed since this browser tab last saw it, the
    page shows an alert "⚡ Power changed: <old> → <new>" (Arabic: "⚡ تغيّرت الكهرباء:
    <old> ← <new>"), vibrates the phone where supported, and puts "⚡" before the tab title.
    A report the user sent from this tab does not trigger the alert. The page carries the
    current status in data-status on the status card and the alert box hidden by default.
    This is not a push notification: the page must be open.

## Acceptance criteria

A1  Empty store, at 08:00 POST {EDL} to b1 -> 201, id 1, reported_at
    "2026-12-10T08:00:00+02:00", and GET /buildings/b1/status -> EDL. The next two reports
    get ids 2 and 3.
A2  status "SOLAR" -> 422; status "edl" (lower case) -> 422.
A3  building_id of 80 characters -> 201; building_id of 81 characters -> 422; building_id
    "b_1", "b.1" or "b 1" -> 422; empty building_id (POST /buildings//reports) -> 422.
A4  GET /buildings/nope/status -> 404.
A5  After EDL at 08:00 and NONE at 10:00: status -> NONE, since 10:00.
A6  After EDL at 08:00, EDL at 09:00, NONE at 10:00: timeline -> [EDL 08:00, NONE 10:00],
    and status since -> 10:00.
A7  After NONE at 23:30 yesterday and EDL at 07:00 today: timeline -> [EDL 07:00] only.
A8  Reports for b1 and b2 are separate: after EDL for b1 and NONE for b2,
    b1 status -> EDL and b2 status -> NONE.
A9  On 10/12/2026, after EDL for b1 at 08:00: GET /buildings/b1 -> 200 HTML that shows
    "10/12/2026", EDL as the current status (the large status text, not only a button),
    "08:00", today's history lists "08:00 EDL", and has three report buttons
    (EDL, Generator, No power).
A10 After EDL for b1 at 23:30 yesterday: today GET /buildings/b1/status -> 404 and the
    timeline -> [] (yesterday's reports are deleted at midnight).
A11 After EDL for b1 at 08:00, the app restarts (new connection to the same database):
    at 09:00 status -> EDL, since 08:00.
A12 POST {} (status missing) -> 422, and nothing is stored (GET status -> 404).
A13 After EDL at 08:00 and EDL again at 09:00: at 10:59 the page does not show "This may be
    out of date"; at 11:00 it does; at 11:05 the page shows "since 08:00",
    "Last report 2 h 5 min ago (09:00)" and "This may be out of date".
A14 After 3 reports from b1 and b2 on 09/12/2026 and 1 from b1 on 10/12/2026: on 10/12
    GET /stats.json -> total_reports 4, total_buildings 2, active_days 2, per_day
    [{day 2026-12-09, buildings 2, reports 3}, {day 2026-12-10, buildings 1, reports 1}],
    and GET /stats shows the row 09/12/2026 · 2 · 3 but never "b1" or "b2".
A15 GET / has inputs for city, street and building name. After EDL for
    "beirut--hamra-street--ghalayini-building", its page has the heading
    "Ghalayini Building" and shows "Hamra Street · Beirut".

A16 Client 1.2.3.4 (X-Forwarded-For "1.2.3.4, 10.0.0.1") sends 10 reports for b1 at 08:00
    -> all 201; an 11th at 08:00 -> 429 with a message containing "Too many reports", and
    GET /stats.json -> total_reports 10. Client 5.6.7.8 at 08:00 -> 201. Client 1.2.3.4
    at 08:01 -> 201. A client without X-Forwarded-For is counted by its connection address:
    at 09:00 it sends 10 reports -> all 201, and an 11th -> 429.
A17 On 10/12, 500 reports for b1 (from different clients) -> all 201; the 501st -> 429 with
    a message containing "500 reports today". A report for b2 -> 201. On 11/12 a report
    for b1 -> 201.
A18 After EDL for b2 at 07:00 and 500 reports for b1 at 08:00: b2 status -> EDL since
    07:00, and b2's timeline -> [EDL 07:00].
A19 After a report for b1, the usage table holds the SHA-256 hash of "b1" and nowhere
    the text "b1".
A20 On 10/12, one report for each of 201 different buildings -> all 201; GET /stats.json
    -> total_buildings 200, and the 201st building's status -> its reported status.
A21 GET http://testserver/buildings/b1 has a link "Share on WhatsApp" to
    "https://wa.me/?text=Is%20the%20power%20on%20in%20our%20building%3F%20Live%20status%20on%20PowerLog%3A%20http%3A%2F%2Ftestserver%2Fbuildings%2Fb1"
    that opens in a new tab, a "Copy link" button for "http://testserver/buildings/b1"
    that says "Link copied ✓" after copying, a "Share…" button that is hidden, and still
    exactly three report buttons. With the header X-Forwarded-Proto "https" the WhatsApp
    link contains "https%3A%2F%2Ftestserver%2Fbuildings%2Fb1" and the Copy link button is
    for "https://testserver/buildings/b1". With ?lang=ar the page has "نسخ الرابط",
    "تم نسخ الرابط ✓" and "مشاركة…".
A22 After EDL for b1 at 08:00, GET /buildings/b1?lang=ar -> 200 HTML with lang="ar" and
    dir="rtl", the large status "كهرباء الدولة", three report buttons "كهرباء الدولة",
    "موتير", "ما في كهرباء", "شو وضع الكهرباء هلّق؟", and a cookie lang=ar. Then
    GET /buildings/b1 (no ?lang, cookie kept) is still Arabic. GET /buildings/b1?lang=en
    -> lang="en", the large status "EDL", and a cookie lang=en.
A23 With ?lang=ar, GET /, /buildings/b1, /stats and /buildings/b_1 (invalid code) each have
    dir="rtl" and a link "English", and the visible text of each page has no Latin letters
    except the words PowerLog, EDL, English and the building code b1. The invalid-code page
    says "ارجع واكتب المدينة والشارع واسم المبنى". With ?lang=en each page has a link
    "عربي", and the invalid-code page says "Go back and type your city, street and
    building name". Each page's switch has class "lang-btn".
A24 In Arabic (cookie lang=ar): after EDL at 08:00 and EDL again at 09:00, at 11:05 the
    building page shows "آخر تحديث: قبل 2 س 5 د (09:00)" and "قد تكون هذه المعلومات قديمة".
    The 11th report from one client in a minute -> 429 with the message
    "بلاغات كثيرة من اتصالك (10 في الدقيقة كحد أقصى). انتظر دقيقة وحاول مجدداً."
A25 On 10/12, with no reports, GET /buildings/b1 shows no summary. After EDL at 08:00, EDL
    again at 10:00, GENERATOR at 14:20 and NONE at 17:30: at 18:35 GET /buildings/b1 shows
    "EDL 6h 20m · Generator 3h 10m · No power 1h 05m", and GET /buildings/b1?lang=ar
    shows "كهرباء الدولة 6س 20د · موتير 3س 10د · ما في كهرباء 1س 5د". At 08:45 the
    same day after only the EDL at 08:00, it shows "EDL 0h 45m" and no other status.
A26 After GENERATOR for b1 at 08:00, GET /buildings/b1 has data-status="GENERATOR" on the
    status card, a hidden alert box, the English alert text "⚡ Power changed: {from} → {to}"
    and the status labels in its script; with ?lang=ar the Arabic text "⚡ تغيّرت الكهرباء:
    {from} ← {to}" and the Arabic labels. A building with no reports today has data-status="".

## Not in version 1
Outage prediction, push notifications (only the in-page alert of R13), user accounts,
multiple buildings per user,
smart-meter hardware.

## Open questions - answered in DESIGN.md
- How do tests control "now" (needed for A5-A7)? A clock that tests can set.
- Where are reports stored? Postgres on Neon online, SQLite locally and in tests (R6).
- How do the page's buttons send R1's JSON request without leaving the page? A small script.
