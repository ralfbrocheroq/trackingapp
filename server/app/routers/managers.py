from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.models import Admin, Employee, ManagerAssignment
from app.utils.security import get_current_owner, hash_password

router = APIRouter(prefix="/managers", tags=["managers"])


class CreateManagerRequest(BaseModel):
    name: str
    email: EmailStr
    password: str


class AssignEmployeeRequest(BaseModel):
    employee_id: int


def _serialize_manager(m: Admin, db: Session):
    assignments = db.query(ManagerAssignment).filter(ManagerAssignment.manager_id == m.id).all()
    employee_ids = [a.employee_id for a in assignments]
    return {
        "id": m.id,
        "name": m.name,
        "email": m.email,
        "role": m.role,
        "assigned_employee_ids": employee_ids,
    }


@router.get("")
def list_managers(db: Session = Depends(get_db), owner=Depends(get_current_owner)):
    managers = db.query(Admin).filter(Admin.role == "manager").all()
    return [_serialize_manager(m, db) for m in managers]


@router.post("")
def create_manager(body: CreateManagerRequest, db: Session = Depends(get_db), owner=Depends(get_current_owner)):
    existing = db.query(Admin).filter(Admin.email == body.email).first()
    if existing:
        raise HTTPException(400, "An account with that email already exists")
    manager = Admin(
        name=body.name,
        email=body.email,
        password_hash=hash_password(body.password),
        role="manager",
    )
    db.add(manager)
    db.commit()
    db.refresh(manager)
    return _serialize_manager(manager, db)


@router.delete("/{manager_id}")
def delete_manager(manager_id: int, db: Session = Depends(get_db), owner=Depends(get_current_owner)):
    manager = db.query(Admin).filter(Admin.id == manager_id, Admin.role == "manager").first()
    if not manager:
        raise HTTPException(404, "Manager not found")
    db.query(ManagerAssignment).filter(ManagerAssignment.manager_id == manager_id).delete()
    db.delete(manager)
    db.commit()
    return {"ok": True}


@router.post("/{manager_id}/assignments")
def assign_employee(manager_id: int, body: AssignEmployeeRequest, db: Session = Depends(get_db), owner=Depends(get_current_owner)):
    manager = db.query(Admin).filter(Admin.id == manager_id, Admin.role == "manager").first()
    if not manager:
        raise HTTPException(404, "Manager not found")
    employee = db.query(Employee).filter(Employee.id == body.employee_id).first()
    if not employee:
        raise HTTPException(404, "Employee not found")

    existing = (
        db.query(ManagerAssignment)
        .filter(ManagerAssignment.manager_id == manager_id, ManagerAssignment.employee_id == body.employee_id)
        .first()
    )
    if existing:
        return _serialize_manager(manager, db)

    db.add(ManagerAssignment(manager_id=manager_id, employee_id=body.employee_id))
    db.commit()
    return _serialize_manager(manager, db)


@router.delete("/{manager_id}/assignments/{employee_id}")
def unassign_employee(manager_id: int, employee_id: int, db: Session = Depends(get_db), owner=Depends(get_current_owner)):
    db.query(ManagerAssignment).filter(
        ManagerAssignment.manager_id == manager_id,
        ManagerAssignment.employee_id == employee_id,
    ).delete()
    db.commit()
    return {"ok": True}