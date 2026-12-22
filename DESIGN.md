# PowerLog - DESIGN (v1)

Design for `SPEC.md` R1-R13. Built with FastAPI; one Python package; reports saved in a database.

## 0. The 4 boxes
```
Device                 API                      Storage                  Dashboard
student's phone  --->  FastAPI                  Postgres (Neon) online   building page
(taps a button)        POST .../reports    -->  SQLite on a laptop  -->  status, since, last
                       GET  .../status          `reports` table          report age, today's
                       GET  .../timeline                                 history, 3 buttons
```
- **Device -> API:** `POST /buildings/{id}/reports` with `{"status": "EDL" | "GENERATOR" | "NONE"}`
  -> 201 + the stored report; bad or missing data -> 422 (never 500); over a limit -> 429 (R9).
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
- **Limits** (R9): a client (the first X-Forwarded-For address, because Render's proxy sits in
  front of the app; otherwise the connection address) may send 10 reports per minute, kept in
  memory as the times of its accepted reports in the last minute. A building accepts 500
  reports per Beirut day, counted in the `reports` table. Over a limit: 429 with a message,
  nothing stored. Limits only refuse new reports; nothing already stored is deleted early
  (no global or per-building report cap is needed: the daily limit and the midnight prune
  already bound each building).
- **Usage counts** (R7): table `usage_daily (day, building_hash, reports)`, one row per building
  per day, keyed by the SHA-256 hash of the building code (the code is effectively a home
  address, so it is not kept). Updated on every report and never cleared at midnight. At most
  200 buildings are counted per day; reports for further new buildings are saved but not
  counted. `/stats` shows only totals and per-day counts. The old `usage_counts` table (plain
  codes) is converted to hashes and dropped when the app starts.
- **How big storage can get:**
  - `reports` holds today only (midnight prune) and at most 500 rows per building. The number
    of buildings per day is limited only by the per-client limit. The first X-Forwarded-For
    address is set by the client, so someone who fakes it can get past that limit; they still
    cannot exceed 500 reports for any one building, and everything is deleted at midnight.
  - `usage_daily` grows by at most 200 rows per day (about 73,000 small rows per year).
- A **change** is a report whose status differs from the previous report of the same building.
  "since" (R3), the timeline (R4) and today's hours (R12) are all computed from the changes.
- **Daily reset:** before every read or write, reports from earlier days (Beirut date) are
  deleted, so history starts fresh at midnight (R4, A10).
- **Language** (R11): nothing is stored on the server; the choice lives in the `lang` cookie.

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
  With no reports yet it shows "No reports yet today" so the first student can report.
  A report over a limit (429) shows the server's message under the buttons instead.
  A "Share on WhatsApp" link (R10, an `<a>` styled like a button, so it is not one of the
  three report buttons) opens `https://wa.me/?text=` + the URL-encoded message with the
  page's own link, in a new tab. The link is built on the server from the request: scheme
  from `X-Forwarded-Proto` (Render's proxy talks plain http to the app) or the request,
  host from the request, path `/buildings/{id}` (the id is already limited to letters,
  digits and "-"). The message has no other user text; the href is HTML-escaped.
  Next to it, also `<a>` elements styled like buttons (`role="button"`, so the page still has
  exactly three `<button>`s, the report buttons):
  - **Copy link**: `href` = the same page URL (`page_url()`), `data-done` = "Link copied ✓".
    The script stops the click, calls `navigator.clipboard.writeText(href)`, and on success
    shows the `data-done` text for 3 s. If the clipboard is missing or refuses (e.g. plain
    http), it shows a read-only `<input>` holding the URL, focused and selected, so the user
    can copy it by hand. Without JavaScript the link just opens the page itself.
  - **Share…**: rendered with `hidden`; the script removes `hidden` only if
    `navigator.share` exists. A click calls `navigator.share({title, text, url})` with the
    WhatsApp message text and the page URL; a cancelled share is ignored.
  The texts live in `data-` attributes, not in the script, so they stay readable in the HTML.
- **Today's hours** (R12): one line in the building page's status card, e.g.
  "EDL 6h 20m · Generator 3h 10m · No power 1h 05m". Each change lasts until the next change;
  the last one lasts until `now()`; time before the first report of the day is not counted.
  Totals are whole minutes (floor of seconds / 60). Fixed order EDL, Generator, No power,
  joined with " · " (`&middot;` in HTML); a status with no time today is left out; with no
  reports today there is no line. Labels and numbers only, no user text.
- `/stats` (R7): totals and a per-day table of buildings and reports; never building names.
- Invalid-code page (422 HTML for `GET /buildings/{bad id}`): title, rule, and a link home whose
  text is now "Go back and type your city, street and building name".

### Language: English / عربي (R11)
- **Where it is decided:** `lang_of(request)` returns `"ar"` or `"en"`: `?lang=ar|en` if given,
  else the `lang` cookie, else English. Any other value is ignored. An HTML response whose
  request had a valid `?lang` sets cookie `lang` (1 year, SameSite=Lax, path `/`).
- **Switch:** every HTML page (`/`, `/buildings/{id}`, `/stats`, the 422 page) has a link to the
  same path with `?lang=` the other language: "عربي" on English pages, "English" on Arabic ones.
- **Arabic pages:** `<html lang="ar" dir="rtl">`; the list indent uses `padding-inline-start`
  so it works both ways.
- **Texts:** all visible texts live in one table `TEXT = {"en": {...}, "ar": {...}}`;
  `_page()` takes `lang`. Translated: home, building page, stats, error page, tab titles,
  script messages, the 429 messages (the page's `fetch` sends the cookie, so the 429 detail
  follows the language), and the WhatsApp message.
- **Not translated:** user-typed city/street/building names, the code in "Status code: EDL",
  the JSON API apart from the 429 detail, and the shared link URL (no `lang` in it).
- **Format:** Western digits, dd/mm/yyyy, "س" / "د" for hours / minutes.
- **Today's hours format** (R12): English "<label> <h>h <mm>m" (minutes always 2 digits, hours
  no leading zero); Arabic "<label> <h>س <m>د" (minutes not padded).

| English | عربي |
| :--- | :--- |
| (switch) عربي | English |
| EDL / Generator / No power | كهرباء الدولة / موتير / ما في كهرباء |
| PowerLog: know when the power is on | PowerLog: اعرف متى تأتي الكهرباء |
| Find your building. Everyone in your building should type the same names (English letters or digits). | ابحث عن مبناك. يجب أن يكتب كل سكان المبنى الأسماء نفسها (بأحرف إنجليزية أو أرقام). |
| City / Street / Building name | المدينة / الشارع / اسم المبنى |
| e.g. Beirut / e.g. Hamra Street / e.g. Ghalayini Building | مثلاً Beirut / مثلاً Hamra Street / مثلاً Ghalayini Building |
| Open my building | افتح صفحة مبناي |
| Or try the demo building. | أو جرّب المبنى التجريبي. |
| (alert) Please type the city, street and building name using English letters or digits. | الرجاء كتابة المدينة والشارع واسم المبنى بأحرف إنجليزية أو أرقام. |
| Building b1 | مبنى b1 |
| Today: | اليوم: |
| No reports yet today | لا بلاغات بعد اليوم |
| Status code: EDL · since 08:00 | الرمز: EDL · منذ 08:00 |
| Last report just now (08:00) | آخر تحديث: الآن (08:00) |
| Last report 25 min ago | آخر تحديث: قبل 25 د |
| 2 h 5 min ago | قبل 2 س 5 د |
| This may be out of date. If you know the power now, tap a button below. | قد تكون هذه المعلومات قديمة. إذا كنت تعرف وضع الكهرباء الآن، اضغط أحد الأزرار أدناه. |
| (R12 hours) EDL 6h 20m · Generator 3h 10m · No power 1h 05m | كهرباء الدولة 6س 20د · موتير 3س 10د · ما في كهرباء 1س 5د |
| (R12 one status) Generator 0h 45m | موتير 0س 45د |
| Report the power now | شو وضع الكهرباء هلّق؟ |
| Share on WhatsApp | شارك على واتساب |
| Copy link | نسخ الرابط |
| Link copied ✓ | تم نسخ الرابط ✓ |
| Share… | مشاركة… |
| Is the power on in our building? Live status on PowerLog: | هل الكهرباء موجودة في مبنانا؟ الوضع المباشر على PowerLog: |
| Today's history (10/12/2026) | سجل اليوم (10/12/2026) |
| No changes today | لا تغييرات اليوم |
| History is cleared every night at midnight. | يُمسح السجل كل ليلة عند منتصف الليل. |
| Change building · refreshes every 30 s | تغيير المبنى · يتحدّث كل 30 ثانية |
| Can't reach PowerLog. Showing the last known status, which may be out of date. Retrying every 30 s. | تعذّر الاتصال بـ PowerLog. نعرض آخر وضع معروف، وقد يكون قديماً. نعيد المحاولة كل 30 ثانية. |
| Sending... | جارٍ الإرسال... |
| Your report was not sent. Try again. | لم يُرسل بلاغك. حاول مجدداً. |
| Too many reports. Try again later. | بلاغات كثيرة. حاول لاحقاً. |
| (429 client) Too many reports from your connection (at most 10 per minute). Wait a minute and try again. | بلاغات كثيرة من اتصالك (10 في الدقيقة كحد أقصى). انتظر دقيقة وحاول مجدداً. |
| (429 building) This building already has 500 reports today, the most allowed. Try again tomorrow. | وصل هذا المبنى إلى 500 بلاغ اليوم، وهو الحد الأقصى. حاول غداً. |
| PowerLog usage | استخدام PowerLog |
| Counted since usage tracking started. Building names are never shown. | منذ بدء احتساب الاستخدام. لا تظهر أسماء المباني أبداً. |
| reports in total | مجموع البلاغات |
| N different buildings · N days with reports | مبانٍ مختلفة: N · أيام فيها بلاغات: N |
| Per day | حسب اليوم |
| Date / Buildings / Reports | التاريخ / المباني / البلاغات |
| No reports yet | لا بلاغات بعد |
| Back to PowerLog | العودة إلى PowerLog |
| That building code is not valid | رمز المبنى هذا غير صالح |
| Building codes can only use letters, digits and "-" (up to 80 characters). | يمكن أن يحتوي رمز المبنى على أحرف إنجليزية وأرقام و"-" فقط (حتى 80 حرفاً). |
| Go back and type your city, street and building name | ارجع واكتب المدينة والشارع واسم المبنى |
| (tab) PowerLog - usage / PowerLog - invalid code | PowerLog - الاستخدام / PowerLog - رمز غير صالح |

## 3. API / functions
| Endpoint | Input | Output | Errors |
| :--- | :--- | :--- | :--- |
| `POST /buildings/{id}/reports` | `{"status": ...}` | 201 + report (`id`, `building_id`, `status`, `reported_at`) | 422 bad id or status, 429 over a limit (R9; detail in the cookie's language, R11) |
| `GET /buildings/{id}/status` | - | `{building_id, status, since}` | 404 no reports, 422 bad id |
| `GET /buildings/{id}/timeline` | - | `[{status, at}, ...]` today's changes, oldest first | 422 bad id |
| `GET /buildings/{id}` | `?lang=ar\|en` (optional) | HTML page | 422 bad id (readable HTML page, not JSON) |
| `GET /` | `?lang=ar\|en` (optional) | HTML home page (city, street, building name) | - |
| `GET /stats` | `?lang=ar\|en` (optional) | HTML usage page | - |
| `GET /stats.json` | - | `{total_reports, total_buildings, active_days, per_day: [{day, buildings, reports}]}` | - |

Times are ISO 8601 with offset, e.g. `2026-12-10T08:00:00+02:00`.
**Clock:** all code asks `now()`; tests replace the clock with `set_clock(...)` (answers open question 1).
**Buttons:** a small script sends R1's JSON request with `fetch` and reloads the page (open question 3).
**Today's hours (R12):** pure function `hours_today(changes, now) -> dict[status, minutes]` (input
from `changes_for`, no errors; empty list -> empty dict), and a formatter that builds the line
from the R11 `TEXT` labels and formats. HTML page only; no API change.

## 4. File layout
```
powerlog/main.py      app, store, clock, HTML pages, TEXT table (en / ar), hours_today
tests/test_api.py     one test per acceptance criterion (A1-A26)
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
| R5 | `GET /buildings/{id}` HTML page, script refresh every 30 s, 3 buttons, offline banner |
| R6 | `reports` table in Postgres (Neon) via `DATABASE_URL`; SQLite locally |
| R7 | `usage_daily` table (hashed codes, 200 buildings per day); `GET /stats` and `GET /stats.json` |
| R8 | Home page fields city / street / building; `building_title()` for the heading |
| R9 | `client_ip()`, per-client times in memory, per-building count per day, 429 `TooManyReports` |
| R10 | `page_url()` + `share_link()` on the building page: wa.me link, Copy link (clipboard, fallback box) and Share… (navigator.share, hidden by default) |
| R11 | `lang_of(request)`, `lang` cookie, switch button (`a.lang-btn`, globe icon) on every HTML page, `TEXT` table, `_page(..., lang)` with `dir="rtl"` for Arabic |
| R12 | `hours_today(changes, now())` + formatter with `TEXT` labels; one line in the building page's status card |
| R13 | Status card carries `data-status`; a hidden `#changed` alert box; the page script compares it with `sessionStorage` (per tab and building) on every load, shows "⚡ Power changed", vibrates and prefixes the title; own reports update `sessionStorage` first so they raise no alert |

## 6. Open questions answered / later
- Storage (open question 2): first in memory, but Render's free plan erased it whenever the app
  slept, so reports now go to Postgres on Neon. The database password stays in Render's
  environment settings, never in the repo.
- Later (not designed): notifications, prediction, accounts.
