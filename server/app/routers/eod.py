import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.database import get_db
from app.models.models import Employee, BreakEvent, Screenshot, ClickSample
from app.utils.security import get_current_admin, get_visible_employee_ids
from app.utils.timesummary import load_intervals, summarize

router = APIRouter(prefix="/eod", tags=["eod"])

MAX_DAYS = 62       # longest range one report can cover
MAX_BREAK_ROWS = 500


def _parse_day(text: str, field: str) -> datetime.date:
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        raise HTTPException(400, f"{field} must be YYYY-MM-DD")


@router.get("/{employee_id}")
def get_eod(
    employee_id: int,
    date: str = Query(None, description="Single day, YYYY-MM-DD (older clients). Use date_from/date_to instead."),
    date_from: str = Query(None, description="First day, YYYY-MM-DD in the viewer's local time"),
    date_to: str = Query(None, description="Last day, YYYY-MM-DD (inclusive); defaults to date_from"),
    tz_offset: int = Query(0, description="Minutes the viewer's local time is ahead of UTC"),
    db: Session = Depends(get_db),
    admin=Depends(get_current_admin),
):
    employee = db.query(Employee).filter(Employee.id == employee_id).first()
    if not employee:
        raise HTTPException(404, "Employee not found")

    visible_ids = get_visible_employee_ids(db, admin)
    if visible_ids is not None and employee_id not in visible_ids:
        raise HTTPException(403, "You are not assigned to this employee")

    offset = datetime.timedelta(minutes=tz_offset)
    now = datetime.datetime.utcnow()
    today_local = (now + offset).date()

    start_text = date_from or date
    end_text = date_to or start_text
    d1 = _parse_day(start_text, "date_from") if start_text else today_local
    d2 = _parse_day(end_text, "date_to") if end_text else d1
    if d2 < d1:
        raise HTTPException(400, "date_to is before date_from")
    n_days = (d2 - d1).days + 1
    if n_days > MAX_DAYS:
        raise HTTPException(400, f"Pick a range of {MAX_DAYS} days or fewer")

    start = datetime.datetime.combine(d1, datetime.time.min) - offset   # UTC start of the first local day
    end = start + datetime.timedelta(days=n_days)                       # exclusive
    mod = f"{tz_offset:+d} minutes"                                     # SQLite time modifier for local time

    # --- time and counts -------------------------------------------------------
    session_intervals, break_intervals = load_intervals(db, employee_id, start, end, now)

    # --- screenshots per local day ---------------------------------------------
    shot_day = func.strftime("%Y-%m-%d", Screenshot.ts, mod)
    shots_by_day = {
        day: count
        for day, count in db.query(shot_day, func.count(Screenshot.id))
        .filter(Screenshot.employee_id == employee_id, Screenshot.ts >= start, Screenshot.ts < end)
        .group_by(shot_day)
        .all()
    }

    # --- clicks per local day and hour -----------------------------------------
    click_day = func.strftime("%Y-%m-%d", ClickSample.minute_ts, mod)
    click_hour = func.strftime("%H", ClickSample.minute_ts, mod)
    click_rows = (
        db.query(click_day, click_hour, func.sum(ClickSample.count), func.count(ClickSample.id))
        .filter(ClickSample.employee_id == employee_id, ClickSample.minute_ts >= start, ClickSample.minute_ts < end)
        .group_by(click_day, click_hour)
        .all()
    )
    clicks_by_day = {}
    clicks_by_hour = {}
    total_clicks = 0
    sample_minutes = 0
    for day, hour, clicks, minutes in click_rows:
        clicks = int(clicks or 0)
        total_clicks += clicks
        sample_minutes += minutes
        clicks_by_day[day] = clicks_by_day.get(day, 0) + clicks
        key = f"{hour}:00"
        clicks_by_hour[key] = clicks_by_hour.get(key, 0) + clicks
    clicks_by_hour = dict(sorted(clicks_by_hour.items()))
    avg_clicks_per_min = round(total_clicks / sample_minutes, 1) if sample_minutes else 0

    # --- per-day table ---------------------------------------------------------
    days = []
    for i in range(n_days):
        day_start = start + datetime.timedelta(days=i)
        day_end = day_start + datetime.timedelta(days=1)
        key = (d1 + datetime.timedelta(days=i)).isoformat()
        entry = summarize(session_intervals, break_intervals, day_start, day_end)
        entry["date"] = key
        entry["clicks"] = clicks_by_day.get(key, 0)
        entry["screenshot_count"] = shots_by_day.get(key, 0)
        days.append(entry)

    totals = summarize(session_intervals, break_intervals, start, end)
    shot_total = sum(shots_by_day.values())
    totals["clicks"] = total_clicks
    totals["screenshot_count"] = shot_total

    # --- breaks that started in the range --------------------------------------
    breaks = (
        db.query(BreakEvent)
        .filter(BreakEvent.employee_id == employee_id, BreakEvent.start_at >= start, BreakEvent.start_at < end)
        .order_by(BreakEvent.start_at)
        .limit(MAX_BREAK_ROWS)
        .all()
    )
    break_list = [{
        "id": b.id,
        "break_type": b.break_type,
        "start_at": b.start_at.isoformat(),
        "end_at": b.end_at.isoformat() if b.end_at else None,
        "duration_seconds": b.duration_seconds,
        "flagged": b.flagged,
        "flag_reason": b.flag_reason,
    } for b in breaks]
    flags = [b for b in break_list if b["flagged"]]

    return {
        "employee_id": employee_id,
        "employee_name": employee.name,
        "date_from": d1.isoformat(),
        "date_to": d2.isoformat(),
        "n_days": n_days,
        "totals": totals,
        "days": days,
        "breaks": break_list,
        "flags": flags,
        "flag_summary": "0 flags detected" if not flags else f"{len(flags)} flag(s) detected",
        "clicks_by_hour": clicks_by_hour,
        # kept so older admin clients keep working
        "date": d1.isoformat(),
        "hours_worked": round(totals["total_seconds"] / 3600, 2),
        "break_minutes": round((totals["break_seconds"] + totals["bathroom_seconds"]) / 60, 1),
        "total_clicks": total_clicks,
        "avg_clicks_per_min": avg_clicks_per_min,
        "screenshot_count": shot_total,
    }