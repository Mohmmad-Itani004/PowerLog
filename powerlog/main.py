"""PowerLog: share your building's power status (EDL / GENERATOR / NONE).

Implements SPEC.md R1-R10 following DESIGN.md. Reports are saved in a database:
Postgres (Neon) when the DATABASE_URL environment variable is set, otherwise a local
SQLite file. The tests use an in-memory SQLite database.
"""
import hashlib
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
STATUS_LABELS = {"EDL": "EDL", "GENERATOR": "Generator", "NONE": "No power"}

Status = Literal["EDL", "GENERATOR", "NONE"]

app = FastAPI(title="PowerLog")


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
    """A limit of R9 was reached; the message tells the user which one."""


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
            raise TooManyReports(
                f"Too many reports from your connection (at most {MAX_REPORTS_PER_CLIENT_PER_MIN} "
                "per minute). Wait a minute and try again.")
        count = db.execute(_sql("SELECT COUNT(*) FROM reports WHERE building_id = ? AND day = ?"),
                           (building_id, day)).fetchone()[0]
        if count >= MAX_REPORTS_PER_BUILDING_PER_DAY:
            raise TooManyReports(
                f"This building already has {MAX_REPORTS_PER_BUILDING_PER_DAY} reports today, "
                "the most allowed. Try again tomorrow.")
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


def ago(minutes: int) -> str:
    """e.g. 'just now', '25 min ago', '2 h 30 min ago'."""
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    return f"{minutes // 60} h {minutes % 60} min ago"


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
        raise HTTPException(status_code=429, detail=str(e))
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
def stats_page() -> str:
    """R7: usage counts as a page (evidence of real use, no building names)."""
    s = usage_stats()
    rows = "".join(
        f"<tr><td>{datetime.fromisoformat(x['day']).strftime('%d/%m/%Y')}</td>"
        f"<td>{x['buildings']}</td><td>{x['reports']}</td></tr>" for x in s["per_day"]
    ) or '<tr><td colspan="3" class="muted">No reports yet</td></tr>'
    body = f"""
  <h1>PowerLog usage</h1>
  <p class="date">Counted since usage tracking started. Building names are never shown.</p>
  <div class="card">
    <div class="status">{s["total_reports"]}</div><div class="muted">reports in total</div>
    <p><b>{s["total_buildings"]}</b> different buildings &middot; <b>{s["active_days"]}</b> days with reports</p>
  </div>
  <div class="card"><b>Per day</b>
    <table class="stats"><tr><th>Date</th><th>Buildings</th><th>Reports</th></tr>{rows}</table>
  </div>
  <p class="muted"><a href="/">Back to PowerLog</a></p>"""
    return _page("PowerLog - usage", body)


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
  ul { padding-left: 1.2rem; margin: .3rem 0 0; } li { margin: .25rem 0; }
  .date { margin: -.6rem 0 1rem; color: #5b6475; }
  .where { margin: -.6rem 0 .9rem; color: #1d2330; font-weight: 600; }
  label { display: block; font-weight: 600; margin: .2rem 0 .3rem; }
  table.stats { width: 100%; border-collapse: collapse; margin-top: .5rem; }
  table.stats th, table.stats td { text-align: left; padding: .4rem .3rem; border-bottom: 1px solid #e3e6ec; }
  input { font-size: 1.1rem; padding: .8rem; width: 100%; box-sizing: border-box;
          border: 1px solid #c9ced8; border-radius: 10px; margin-bottom: .7rem; }
  a { color: #1f5fbf; }
  a.share { display: block; text-align: center; font-size: 1.1rem; padding: .9rem; border-radius: 12px;
            background: #1f8f4e; color: #fff; font-weight: 700; text-decoration: none; }
"""


def building_title(building_id: str) -> tuple[str, str]:
    """R8: 'beirut--hamra-street--ghalayini-building' -> ('Ghalayini Building', 'Hamra Street · Beirut').
    Older codes without city and street keep the heading 'Building <code>'. Both are escaped."""
    parts = building_id.split(PART_SEP)
    if len(parts) == 3 and all(parts):
        city, street, name = (escape(x.replace("-", " ").title()) for x in parts)
        return name, f"{street} &middot; {city}"
    return f"Building {escape(building_id)}", ""


def _page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <style>{PAGE_STYLE}</style>
</head>
<body>
{body}
</body>
</html>"""


@app.exception_handler(RequestValidationError)
async def friendly_validation_error(request: Request, exc: RequestValidationError):
    """API calls keep the standard 422 JSON; a person opening a bad page link gets a readable page."""
    path = request.url.path.rstrip("/")
    is_page = (request.method == "GET" and path.startswith("/buildings/")
               and path.count("/") == 2)
    if not is_page:
        return await request_validation_exception_handler(request, exc)
    body = """
  <h1>That building code is not valid</h1>
  <div class="card">
    <p>Building codes can only use letters, digits and "-" (up to 80 characters).</p>
    <p><a href="/">Go back and type your building's name</a></p>
  </div>"""
    return HTMLResponse(_page("PowerLog - invalid code", body), status_code=422)


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    """R8: city, street and building name together make the building's code."""
    body = """
  <h1>PowerLog: know when the power is on</h1>
  <div class="card">
    <p>Find your building. Everyone in your building should type the same names
       (English letters or digits).</p>
    <form id="go">
      <label for="city">City</label>
      <input id="city" placeholder="e.g. Beirut" maxlength="40" required>
      <label for="street">Street</label>
      <input id="street" placeholder="e.g. Hamra Street" maxlength="40" required>
      <label for="building">Building name</label>
      <input id="building" placeholder="e.g. Ghalayini Building" maxlength="40" required>
      <button class="EDL" type="submit">Open my building</button>
    </form>
    <p class="muted">Or try the <a href="/buildings/demo">demo building</a>.</p>
  </div>
  <script>
    // same names -> same code: lower case, spaces become "-", other characters removed
    function part(id) {
      return document.getElementById(id).value.trim().toLowerCase()
        .replace(/\\s+/g, "-").replace(/[^a-z0-9-]/g, "").replace(/-+/g, "-")
        .replace(/^-|-$/g, "").slice(0, 25);
    }
    document.getElementById("go").addEventListener("submit", function (e) {
      e.preventDefault();
      const parts = [part("city"), part("street"), part("building")];
      if (parts.some(function (x) { return !x; })) {
        alert("Please type the city, street and building name using English letters or digits.");
        return;
      }
      location.href = "/buildings/" + parts.join("--");
    });
  </script>"""
    return _page("PowerLog", body)


SHARE_TEXT = "Is the power on in our building? Live status on PowerLog: "


def share_link(request: Request, building_id: str) -> str:
    """R10: wa.me link whose text is SHARE_TEXT + this building page's URL (already HTML-escaped).
    Render's proxy talks plain http to the app, so the scheme comes from X-Forwarded-Proto."""
    scheme = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    if scheme not in ("http", "https"):
        scheme = request.url.scheme
    page_url = f"{scheme}://{request.url.netloc}/buildings/{building_id}"
    return escape("https://wa.me/?text=" + quote(SHARE_TEXT + page_url, safe=""))


@app.get("/buildings/{building_id}", response_class=HTMLResponse)
def building_page(building_id: BuildingId, request: Request) -> str:
    """R5: phone page with today's date, current status, since, today's history and 3 report buttons.
    R10: a Share on WhatsApp link."""
    title, where = building_title(building_id)
    changes = changes_for(building_id)
    if changes:
        last = changes[-1]
        since = last.reported_at.astimezone(BEIRUT).strftime("%H:%M")
        latest = last_report_time(building_id) or last.reported_at
        minutes = int((now() - latest).total_seconds() // 60)
        age = (f'<div class="age">Last report {ago(minutes)} '
               f'({latest.astimezone(BEIRUT).strftime("%H:%M")})</div>')
        if minutes >= STALE_AFTER_MIN:
            age += ('<div class="warn">This may be out of date. '
                    'If you know the power now, tap a button below.</div>')
        status_html = (f'<div class="status {last.status}">{STATUS_LABELS[last.status]}</div>'
                       f'<div class="muted">Status code: {last.status} &middot; since {since}</div>{age}')
    else:
        status_html = '<div class="status muted">No reports yet today</div>'
    today = now().strftime("%d/%m/%Y")  # e.g. 12/12/2026
    history = "".join(
        f'<li><b>{r.reported_at.astimezone(BEIRUT).strftime("%H:%M")}</b> {STATUS_LABELS[r.status]}</li>'
        for r in changes
    ) or '<li class="muted">No changes today</li>'
    buttons = "".join(
        f'<button class="{code}" data-status="{code}">{label}</button>'
        for code, label in STATUS_LABELS.items()
    )
    body = f"""
  <div id="offline" class="offline" hidden>Can't reach PowerLog. Showing the last known
    status, which may be out of date. Retrying every 30 s.</div>
  <h1>{title}</h1>
  {f'<p class="where">{where}</p>' if where else ""}
  <p class="date">Today: <b>{today}</b></p>
  <div class="card">{status_html}</div>
  <div class="card">
    <p><b>Report the power now</b></p>
    <div class="buttons">{buttons}</div>
    <p id="msg" class="muted"></p>
  </div>
  <div class="card"><a class="share" href="{share_link(request, building_id)}" target="_blank"
    rel="noopener">Share on WhatsApp</a></div>
  <div class="card"><b>Today's history ({today})</b><ul>{history}</ul>
    <p class="muted">History is cleared every night at midnight.</p></div>
  <p class="muted"><a href="/">Change building</a> &middot; refreshes every 30 s</p>
  <script>
    document.querySelectorAll("button[data-status]").forEach(function (btn) {{
      btn.addEventListener("click", async function () {{
        document.getElementById("msg").textContent = "Sending...";
        try {{
          const r = await fetch(location.pathname + "/reports", {{
            method: "POST",
            headers: {{"Content-Type": "application/json"}},
            body: JSON.stringify({{status: btn.dataset.status}})
          }});
          if (r.ok) {{ location.reload(); return; }}
          if (r.status === 429) {{  // R9: a limit was reached; show the server's message
            const data = await r.json().catch(function () {{ return {{}}; }});
            document.getElementById("msg").textContent = data.detail || "Too many reports. Try again later.";
            return;
          }}
          throw new Error("status " + r.status);  // any other failure: show the red banner (R5)
        }} catch (e) {{
          document.getElementById("offline").hidden = false;
          document.getElementById("msg").textContent = "Your report was not sent. Try again.";
        }}
      }});
    }});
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
    return _page(f"PowerLog - {building_id}", body)
