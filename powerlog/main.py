"""PowerLog: share your building's power status (EDL / GENERATOR / NONE).

Implements SPEC.md R1-R13 following DESIGN.md. Reports are saved in a database:
Postgres (Neon) when the DATABASE_URL environment variable is set, otherwise a local
SQLite file. The tests use an in-memory SQLite database.
"""
import hashlib
import json
import os
import sqlite3
from collections import deque
from contextlib import contextmanager
from datetime import datetime
from html import escape
from threading import Lock
from typing import Annotated, Callable, Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

BEIRUT = ZoneInfo("Asia/Beirut")
MAX_REPORTS_PER_CLIENT_PER_MIN = 10  # R9
MAX_REPORTS_PER_BUILDING_PER_DAY = 500  # R9
MAX_COUNTED_BUILDINGS_PER_DAY = 200  # R7: usage rows per day, so the table stays small
STALE_AFTER_MIN = 120  # after this many minutes without a report, warn that the status may be old
BuildingId = Annotated[str, Path(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9-]+$")]
PART_SEP = "--"  # code = city--street--building (R8)

Status = Literal["EDL", "GENERATOR", "NONE"]

app = FastAPI(title="PowerLog")


# R11: every visible text, in English and Arabic (approved wording, see DESIGN.md).
LANG_COOKIE_AGE = 365 * 24 * 3600  # one year
TEXT = {
    "en": {
        "dir": "ltr", "switch": "عربي",
        "status": {"EDL": "EDL", "GENERATOR": "Generator", "NONE": "No power"},
        "home_h1": "PowerLog: know when the power is on",
        "home_intro": "Find your building. Everyone in your building should type the same names "
                      "(English letters or digits).",
        "city": "City", "street": "Street", "building_name": "Building name",
        "ph_city": "e.g. Beirut", "ph_street": "e.g. Hamra Street", "ph_building": "e.g. Ghalayini Building",
        "open": "Open my building",
        "demo": 'Or try the <a href="/buildings/demo">demo building</a>.',
        "home_alert": "Please type the city, street and building name using English letters or digits.",
        "building_old": "Building {code}",
        "today": "Today:",
        "no_reports_today": "No reports yet today",
        "status_code": "Status code: {code} &middot; since {since}",
        "last_report": "Last report {ago} ({time})",
        "ago_now": "just now", "ago_min": "{m} min ago", "ago_hm": "{h} h {m} min ago",
        "hours_item": "{label} {h}h {m:02d}m",
        "stale": "This may be out of date. If you know the power now, tap a button below.",
        "report_now": "Report the power now",
        "share": "Share on WhatsApp",
        "share_text": "Is the power on in our building? Live status on PowerLog: ",
        "copy_link": "Copy link",
        "link_copied": "Link copied ✓",
        "share_native": "Share…",
        "history": "Today's history ({today})",
        "no_changes": "No changes today",
        "history_cleared": "History is cleared every night at midnight.",
        "change_building": "Change building", "refreshes": "refreshes every 30 s",
        "power_changed": "⚡ Power changed: {from} → {to}",
        "offline": "Can't reach PowerLog. Showing the last known status, which may be out of date. "
                   "Retrying every 30 s.",
        "sending": "Sending...",
        "not_sent": "Your report was not sent. Try again.",
        "too_many": "Too many reports. Try again later.",
        "limit_client": f"Too many reports from your connection (at most {MAX_REPORTS_PER_CLIENT_PER_MIN} "
                        "per minute). Wait a minute and try again.",
        "limit_building": f"This building already has {MAX_REPORTS_PER_BUILDING_PER_DAY} reports today, "
                          "the most allowed. Try again tomorrow.",
        "stats_tab": "PowerLog - usage", "stats_h1": "PowerLog usage",
        "stats_note": "Counted since usage tracking started. Building names are never shown.",
        "total": "reports in total",
        "buildings_days": "<b>{b}</b> different buildings &middot; <b>{d}</b> days with reports",
        "per_day": "Per day", "th_date": "Date", "th_buildings": "Buildings", "th_reports": "Reports",
        "no_reports_yet": "No reports yet", "back": "Back to PowerLog",
        "err_tab": "PowerLog - invalid code", "err_h1": "That building code is not valid",
        "err_rule": 'Building codes can only use letters, digits and "-" (up to 80 characters).',
        "err_back": "Go back and type your city, street and building name",
    },
    "ar": {
        "dir": "rtl", "switch": "English",
        "status": {"EDL": "كهرباء الدولة", "GENERATOR": "موتير", "NONE": "ما في كهرباء"},
        "home_h1": "PowerLog: اعرف متى تأتي الكهرباء",
        "home_intro": "ابحث عن مبناك. يجب أن يكتب كل سكان المبنى الأسماء نفسها (بأحرف إنجليزية أو أرقام).",
        "city": "المدينة", "street": "الشارع", "building_name": "اسم المبنى",
        "ph_city": "مثلاً Beirut", "ph_street": "مثلاً Hamra Street", "ph_building": "مثلاً Ghalayini Building",
        "open": "افتح صفحة مبناي",
        "demo": 'أو جرّب <a href="/buildings/demo">المبنى التجريبي</a>.',
        "home_alert": "الرجاء كتابة المدينة والشارع واسم المبنى بأحرف إنجليزية أو أرقام.",
        "building_old": "مبنى {code}",
        "today": "اليوم:",
        "no_reports_today": "لا بلاغات بعد اليوم",
        "status_code": "الرمز: {code} &middot; منذ {since}",
        "last_report": "آخر تحديث: {ago} ({time})",
        "ago_now": "الآن", "ago_min": "قبل {m} د", "ago_hm": "قبل {h} س {m} د",
        "hours_item": "{label} {h}س {m}د",
        "stale": "قد تكون هذه المعلومات قديمة. إذا كنت تعرف وضع الكهرباء الآن، اضغط أحد الأزرار أدناه.",
        "report_now": "شو وضع الكهرباء هلّق؟",
        "share": "شارك على واتساب",
        "share_text": "هل الكهرباء موجودة في مبنانا؟ الوضع المباشر على PowerLog: ",
        "copy_link": "نسخ الرابط",
        "link_copied": "تم نسخ الرابط ✓",
        "share_native": "مشاركة…",
        "history": "سجل اليوم ({today})",
        "no_changes": "لا تغييرات اليوم",
        "history_cleared": "يُمسح السجل كل ليلة عند منتصف الليل.",
        "change_building": "تغيير المبنى", "refreshes": "يتحدّث كل 30 ثانية",
        "power_changed": "⚡ تغيّرت الكهرباء: {from} ← {to}",
        "offline": "تعذّر الاتصال بـ PowerLog. نعرض آخر وضع معروف، وقد يكون قديماً. نعيد المحاولة كل 30 ثانية.",
        "sending": "جارٍ الإرسال...",
        "not_sent": "لم يُرسل بلاغك. حاول مجدداً.",
        "too_many": "بلاغات كثيرة. حاول لاحقاً.",
        "limit_client": f"بلاغات كثيرة من اتصالك ({MAX_REPORTS_PER_CLIENT_PER_MIN} في الدقيقة كحد أقصى). "
                        "انتظر دقيقة وحاول مجدداً.",
        "limit_building": f"وصل هذا المبنى إلى {MAX_REPORTS_PER_BUILDING_PER_DAY} بلاغ اليوم، وهو الحد الأقصى. "
                          "حاول غداً.",
        "stats_tab": "PowerLog - الاستخدام", "stats_h1": "استخدام PowerLog",
        "stats_note": "منذ بدء احتساب الاستخدام. لا تظهر أسماء المباني أبداً.",
        "total": "مجموع البلاغات",
        "buildings_days": "مبانٍ مختلفة: <b>{b}</b> &middot; أيام فيها بلاغات: <b>{d}</b>",
        "per_day": "حسب اليوم", "th_date": "التاريخ", "th_buildings": "المباني", "th_reports": "البلاغات",
        "no_reports_yet": "لا بلاغات بعد", "back": "العودة إلى PowerLog",
        "err_tab": "PowerLog - رمز غير صالح", "err_h1": "رمز المبنى هذا غير صالح",
        "err_rule": 'يمكن أن يحتوي رمز المبنى على أحرف إنجليزية وأرقام و"-" فقط (حتى 80 حرفاً).',
        "err_back": "ارجع واكتب المدينة والشارع واسم المبنى",
    },
}
assert TEXT["en"].keys() == TEXT["ar"].keys()


def lang_of(request: Request) -> str:
    """R11: ?lang=ar|en, else the lang cookie, else English."""
    for value in (request.query_params.get("lang"), request.cookies.get("lang")):
        if value in TEXT:
            return value
    return "en"


# ---------- clock (tests replace it with set_clock) ----------
def _real_clock() -> datetime:
    return datetime.now(BEIRUT)


_clock: Callable[[], datetime] = _real_clock


def set_clock(clock: Callable[[], datetime]) -> None:
    global _clock
    _clock = clock


def now() -> datetime:
    return _clock().astimezone(BEIRUT)


# ---------- store (R6: saved in a database) ----------
class ReportIn(BaseModel):
    status: Status


class TooManyReports(Exception):
    """A limit of R9 was reached; args[0] is the TEXT key of the message that says which one."""


class Report(BaseModel):
    id: int
    building_id: str
    status: Status
    reported_at: datetime


_lock = Lock()
_db_url = os.environ.get("DATABASE_URL", "sqlite:///powerlog.db")
_sqlite: sqlite3.Connection | None = None  # one shared connection for SQLite
_ready = False  # tables created?
_recent: dict[str, deque] = {}  # R9: client -> times of its accepted reports in the last minute

# R7: usage counts per day and building. Never cleared at midnight. A building is kept only as
# the SHA-256 hash of its code (the code is a home address), and only counts are shown.
USAGE_TABLE = ("CREATE TABLE IF NOT EXISTS usage_daily (day TEXT NOT NULL, building_hash TEXT NOT NULL, "
               "reports INTEGER NOT NULL, PRIMARY KEY (day, building_hash))")


def building_hash(building_id: str) -> str:
    return hashlib.sha256(building_id.encode("utf-8")).hexdigest()


def _migrate_usage(db, postgres: bool) -> None:
    """Move the old usage_counts table (plain building codes) into usage_daily (hashes), then drop it."""
    if postgres:
        exists = db.execute("SELECT to_regclass('usage_counts')").fetchone()[0] is not None
    else:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                            "AND name = 'usage_counts'").fetchone() is not None
    if not exists:
        return
    p = "%s" if postgres else "?"
    upsert = (f"INSERT INTO usage_daily (day, building_hash, reports) VALUES ({p}, {p}, {p}) "
              "ON CONFLICT (day, building_hash) DO UPDATE SET reports = usage_daily.reports + excluded.reports")
    with _transaction(db, postgres):
        rows = db.execute("SELECT day, building_id, reports FROM usage_counts").fetchall()
        for day, bid, n in rows:
            db.execute(upsert, (day, building_hash(bid), n))
        db.execute("DROP TABLE usage_counts")


@contextmanager
def _transaction(db, postgres: bool):
    if postgres:
        with db.transaction():
            yield
        return
    db.execute("BEGIN")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")
REPORTS_INDEX = "CREATE INDEX IF NOT EXISTS reports_building ON reports (building_id, id)"


def _is_postgres() -> bool:
    return _db_url.startswith(("postgres://", "postgresql://"))


def use_database(url: str) -> None:
    """Switch to another database, e.g. "sqlite:///:memory:" in the tests."""
    global _db_url, _sqlite, _ready
    with _lock:
        if _sqlite is not None:
            _sqlite.close()
        _db_url, _sqlite, _ready = url, None, False


@contextmanager
def _db():
    """Yield an open connection (callers hold _lock)."""
    global _sqlite, _ready
    if _is_postgres():
        import psycopg  # only needed online
        with psycopg.connect(_db_url, autocommit=True) as conn:
            if not _ready:
                conn.execute("CREATE TABLE IF NOT EXISTS reports (id SERIAL PRIMARY KEY, "
                             "building_id TEXT NOT NULL, status TEXT NOT NULL, "
                             "reported_at TEXT NOT NULL, day TEXT NOT NULL)")
                conn.execute(USAGE_TABLE)
                _migrate_usage(conn, postgres=True)
                conn.execute(REPORTS_INDEX)
                _ready = True
            yield conn
    else:
        if _sqlite is None:
            path = _db_url.removeprefix("sqlite:///")
            _sqlite = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            _ready = False
        if not _ready:
            _sqlite.execute("CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                            "building_id TEXT NOT NULL, status TEXT NOT NULL, "
                            "reported_at TEXT NOT NULL, day TEXT NOT NULL)")
            _sqlite.execute(USAGE_TABLE)
            _migrate_usage(_sqlite, postgres=False)
            _sqlite.execute(REPORTS_INDEX)
            _ready = True
        yield _sqlite


def _sql(query: str) -> str:
    """SQLite uses ? for parameters, Postgres (psycopg) uses %s."""
    return query.replace("?", "%s") if _is_postgres() else query


def reset_store() -> None:
    """Remove all reports, restart ids at 1 and use the real clock (for tests)."""
    with _lock, _db() as db:
        if _is_postgres():
            db.execute("TRUNCATE reports RESTART IDENTITY")
            db.execute("TRUNCATE usage_daily")
        else:
            db.execute("DELETE FROM reports")
            db.execute("DELETE FROM sqlite_sequence WHERE name = 'reports'")
            db.execute("DELETE FROM usage_daily")
        _recent.clear()
    set_clock(_real_clock)


def iso(t: datetime) -> str:
    return t.astimezone(BEIRUT).isoformat(timespec="seconds")


def _prune(db) -> None:
    """Delete reports from earlier days: history starts fresh at midnight (Beirut)."""
    db.execute(_sql("DELETE FROM reports WHERE day < ?"), (now().date().isoformat(),))


def _client_times(client: str, t: datetime) -> deque:
    """R9: the client's accepted reports in the minute before t (older ones are forgotten)."""
    if len(_recent) > 1000:  # forget clients that have been quiet for a minute
        for key in [k for k, q in _recent.items() if not q or (t - q[-1]).total_seconds() >= 60]:
            del _recent[key]
    times = _recent.setdefault(client, deque())
    while times and (t - times[0]).total_seconds() >= 60:
        times.popleft()
    return times


def save_report(building_id: str, status: str, client: str = "local") -> Report:
    """Store one report and return it with its id (R1, R6).
    Raises TooManyReports when a limit of R9 is reached; then nothing is stored."""
    with _lock, _db() as db:
        t = now()
        day = t.date().isoformat()
        _prune(db)
        times = _client_times(client, t)
        if len(times) >= MAX_REPORTS_PER_CLIENT_PER_MIN:
            raise TooManyReports("limit_client")
        count = db.execute(_sql("SELECT COUNT(*) FROM reports WHERE building_id = ? AND day = ?"),
                           (building_id, day)).fetchone()[0]
        if count >= MAX_REPORTS_PER_BUILDING_PER_DAY:
            raise TooManyReports("limit_building")
        row = db.execute(
            _sql("INSERT INTO reports (building_id, status, reported_at, day) "
                 "VALUES (?, ?, ?, ?) RETURNING id"),
            (building_id, status, iso(t), day),
        ).fetchone()
        times.append(t)
        _count_usage(db, day, building_hash(building_id))
    return Report(id=row[0], building_id=building_id, status=status, reported_at=t)


def _count_usage(db, day: str, bhash: str) -> None:
    """R7: add one report to the building's usage row for the day. A new building is counted
    only while fewer than MAX_COUNTED_BUILDINGS_PER_DAY are counted that day."""
    updated = db.execute(_sql("UPDATE usage_daily SET reports = reports + 1 "
                              "WHERE day = ? AND building_hash = ?"), (day, bhash)).rowcount
    if updated:
        return
    counted = db.execute(_sql("SELECT COUNT(*) FROM usage_daily WHERE day = ?"), (day,)).fetchone()[0]
    if counted < MAX_COUNTED_BUILDINGS_PER_DAY:
        db.execute(_sql("INSERT INTO usage_daily (day, building_hash, reports) VALUES (?, ?, 1)"),
                   (day, bhash))


def last_report_time(building_id: str) -> datetime | None:
    """Time of the building's latest report today (a repeat counts too), or None."""
    with _lock, _db() as db:
        _prune(db)
        row = db.execute(
            _sql("SELECT reported_at FROM reports WHERE building_id = ? ORDER BY id DESC LIMIT 1"),
            (building_id,),
        ).fetchone()
    return datetime.fromisoformat(row[0]) if row else None


def ago(minutes: int, lang: str = "en") -> str:
    """e.g. 'just now', '25 min ago', '2 h 30 min ago' (R11: or in Arabic, 'قبل 2 س 30 د')."""
    t = TEXT[lang]
    if minutes < 1:
        return t["ago_now"]
    if minutes < 60:
        return t["ago_min"].format(m=minutes)
    return t["ago_hm"].format(h=minutes // 60, m=minutes % 60)


def hours_today(changes: list[Report], at: datetime) -> dict[str, int]:
    """R12: whole minutes per status today. Each change lasts until the next one, the last until
    `at` (now); time before the first report is not counted."""
    seconds: dict[str, float] = {}
    for i, change in enumerate(changes):
        end = changes[i + 1].reported_at if i + 1 < len(changes) else at
        seconds[change.status] = seconds.get(change.status, 0) + max(0.0, (end - change.reported_at).total_seconds())
    return {status: int(s // 60) for status, s in seconds.items()}


def hours_line(minutes: dict[str, int], lang: str = "en") -> str:
    """R12: e.g. 'EDL 6h 20m &middot; No power 1h 05m'; statuses with no time are left out."""
    t = TEXT[lang]
    return " &middot; ".join(
        t["hours_item"].format(label=t["status"][s], h=minutes[s] // 60, m=minutes[s] % 60)
        for s in ("EDL", "GENERATOR", "NONE") if minutes.get(s, 0) > 0
    )


def changes_for(building_id: str) -> list[Report]:
    """Today's status changes (a report that repeats the previous status is not a change)."""
    with _lock, _db() as db:
        _prune(db)
        rows = db.execute(
            _sql("SELECT id, status, reported_at FROM reports WHERE building_id = ? ORDER BY id"),
            (building_id,),
        ).fetchall()
    result: list[Report] = []
    for rid, status, reported_at in rows:
        if not result or status != result[-1].status:
            result.append(Report(id=rid, building_id=building_id, status=status,
                                 reported_at=datetime.fromisoformat(reported_at)))
    return result


# ---------- API ----------
def client_ip(request: Request) -> str:
    """R9: the app runs behind Render's proxy, so the client is the first X-Forwarded-For address."""
    first = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if first:
        return first
    return request.client.host if request.client else "unknown"


@app.post("/buildings/{building_id}/reports", status_code=201)
def add_report(building_id: BuildingId, body: ReportIn, request: Request) -> dict:
    """R1/R2: store a report and return it with its id and server time. R9: 429 over a limit."""
    try:
        report = save_report(building_id, body.status, client_ip(request))
    except TooManyReports as e:
        raise HTTPException(status_code=429, detail=TEXT[lang_of(request)][e.args[0]])
    return {"id": report.id, "building_id": report.building_id,
            "status": report.status, "reported_at": iso(report.reported_at)}


@app.post("/buildings//reports", include_in_schema=False)
def add_report_empty_id() -> None:
    """R2: an empty building_id is invalid input (422), not an unknown address (404)."""
    raise RequestValidationError([{"type": "string_too_short", "loc": ("path", "building_id"),
                                   "msg": "String should have at least 1 character", "input": ""}])


@app.get("/buildings/{building_id}/status")
def get_status(building_id: BuildingId) -> dict:
    """R3: current status and the time it last changed (today only)."""
    changes = changes_for(building_id)
    if not changes:
        raise HTTPException(status_code=404, detail="No reports for this building today")
    last = changes[-1]
    return {"building_id": building_id, "status": last.status, "since": iso(last.reported_at)}


@app.get("/buildings/{building_id}/timeline")
def get_timeline(building_id: BuildingId) -> list[dict]:
    """R4: today's status changes, oldest first."""
    return [{"status": r.status, "at": iso(r.reported_at)} for r in changes_for(building_id)]


def usage_stats() -> dict:
    """R7: totals and per-day counts of reports and buildings (no names, no personal data)."""
    with _lock, _db() as db:
        rows = db.execute(
            "SELECT day, COUNT(*), SUM(reports) FROM usage_daily GROUP BY day ORDER BY day"
        ).fetchall()
        total_buildings = db.execute("SELECT COUNT(DISTINCT building_hash) FROM usage_daily").fetchone()[0]
    per_day = [{"day": d, "buildings": int(b), "reports": int(r)} for d, b, r in rows]
    return {
        "total_reports": sum(x["reports"] for x in per_day),
        "total_buildings": int(total_buildings or 0),
        "active_days": len(per_day),
        "per_day": per_day,
    }


@app.get("/stats.json")
def stats_json() -> dict:
    """R7: usage counts as JSON."""
    return usage_stats()


@app.get("/stats", response_class=HTMLResponse)
def stats_page(request: Request) -> HTMLResponse:
    """R7: usage counts as a page (evidence of real use, no building names)."""
    lang = lang_of(request)
    t = TEXT[lang]
    s = usage_stats()
    rows = "".join(
        f"<tr><td>{datetime.fromisoformat(x['day']).strftime('%d/%m/%Y')}</td>"
        f"<td>{x['buildings']}</td><td>{x['reports']}</td></tr>" for x in s["per_day"]
    ) or f'<tr><td colspan="3" class="muted">{t["no_reports_yet"]}</td></tr>'
    body = f"""
  <h1>{t["stats_h1"]}</h1>
  <p class="date">{t["stats_note"]}</p>
  <div class="card">
    <div class="status">{s["total_reports"]}</div><div class="muted">{t["total"]}</div>
    <p>{t["buildings_days"].format(b=s["total_buildings"], d=s["active_days"])}</p>
  </div>
  <div class="card"><b>{t["per_day"]}</b>
    <table class="stats"><tr><th>{t["th_date"]}</th><th>{t["th_buildings"]}</th><th>{t["th_reports"]}</th></tr>{rows}</table>
  </div>
  <p class="muted"><a href="/">{t["back"]}</a></p>"""
    return _html(request, lang, t["stats_tab"], body)


# ---------- pages ----------
PAGE_STYLE = """
  body { font-family: system-ui, sans-serif; margin: 0; padding: 1.2rem; max-width: 34rem;
         margin-inline: auto; background: #f6f7f9; color: #1d2330; }
  h1 { font-size: 1.3rem; margin: 0 0 1rem; }
  .card { background: #fff; border-radius: 14px; padding: 1.2rem; margin-bottom: 1rem;
          box-shadow: 0 1px 3px rgba(0,0,0,.08); }
  .status { font-size: 2.6rem; font-weight: 800; margin: .2rem 0; }
  .status.EDL { color: #1a7f37; } .status.GENERATOR { color: #b35900; } .status.NONE { color: #c0262d; }
  .muted { color: #5b6475; }
  .age { margin-top: .4rem; font-size: .95rem; }
  .warn { margin-top: .5rem; padding: .6rem .8rem; border-radius: 10px; background: #fff4e0;
          color: #8a4b00; font-size: .95rem; }
  .offline { background: #c0262d; color: #fff; padding: .8rem 1rem; border-radius: 12px;
             margin-bottom: 1rem; font-weight: 600; }
  .buttons { display: grid; gap: .7rem; }
  button { font-size: 1.2rem; padding: 1rem; border: 0; border-radius: 12px; color: #fff;
           font-weight: 700; cursor: pointer; }
  button.EDL { background: #1a7f37; } button.GENERATOR { background: #b35900; }
  button.NONE { background: #c0262d; }
  ul { padding-inline-start: 1.2rem; margin: .3rem 0 0; } li { margin: .25rem 0; }
  .date { margin: -.6rem 0 1rem; color: #5b6475; }
  .where { margin: -.6rem 0 .9rem; color: #1d2330; font-weight: 600; }
  .lang { text-align: end; margin: 0 0 .6rem; font-weight: 600; }
  /* From user feedback "لا يوجد لغة عربية": the switch is a clear button, not a small link. */
  a.lang-btn { display: inline-block; padding: .5rem 1rem; border-radius: 999px; background: #1f5fbf;
               color: #fff; text-decoration: none; font-size: 1.05rem; box-shadow: 0 1px 3px rgba(0,0,0,.15); }
  a.lang-btn::before { content: "\\1F310\\00A0"; }  /* a globe icon before the text */
  .changed { background: #1f5fbf; color: #fff; padding: .9rem 1rem; border-radius: 12px;
             margin-bottom: 1rem; font-weight: 700; font-size: 1.15rem; }
  label { display: block; font-weight: 600; margin: .2rem 0 .3rem; }
  table.stats { width: 100%; border-collapse: collapse; margin-top: .5rem; }
  table.stats th, table.stats td { text-align: start; padding: .4rem .3rem; border-bottom: 1px solid #e3e6ec; }
  input { font-size: 1.1rem; padding: .8rem; width: 100%; box-sizing: border-box;
          border: 1px solid #c9ced8; border-radius: 10px; margin-bottom: .7rem; }
  a { color: #1f5fbf; }
  a.share { display: block; text-align: center; font-size: 1.1rem; padding: .9rem; border-radius: 12px;
            background: #1f8f4e; color: #fff; font-weight: 700; text-decoration: none; }
  .share-row { display: grid; gap: .7rem; }
  a.share.other { background: #1f5fbf; }
  a[hidden], input[hidden] { display: none; }
  #copy-box { margin: 0; }
"""


def building_title(building_id: str, lang: str = "en") -> tuple[str, str]:
    """R8: 'beirut--hamra-street--ghalayini-building' -> ('Ghalayini Building', 'Hamra Street · Beirut').
    Older codes without city and street keep the heading 'Building <code>'. Both are escaped."""
    parts = building_id.split(PART_SEP)
    if len(parts) == 3 and all(parts):
        city, street, name = (escape(x.replace("-", " ").title()) for x in parts)
        return name, f"{street} &middot; {city}"
    return TEXT[lang]["building_old"].format(code=escape(building_id)), ""


def _page(title: str, body: str, lang: str = "en", path: str = "/") -> str:
    """A whole HTML page in the given language, with the English / عربي switch (R11) at the top."""
    t = TEXT[lang]
    other = "ar" if lang == "en" else "en"
    switch = escape(quote(path) + "?lang=" + other)
    return f"""<!DOCTYPE html>
<html lang="{lang}" dir="{t["dir"]}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <style>{PAGE_STYLE}</style>
</head>
<body>
<p class="lang"><a class="lang-btn" href="{switch}" lang="{other}">{t["switch"]}</a></p>
{body}
</body>
</html>"""


def _html(request: Request, lang: str, title: str, body: str, status_code: int = 200) -> HTMLResponse:
    """R11: the page as a response; a valid ?lang= is remembered in the lang cookie."""
    response = HTMLResponse(_page(title, body, lang, request.url.path), status_code=status_code)
    response.headers["Vary"] = "Cookie"
    if request.query_params.get("lang") in TEXT:
        response.set_cookie("lang", lang, max_age=LANG_COOKIE_AGE, samesite="lax", path="/")
    return response


@app.exception_handler(RequestValidationError)
async def friendly_validation_error(request: Request, exc: RequestValidationError):
    """API calls keep the standard 422 JSON; a person opening a bad page link gets a readable page."""
    path = request.url.path.rstrip("/")
    is_page = (request.method == "GET" and path.startswith("/buildings/")
               and path.count("/") == 2)
    if not is_page:
        return await request_validation_exception_handler(request, exc)
    lang = lang_of(request)
    t = TEXT[lang]
    body = f"""
  <h1>{t["err_h1"]}</h1>
  <div class="card">
    <p>{t["err_rule"]}</p>
    <p><a href="/">{t["err_back"]}</a></p>
  </div>"""
    return _html(request, lang, t["err_tab"], body, status_code=422)


@app.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    """R8: city, street and building name together make the building's code."""
    lang = lang_of(request)
    t = TEXT[lang]
    body = f"""
  <h1>{t["home_h1"]}</h1>
  <div class="card">
    <p>{t["home_intro"]}</p>
    <form id="go">
      <label for="city">{t["city"]}</label>
      <input id="city" placeholder="{t["ph_city"]}" maxlength="40" required>
      <label for="street">{t["street"]}</label>
      <input id="street" placeholder="{t["ph_street"]}" maxlength="40" required>
      <label for="building">{t["building_name"]}</label>
      <input id="building" placeholder="{t["ph_building"]}" maxlength="40" required>
      <button class="EDL" type="submit">{t["open"]}</button>
    </form>
    <p class="muted">{t["demo"]}</p>
  </div>
  <script>
    // same names -> same code: lower case, spaces become "-", other characters removed
    function part(id) {{
      return document.getElementById(id).value.trim().toLowerCase()
        .replace(/\\s+/g, "-").replace(/[^a-z0-9-]/g, "").replace(/-+/g, "-")
        .replace(/^-|-$/g, "").slice(0, 25);
    }}
    document.getElementById("go").addEventListener("submit", function (e) {{
      e.preventDefault();
      const parts = [part("city"), part("street"), part("building")];
      if (parts.some(function (x) {{ return !x; }})) {{
        alert({_js(t["home_alert"])});
        return;
      }}
      location.href = "/buildings/" + parts.join("--");
    }});
  </script>"""
    return _html(request, lang, "PowerLog", body)


def page_url(request: Request, building_id: str) -> str:
    """R10: this building page's URL as the user opened it (not escaped).
    Render's proxy talks plain http to the app, so the scheme comes from X-Forwarded-Proto."""
    scheme = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    if scheme not in ("http", "https"):
        scheme = request.url.scheme
    return f"{scheme}://{request.url.netloc}/buildings/{building_id}"


def share_link(request: Request, building_id: str, lang: str = "en") -> str:
    """R10: wa.me link whose text is the share message + this building page's URL (already HTML-escaped)."""
    url = page_url(request, building_id)
    return escape("https://wa.me/?text=" + quote(TEXT[lang]["share_text"] + url, safe=""))


def _js(text: str) -> str:
    """A text as a JavaScript string literal (safe inside <script>)."""
    return json.dumps(text).replace("</", "<\\/")


def _js_obj(value: dict) -> str:
    """A dict as a JavaScript object literal (safe inside <script>)."""
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


@app.get("/buildings/{building_id}", response_class=HTMLResponse)
def building_page(building_id: BuildingId, request: Request) -> HTMLResponse:
    """R5: phone page with today's date, current status, since, today's history and 3 report buttons.
    R10: a Share on WhatsApp link. R11: English or Arabic."""
    lang = lang_of(request)
    t = TEXT[lang]
    labels = t["status"]
    title, where = building_title(building_id, lang)
    changes = changes_for(building_id)
    if changes:
        last = changes[-1]
        since = last.reported_at.astimezone(BEIRUT).strftime("%H:%M")
        latest = last_report_time(building_id) or last.reported_at
        minutes = int((now() - latest).total_seconds() // 60)
        age = ('<div class="age">' + t["last_report"].format(
            ago=ago(minutes, lang), time=latest.astimezone(BEIRUT).strftime("%H:%M")) + '</div>')
        if minutes >= STALE_AFTER_MIN:
            age += f'<div class="warn">{t["stale"]}</div>'
        hours = hours_line(hours_today(changes, now()), lang)
        if hours:
            age += f'<div class="age hours">{hours}</div>'
        status_html = (f'<div class="status {last.status}">{labels[last.status]}</div>'
                       f'<div class="muted">{t["status_code"].format(code=last.status, since=since)}</div>{age}')
    else:
        status_html = f'<div class="status muted">{t["no_reports_today"]}</div>'
    today = now().strftime("%d/%m/%Y")  # e.g. 12/12/2026
    history = "".join(
        f'<li><b>{r.reported_at.astimezone(BEIRUT).strftime("%H:%M")}</b> {labels[r.status]}</li>'
        for r in changes
    ) or f'<li class="muted">{t["no_changes"]}</li>'
    buttons = "".join(
        f'<button class="{code}" data-status="{code}">{label}</button>'
        for code, label in labels.items()
    )
    url = escape(page_url(request, building_id))  # R10: Copy link and Share…
    current = changes[-1].status if changes else ""  # R13: compared with the last status seen
    body = f"""
  <div id="offline" class="offline" hidden>{t["offline"]}</div>
  <div id="changed" class="changed" role="alert" hidden></div>
  <h1>{title}</h1>
  {f'<p class="where">{where}</p>' if where else ""}
  <p class="date">{t["today"]} <b>{today}</b></p>
  <div class="card" id="now" data-status="{current}">{status_html}</div>
  <div class="card">
    <p><b>{t["report_now"]}</b></p>
    <div class="buttons">{buttons}</div>
    <p id="msg" class="muted"></p>
  </div>
  <div class="card share-row">
    <a class="share" href="{share_link(request, building_id, lang)}" target="_blank"
      rel="noopener">{t["share"]}</a>
    <a id="copy" class="share other" role="button" href="{url}"
      data-done="{t["link_copied"]}">{t["copy_link"]}</a>
    <input id="copy-box" readonly value="{url}" hidden>
    <a id="native-share" class="share other" role="button" href="{url}" hidden
      data-title="{escape(f"PowerLog - {building_id}")}" data-text="{escape(t["share_text"])}">{t["share_native"]}</a>
  </div>
  <div class="card"><b>{t["history"].format(today=today)}</b><ul>{history}</ul>
    <p class="muted">{t["history_cleared"]}</p></div>
  <p class="muted"><a href="/">{t["change_building"]}</a> &middot; {t["refreshes"]}</p>
  <script>
    // R13 (from user feedback): if the status changed since this tab last saw it, show an alert,
    // vibrate the phone where supported, and put a lightning sign in the tab title.
    const seenKey = "powerlog-seen:" + location.pathname;
    const current = document.getElementById("now").dataset.status;
    let seen = null;
    try {{ seen = sessionStorage.getItem(seenKey); }} catch (e) {{}}
    if (seen && current && seen !== current) {{
      const labels = {_js_obj(labels)};
      const alertBox = document.getElementById("changed");
      alertBox.textContent = {_js(t["power_changed"])}
        .replace("{{from}}", labels[seen] || seen).replace("{{to}}", labels[current] || current);
      alertBox.hidden = false;
      if (navigator.vibrate) {{ navigator.vibrate([200, 100, 200]); }}
      document.title = "⚡ " + document.title;
    }}
    try {{ if (current) {{ sessionStorage.setItem(seenKey, current); }} }} catch (e) {{}}
    document.querySelectorAll("button[data-status]").forEach(function (btn) {{
      btn.addEventListener("click", async function () {{
        document.getElementById("msg").textContent = {_js(t["sending"])};
        try {{
          const r = await fetch(location.pathname + "/reports", {{
            method: "POST",
            headers: {{"Content-Type": "application/json"}},
            body: JSON.stringify({{status: btn.dataset.status}})
          }});
          if (r.ok) {{
            try {{ sessionStorage.setItem(seenKey, btn.dataset.status); }} catch (e) {{}}  // own report: no alert (R13)
            location.reload();
            return;
          }}
          if (r.status === 429) {{  // R9: a limit was reached; show the server's message
            const data = await r.json().catch(function () {{ return {{}}; }});
            document.getElementById("msg").textContent = data.detail || {_js(t["too_many"])};
            return;
          }}
          throw new Error("status " + r.status);  // any other failure: show the red banner (R5)
        }} catch (e) {{
          document.getElementById("offline").hidden = false;
          document.getElementById("msg").textContent = {_js(t["not_sent"])};
        }}
      }});
    }});
    // R10: Copy link; if the clipboard is missing or refuses, show the link to copy by hand.
    const copy = document.getElementById("copy");
    copy.addEventListener("click", async function (e) {{
      e.preventDefault();
      try {{
        await navigator.clipboard.writeText(copy.href);
        const label = copy.textContent;
        copy.textContent = copy.dataset.done;
        setTimeout(function () {{ copy.textContent = label; }}, 3000);
      }} catch (err) {{
        const box = document.getElementById("copy-box");
        box.hidden = false;
        box.focus();
        box.select();
      }}
    }});
    // R10: Share… only where the browser has a share menu.
    const share = document.getElementById("native-share");
    if (navigator.share) {{
      share.hidden = false;
      share.addEventListener("click", function (e) {{
        e.preventDefault();
        navigator.share({{title: share.dataset.title, text: share.dataset.text, url: share.href}})
          .catch(function () {{}});  // the user closed the menu
      }});
    }}
    // Refresh every 30 s; if the server cannot be reached, keep the page and show a warning.
    setInterval(async function () {{
      try {{
        const r = await fetch(location.href, {{cache: "no-store"}});
        if (r.ok) {{ location.reload(); return; }}
        throw new Error("status " + r.status);
      }} catch (e) {{
        document.getElementById("offline").hidden = false;
      }}
    }}, 30000);
  </script>"""
    return _html(request, lang, f"PowerLog - {building_id}", body)
