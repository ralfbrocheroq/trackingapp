import os
import re
import shutil
import tempfile
import threading
import zipfile
import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.database import get_db
from app.models.models import Employee, WorkSession, Screenshot, ClickSample
from app.utils.security import (
    get_current_employee, get_current_admin, get_current_owner, get_visible_employee_ids
)
from app.utils.images import save_screenshot, SHOTS_DIR
from app.utils.pdf_export import build_pdfs, screenshot_path, file_size

router = APIRouter(prefix="/screenshots", tags=["screenshots"])

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_EXPORT_SHOTS = 6000          # per export; pick a shorter date range for more

_export_lock = threading.Lock()  # one PDF export at a time keeps a small server responsive


# ---------------------------------------------------------------------------
# Upload from the employee client
# ---------------------------------------------------------------------------

@router.post("")
async def upload_screenshot(
    clicks_last_minute: int = Form(0),   # clicks since the client's previous upload
    region_status: str = Form("other"),  # 'available' | 'flagged' | 'other'
    image: UploadFile = File(...),
    db: Session = Depends(get_db),
    employee=Depends(get_current_employee),
):
    if region_status not in ("available", "flagged", "other"):
        raise HTTPException(400, "region_status must be 'available', 'flagged', or 'other'")
    clicks = max(0, clicks_last_minute)

    raw_bytes = await image.read()
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Image too large")
    try:
        relative_path = save_screenshot(employee.id, raw_bytes)
    except Exception:
        raise HTTPException(400, "Could not read the uploaded image")

    session = (
        db.query(WorkSession)
        .filter(WorkSession.employee_id == employee.id, WorkSession.logout_at.is_(None))
        .first()
    )

    db.add(Screenshot(
        employee_id=employee.id,
        session_id=session.id if session else None,
        filepath=relative_path,
        clicks_last_minute=clicks,
        region_status=region_status,
    ))

    # Uploads can arrive every few seconds, so clicks are ADDED into the minute bucket.
    minute_ts = datetime.datetime.utcnow().replace(second=0, microsecond=0)
    sample = (
        db.query(ClickSample)
        .filter(ClickSample.employee_id == employee.id, ClickSample.minute_ts == minute_ts)
        .first()
    )
    if sample:
        sample.count += clicks
    else:
        db.add(ClickSample(employee_id=employee.id, minute_ts=minute_ts, count=clicks))

    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Viewing a single screenshot (admins only)
# ---------------------------------------------------------------------------

@router.get("/files/{employee_id}/{filename}")
def get_screenshot_file(
    employee_id: int,
    filename: str,
    db: Session = Depends(get_db),
    admin=Depends(get_current_admin),
):
    """Screenshots are only served to a signed-in admin who is allowed to see that employee."""
    visible_ids = get_visible_employee_ids(db, admin)
    if visible_ids is not None and employee_id not in visible_ids:
        raise HTTPException(403, "You are not assigned to this employee")
    if filename != os.path.basename(filename):
        raise HTTPException(400, "Bad filename")
    path = os.path.join(SHOTS_DIR, str(employee_id), filename)
    if not os.path.isfile(path):
        raise HTTPException(404, "Screenshot not found")
    return FileResponse(path, media_type="image/jpeg")


# ---------------------------------------------------------------------------
# Archive: summary, PDF export, delete
# ---------------------------------------------------------------------------

def _range_bounds(date_from: str, date_to: str, tz_offset: int):
    """The viewer's local days (inclusive), as a UTC [start, end) window."""
    try:
        d1 = datetime.datetime.strptime(date_from, "%Y-%m-%d")
        d2 = datetime.datetime.strptime(date_to, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if d2 < d1:
        raise HTTPException(400, "The 'to' date is before the 'from' date")
    offset = datetime.timedelta(minutes=tz_offset)
    start = d1 - offset
    end = d2 + datetime.timedelta(days=1) - offset  # exclusive
    return start, end, offset


def _get_employee_checked(db: Session, admin, employee_id: int) -> Employee:
    employee = db.query(Employee).filter(Employee.id == employee_id).first()
    if not employee:
        raise HTTPException(404, "Employee not found")
    visible_ids = get_visible_employee_ids(db, admin)
    if visible_ids is not None and employee_id not in visible_ids:
        raise HTTPException(403, "You are not assigned to this employee")
    return employee


def _range_query(db: Session, employee_id: int, start, end):
    return db.query(Screenshot).filter(
        Screenshot.employee_id == employee_id,
        Screenshot.ts >= start,
        Screenshot.ts < end,
    )


def _safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_") or "employee"


@router.get("/archive/summary")
def archive_summary(
    employee_id: int,
    date_from: str,
    date_to: str,
    tz_offset: int = Query(0, description="Minutes the viewer's local time is ahead of UTC"),
    db: Session = Depends(get_db),
    admin=Depends(get_current_admin),
):
    _get_employee_checked(db, admin, employee_id)
    start, end, _ = _range_bounds(date_from, date_to, tz_offset)

    shots = _range_query(db, employee_id, start, end).order_by(Screenshot.ts).all()
    total_bytes = sum(file_size(s.filepath) for s in shots)
    return {
        "count": len(shots),
        "bytes": total_bytes,
        "first": shots[0].ts.isoformat() if shots else None,
        "last": shots[-1].ts.isoformat() if shots else None,
        "max_export": MAX_EXPORT_SHOTS,
    }


@router.get("/archive/export")
def archive_export(
    employee_id: int,
    date_from: str,
    date_to: str,
    tz_offset: int = Query(0, description="Minutes the viewer's local time is ahead of UTC"),
    db: Session = Depends(get_db),
    admin=Depends(get_current_admin),
):
    """
    Builds a PDF of the screenshots in the range (a ZIP of PDFs when there are many).
    The X-Export-Until header is the timestamp of the newest screenshot included;
    send it back when deleting so nothing captured later gets removed.
    """
    employee = _get_employee_checked(db, admin, employee_id)
    start, end, offset = _range_bounds(date_from, date_to, tz_offset)

    shots = _range_query(db, employee_id, start, end).order_by(Screenshot.ts).all()
    if not shots:
        raise HTTPException(404, "No screenshots in that date range")
    if len(shots) > MAX_EXPORT_SHOTS:
        raise HTTPException(
            400,
            f"That range has {len(shots)} screenshots. Pick a shorter range (limit {MAX_EXPORT_SHOTS} per export).",
        )

    if not _export_lock.acquire(blocking=False):
        raise HTTPException(429, "Another export is running. Try again in a minute.")

    work_dir = tempfile.mkdtemp(prefix="watchtower_export_")

    def cleanup():
        shutil.rmtree(work_dir, ignore_errors=True)
        _export_lock.release()

    try:
        rows = [
            ((s.ts + offset).strftime("%Y-%m-%d %H:%M:%S"), s.clicks_last_minute, s.region_status, s.filepath)
            for s in shots
        ]
        label = date_from if date_from == date_to else f"{date_from} to {date_to}"
        pdf_paths = build_pdfs(rows, employee.name, label, work_dir)

        base = f"{_safe_name(employee.name)}_{date_from}_{date_to}"
        if len(pdf_paths) == 1:
            out_path, media_type, out_name = pdf_paths[0], "application/pdf", f"{base}.pdf"
        else:
            out_path = os.path.join(work_dir, f"{base}.zip")
            with zipfile.ZipFile(out_path, "w", zipfile.ZIP_STORED) as z:
                for p in pdf_paths:
                    z.write(p, arcname=f"{base}_{os.path.basename(p)}")
            media_type, out_name = "application/zip", f"{base}.zip"
    except Exception:
        cleanup()
        raise HTTPException(500, "Could not build the PDF")

    return FileResponse(
        out_path,
        media_type=media_type,
        filename=out_name,
        headers={
            "X-Export-Until": shots[-1].ts.isoformat(),
            "X-Export-Count": str(len(shots)),
            "Access-Control-Expose-Headers": "X-Export-Until, X-Export-Count",
        },
        background=BackgroundTask(cleanup),
    )


@router.delete("/archive")
def archive_delete(
    employee_id: int,
    date_from: str,
    date_to: str,
    until: str = Query(None, description="Only delete screenshots at or before this UTC time"),
    tz_offset: int = Query(0),
    db: Session = Depends(get_db),
    owner=Depends(get_current_owner),
):
    """Owner only. Removes the screenshot files and rows for the range (up to `until` if given)."""
    _get_employee_checked(db, owner, employee_id)
    start, end, _ = _range_bounds(date_from, date_to, tz_offset)

    query = _range_query(db, employee_id, start, end)
    if until:
        try:
            until_dt = datetime.datetime.fromisoformat(until)
        except ValueError:
            raise HTTPException(400, "Bad 'until' value")
        query = query.filter(Screenshot.ts <= until_dt)

    deleted = 0
    freed = 0
    for shot in query.all():
        path = screenshot_path(shot.filepath)
        size = file_size(shot.filepath)
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError:
            continue  # file locked or unreadable; leave the row so it can be retried
        freed += size
        db.delete(shot)
        deleted += 1
    db.commit()
    return {"deleted": deleted, "freed_bytes": freed}