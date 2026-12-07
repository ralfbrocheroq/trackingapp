from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.models import Admin
from app.utils.security import hash_password, verify_password, create_admin_token

router = APIRouter(prefix="/auth", tags=["auth"])


class SetupRequest(BaseModel):
    name: str
    email: EmailStr
    password: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


@router.get("/setup-status")
def setup_status(db: Session = Depends(get_db)):
    return {"needs_setup": db.query(Admin).count() == 0}


@router.post("/setup")
def setup_admin(body: SetupRequest, db: Session = Depends(get_db)):
    if db.query(Admin).count() > 0:
        raise HTTPException(400, "Setup already completed")
    admin = Admin(name=body.name, email=body.email, password_hash=hash_password(body.password))
    db.add(admin)
    db.commit()
    return {"ok": True}


@router.post("/admin/login")
def admin_login(body: LoginRequest, db: Session = Depends(get_db)):
    admin = db.query(Admin).filter(Admin.email == body.email).first()
    if not admin or not verify_password(body.password, admin.password_hash):
        raise HTTPException(401, "Invalid credentials")
    token = create_admin_token(admin)
    return {"token": token, "name": admin.name, "role": admin.role}