"""PowerLog: share your building's power status (EDL / GENERATOR / NONE).

Implements SPEC.md R1-R5 following DESIGN.md. Reports are kept in memory.
"""
from datetime import datetime
from html import escape
from threading import Lock
from typing import Annotated, Callable, Literal
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

BEIRUT = ZoneInfo("Asia/Beirut")
MAX_REPORTS = 50_000  # cap so memory cannot grow without limit
BuildingId = Annotated[str, Path(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9-]+$")]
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


# ---------- store ----------
class ReportIn(BaseModel):
    status: Status


class Report(BaseModel):
    id: int
    building_id: str
    status: Status
    reported_at: datetime


_reports: list[Report] = []
_next_id = 1
_lock = Lock()


def reset_store() -> None:
    """Remove all reports, restart ids at 1 and use the real clock (for tests)."""
    global _next_id
    with _lock:
        _reports.clear()
        _next_id = 1
    set_clock(_real_clock)


def iso(t: datetime) -> str:
    return t.astimezone(BEIRUT).isoformat(timespec="seconds")


def _prune() -> None:
    """Delete reports from earlier days: history starts fresh at midnight (Beirut). Call with _lock held."""
    today = now().date()
    _reports[:] = [r for r in _reports if r.reported_at.astimezone(BEIRUT).date() == today]


def changes_for(building_id: str) -> list[Report]:
    """Today's status changes (a report that repeats the previous status is not a change)."""
    result: list[Report] = []
    with _lock:
        _prune()
        reports = [r for r in _reports if r.building_id == building_id]
    for r in reports:
        if not result or r.status != result[-1].status:
            result.append(r)
    return result


# ---------- API ----------
@app.post("/buildings/{building_id}/reports", status_code=201)
def add_report(building_id: BuildingId, body: ReportIn) -> dict:
    """R1/R2: store a report and return it with its id and server time."""
    global _next_id
    with _lock:
        report = Report(id=_next_id, building_id=building_id, status=body.status, reported_at=now())
        _prune()
        _reports.append(report)
        _next_id += 1
        if len(_reports) > MAX_REPORTS:
            del _reports[0]
    return {"id": report.id, "building_id": report.building_id,
            "status": report.status, "reported_at": iso(report.reported_at)}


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
  .buttons { display: grid; gap: .7rem; }
  button { font-size: 1.2rem; padding: 1rem; border: 0; border-radius: 12px; color: #fff;
           font-weight: 700; cursor: pointer; }
  button.EDL { background: #1a7f37; } button.GENERATOR { background: #b35900; }
  button.NONE { background: #c0262d; }
  ul { padding-left: 1.2rem; margin: .3rem 0 0; } li { margin: .25rem 0; }
  .date { margin: -.6rem 0 1rem; color: #5b6475; }
  input { font-size: 1.1rem; padding: .8rem; width: 100%; box-sizing: border-box;
          border: 1px solid #c9ced8; border-radius: 10px; margin-bottom: .7rem; }
  a { color: #1f5fbf; }
"""


def _page(title: str, body: str, refresh: bool = False) -> str:
    meta = '<meta http-equiv="refresh" content="30">' if refresh else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  {meta}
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
    <p>Building codes can only use letters, digits and "-" (up to 30 characters).</p>
    <p><a href="/">Go back and type your building's name</a></p>
  </div>"""
    return HTMLResponse(_page("PowerLog - invalid code", body), status_code=422)


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    body = """
  <h1>PowerLog: know when the power is on</h1>
  <div class="card">
    <p>Enter your building's name, e.g. <i>ghalayini building</i>.
       Everyone in your building must use the same name.</p>
    <form id="go">
      <input id="b" placeholder="e.g. ghalayini building" maxlength="60" required>
      <button class="EDL" type="submit">Open my building</button>
    </form>
    <p class="muted">Or try the <a href="/buildings/demo">demo building</a>.</p>
  </div>
  <script>
    document.getElementById("go").addEventListener("submit", function (e) {
      e.preventDefault();
      // same name -> same code: lower case, spaces become "-", other characters removed
      const code = document.getElementById("b").value.trim().toLowerCase()
        .replace(/\\s+/g, "-").replace(/[^a-z0-9-]/g, "").replace(/-+/g, "-")
        .replace(/^-|-$/g, "").slice(0, 30);
      if (!code) { alert("Please use letters or digits in the name."); return; }
      location.href = "/buildings/" + code;
    });
  </script>"""
    return _page("PowerLog", body)


@app.get("/buildings/{building_id}", response_class=HTMLResponse)
def building_page(building_id: BuildingId) -> str:
    """R5: phone page with today's date, current status, since, today's history and 3 report buttons."""
    bid = escape(building_id)
    changes = changes_for(building_id)
    if changes:
        last = changes[-1]
        since = last.reported_at.astimezone(BEIRUT).strftime("%H:%M")
        status_html = (f'<div class="status {last.status}">{STATUS_LABELS[last.status]}</div>'
                       f'<div class="muted">Status code: {last.status} &middot; since {since}</div>')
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
  <h1>Building {bid}</h1>
  <p class="date">Today: <b>{today}</b></p>
  <div class="card">{status_html}</div>
  <div class="card">
    <p><b>Report the power now</b></p>
    <div class="buttons">{buttons}</div>
    <p id="msg" class="muted"></p>
  </div>
  <div class="card"><b>Today's history ({today})</b><ul>{history}</ul>
    <p class="muted">History is cleared every night at midnight.</p></div>
  <p class="muted"><a href="/">Change building</a> &middot; refreshes every 30 s</p>
  <script>
    document.querySelectorAll("button[data-status]").forEach(function (btn) {{
      btn.addEventListener("click", async function () {{
        document.getElementById("msg").textContent = "Sending...";
        const r = await fetch(location.pathname + "/reports", {{
          method: "POST",
          headers: {{"Content-Type": "application/json"}},
          body: JSON.stringify({{status: btn.dataset.status}})
        }});
        if (r.ok) {{ location.reload(); }}
        else {{ document.getElementById("msg").textContent = "Could not send, try again."; }}
      }});
    }});
  </script>"""
    return _page(f"PowerLog - {building_id}", body, refresh=True)
