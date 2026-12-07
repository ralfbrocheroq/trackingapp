import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.models import Employee, WorkSession, Screenshot, BreakEvent
from app.utils.security import get_current_admin, get_current_owner, get_visible_employee_ids, generate_agent_token

router = APIRouter(prefix="/employees", tags=["employees"])

# A client uploads a screenshot every few seconds; silence longer than this means offline.
ONLINE_WINDOW_SECONDS = 90


class CreateEmployeeRequest(BaseModel):
    name: str
    email: EmailStr


@router.get("")
def list_employees(db: Session = Depends(get_db), admin=Depends(get_current_admin)):
    visible_ids = get_visible_employee_ids(db, admin)
    query = db.query(Employee).filter(Employee.active.is_(True))
    if visible_ids is not None:
        if not visible_ids:
            return []
        query = query.filter(Employee.id.in_(visible_ids))
    employees = query.order_by(Employee.name).all()

    now = datetime.datetime.utcnow()
    result = []
    for e in employees:
        open_session = (
            db.query(WorkSession)
            .filter(WorkSession.employee_id == e.id, WorkSession.logout_at.is_(None))
            .first()
        )
        last_shot = (
            db.query(Screenshot)
            .filter(Screenshot.employee_id == e.id)
            .order_by(Screenshot.ts.desc())
            .first()
        )
        open_break = (
            db.query(BreakEvent)
            .filter(BreakEvent.employee_id == e.id, BreakEvent.end_at.is_(None))
            .first()
        )

        online = False
        if open_session:
            freshest = open_session.login_at
            if last_shot and last_shot.ts > freshest:
                freshest = last_shot.ts
            online = (now - freshest).total_seconds() <= ONLINE_WINDOW_SECONDS

        if not online:
            status = "offline"
        elif open_break:
            status = open_break.break_type  # 'bathroom' | 'break'
        else:
            status = "working"

        result.append({
            "id": e.id,
            "name": e.name,
            "email": e.email,
            "active": e.active,
            "online": online,
            "status": status,
            "last_seen": last_shot.ts.isoformat() if last_shot else None,
            "last_region_status": last_shot.region_status if last_shot else None,
        })
    return result


@router.post("")
def create_employee(body: CreateEmployeeRequest, db: Session = Depends(get_db), owner=Depends(get_current_owner)):
    existing = db.query(Employee).filter(Employee.email == body.email).first()
    if existing:
        raise HTTPException(400, "An employee with that email already exists")
    employee = Employee(name=body.name, email=body.email, agent_token=generate_agent_token())
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return {
        "id": employee.id,
        "name": employee.name,
        "email": employee.email,
        "agent_token": employee.agent_token,
    }


@router.delete("/{employee_id}")
def delete_employee(employee_id: int, db: Session = Depends(get_db), owner=Depends(get_current_owner)):
    employee = db.query(Employee).filter(Employee.id == employee_id).first()
    if not employee:
        raise HTTPException(404, "Employee not found")
    employee.active = False
    db.commit()
    return {"ok": True}


@router.get("/{employee_id}/screenshots")
def list_employee_screenshots(
    employee_id: int,
    limit: int = 60,
    db: Session = Depends(get_db),
    admin=Depends(get_current_admin),
):
    visible_ids = get_visible_employee_ids(db, admin)
    if visible_ids is not None and employee_id not in visible_ids:
        raise HTTPException(403, "You are not assigned to this employee")

    shots = (
        db.query(Screenshot)
        .filter(Screenshot.employee_id == employee_id)
        .order_by(Screenshot.ts.desc())
        .limit(min(max(limit, 1), 200))
        .all()
    )
    return [{
        "id": s.id,
        "ts": s.ts.isoformat(),
        "file_url": f"/screenshots/files/{s.filepath.replace(chr(92), '/')}",
        "clicks_last_minute": s.clicks_last_minute,
        "region_status": s.region_status,
    } for s in shots]