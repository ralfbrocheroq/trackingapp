import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.models import WorkSession, BreakEvent
from app.utils.security import get_current_employee
from app.utils.flags import evaluate_break
from app.utils.timesummary import STALE_SECONDS, last_activity, load_intervals, summarize

router = APIRouter(prefix="/sessions", tags=["sessions"])


class StartBreakRequest(BaseModel):
    break_type: str  # 'bathroom' | 'break'


def _close_break(brk: BreakEvent, end_time: datetime.datetime):
    """Ends a break at end_time and applies the flag rules, same as a normal 'end break'."""
    end_time = max(end_time, brk.start_at)
    brk.end_at = end_time
    duration = int((end_time - brk.start_at).total_seconds())
    brk.duration_seconds = duration
    flagged, reason = evaluate_break(brk.break_type, duration)
    brk.flagged = flagged
    brk.flag_reason = reason


def _is_stale(db: Session, session: WorkSession, now: datetime.datetime) -> bool:
    return (now - last_activity(db, session)).total_seconds() > STALE_SECONDS


def _close_stale_session(db: Session, session: WorkSession):
    """Closes an abandoned session (and any break inside it) at the time of its last activity."""
    last = last_activity(db, session)
    open_breaks = (
        db.query(BreakEvent)
        .filter(BreakEvent.session_id == session.id, BreakEvent.end_at.is_(None))
        .all()
    )
    for brk in open_breaks:
        _close_break(brk, last)
    session.logout_at = last
    db.commit()


@router.post("/start")
def start_session(db: Session = Depends(get_db), employee=Depends(get_current_employee)):
    now = datetime.datetime.utcnow()
    open_session = (
        db.query(WorkSession)
        .filter(WorkSession.employee_id == employee.id, WorkSession.logout_at.is_(None))
        .first()
    )
    if open_session:
        if not _is_stale(db, open_session, now):
            return {"session_id": open_session.id, "login_at": open_session.login_at.isoformat()}
        _close_stale_session(db, open_session)  # left over from a crash or power loss

    session = WorkSession(employee_id=employee.id)
    db.add(session)
    db.commit()
    db.refresh(session)
    return {"session_id": session.id, "login_at": session.login_at.isoformat()}


@router.post("/end")
def end_session(db: Session = Depends(get_db), employee=Depends(get_current_employee)):
    session = (
        db.query(WorkSession)
        .filter(WorkSession.employee_id == employee.id, WorkSession.logout_at.is_(None))
        .first()
    )
    if not session:
        raise HTTPException(400, "No open session to end")

    now = datetime.datetime.utcnow()
    open_breaks = (
        db.query(BreakEvent)
        .filter(BreakEvent.session_id == session.id, BreakEvent.end_at.is_(None))
        .all()
    )
    for brk in open_breaks:
        _close_break(brk, now)

    session.logout_at = now
    db.commit()
    return {"ok": True}


@router.get("/today")
def today_summary(
    tz_offset: int = Query(0, description="Minutes the employee's local time is ahead of UTC"),
    db: Session = Depends(get_db),
    employee=Depends(get_current_employee),
):
    """Time clocked in today (total, work, break, bathroom) plus the current state, for the employee app."""
    now = datetime.datetime.utcnow()
    offset = datetime.timedelta(minutes=tz_offset)
    local_now = now + offset
    start = datetime.datetime.combine(local_now.date(), datetime.time.min) - offset
    end = start + datetime.timedelta(days=1)

    session_intervals, break_intervals = load_intervals(db, employee.id, start, end, now)
    summary = summarize(session_intervals, break_intervals, start, end)

    open_session = (
        db.query(WorkSession)
        .filter(WorkSession.employee_id == employee.id, WorkSession.logout_at.is_(None))
        .first()
    )
    clocked_in = open_session is not None and not _is_stale(db, open_session, now)

    open_break = None
    if clocked_in:
        open_break = (
            db.query(BreakEvent)
            .filter(BreakEvent.employee_id == employee.id, BreakEvent.end_at.is_(None))
            .first()
        )

    summary.update({
        "clocked_in": clocked_in,
        "break_type": open_break.break_type if open_break else None,
        "break_started_at": open_break.start_at.isoformat() if open_break else None,
        "server_time": now.isoformat(),
    })
    return summary


@router.post("/breaks/start")
def start_break(body: StartBreakRequest, db: Session = Depends(get_db), employee=Depends(get_current_employee)):
    if body.break_type not in ("bathroom", "break"):
        raise HTTPException(400, "break_type must be 'bathroom' or 'break'")

    session = (
        db.query(WorkSession)
        .filter(WorkSession.employee_id == employee.id, WorkSession.logout_at.is_(None))
        .first()
    )
    if not session:
        raise HTTPException(400, "Start a work session before starting a break")

    open_break = (
        db.query(BreakEvent)
        .filter(BreakEvent.employee_id == employee.id, BreakEvent.end_at.is_(None))
        .first()
    )
    if open_break:
        raise HTTPException(400, f"A '{open_break.break_type}' is already in progress")

    brk = BreakEvent(employee_id=employee.id, session_id=session.id, break_type=body.break_type)
    db.add(brk)
    db.commit()
    db.refresh(brk)
    return {"break_id": brk.id, "break_type": brk.break_type, "start_at": brk.start_at.isoformat()}


@router.post("/breaks/end")
def end_break(db: Session = Depends(get_db), employee=Depends(get_current_employee)):
    brk = (
        db.query(BreakEvent)
        .filter(BreakEvent.employee_id == employee.id, BreakEvent.end_at.is_(None))
        .first()
    )
    if not brk:
        raise HTTPException(400, "No open break to end")

    _close_break(brk, datetime.datetime.utcnow())
    db.commit()
    return {
        "ok": True,
        "duration_seconds": brk.duration_seconds,
        "flagged": brk.flagged,
        "flag_reason": brk.flag_reason,
    }