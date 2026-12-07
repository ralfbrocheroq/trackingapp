import datetime
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.models import WorkSession, BreakEvent, Screenshot

# The client uploads a screenshot every few seconds while clocked in. If nothing has arrived for
# this long, an "open" session is treated as abandoned (crash, power loss) and time stops counting
# at the last sign of life instead of running on forever.
STALE_SECONDS = 300


def last_activity(db: Session, session: WorkSession) -> datetime.datetime:
    """Time of the newest screenshot since this session began (or the login time if there is none)."""
    last = (
        db.query(func.max(Screenshot.ts))
        .filter(Screenshot.employee_id == session.employee_id, Screenshot.ts >= session.login_at)
        .scalar()
    )
    if last and last > session.login_at:
        return last
    return session.login_at


def effective_end(db: Session, session: WorkSession, now: datetime.datetime) -> datetime.datetime:
    """Where a session counts up to: its logout time, or now if still active, or its last activity if abandoned."""
    if session.logout_at is not None:
        return session.logout_at
    last = last_activity(db, session)
    if (now - last).total_seconds() <= STALE_SECONDS:
        return now
    return last


def load_intervals(db: Session, employee_id: int, start: datetime.datetime, end: datetime.datetime,
                   now: datetime.datetime):
    """
    Loads every session and break that touches [start, end) once, so any number of days
    inside that window can be summarized without more queries.
    Returns (session_intervals, break_intervals):
        session_intervals: [(start, end), ...]
        break_intervals:   [(break_type, start, end), ...]
    """
    sessions = (
        db.query(WorkSession)
        .filter(WorkSession.employee_id == employee_id, WorkSession.login_at < end)
        .filter((WorkSession.logout_at > start) | (WorkSession.logout_at.is_(None)))
        .all()
    )
    session_ends = {}
    session_intervals = []
    for s in sessions:
        e = effective_end(db, s, now)
        session_ends[s.id] = e
        session_intervals.append((s.login_at, e))

    breaks = (
        db.query(BreakEvent)
        .filter(BreakEvent.employee_id == employee_id, BreakEvent.start_at < end)
        .filter((BreakEvent.end_at > start) | (BreakEvent.end_at.is_(None)))
        .all()
    )
    break_intervals = []
    for b in breaks:
        e = b.end_at if b.end_at is not None else session_ends.get(b.session_id, b.start_at)
        break_intervals.append((b.break_type, b.start_at, e))

    return session_intervals, break_intervals


def _overlap_seconds(a_start, a_end, win_start, win_end) -> float:
    s = max(a_start, win_start)
    e = min(a_end, win_end)
    return max(0.0, (e - s).total_seconds())


def summarize(session_intervals, break_intervals, win_start: datetime.datetime, win_end: datetime.datetime) -> dict:
    """
    Time and counts inside one window (a day, or a whole range).
    total = time clocked in; work = total minus breaks and bathroom time.
    Counts: work sessions that overlap the window, and breaks/bathroom visits that STARTED in it.
    """
    total = 0.0
    sessions_count = 0
    for a, b in session_intervals:
        o = _overlap_seconds(a, b, win_start, win_end)
        total += o
        if o > 0:
            sessions_count += 1

    bathroom = 0.0
    break_time = 0.0
    bathroom_count = 0
    break_count = 0
    for break_type, a, b in break_intervals:
        o = _overlap_seconds(a, b, win_start, win_end)
        started_here = win_start <= a < win_end
        if break_type == "bathroom":
            bathroom += o
            if started_here:
                bathroom_count += 1
        else:
            break_time += o
            if started_here:
                break_count += 1

    work = max(0.0, total - bathroom - break_time)
    return {
        "total_seconds": int(round(total)),
        "work_seconds": int(round(work)),
        "bathroom_seconds": int(round(bathroom)),
        "break_seconds": int(round(break_time)),
        "sessions_count": sessions_count,
        "bathroom_count": bathroom_count,
        "break_count": break_count,
    }