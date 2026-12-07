import os
import secrets
import datetime
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from app.database import get_db, DATA_DIR
from app.models.models import Admin, Employee, ManagerAssignment


def _load_jwt_secret() -> str:
    """Env var wins; otherwise generate once and keep it in server/data (which is gitignored)."""
    env = os.environ.get("WATCHTOWER_JWT_SECRET")
    if env:
        return env
    path = os.path.join(DATA_DIR, "jwt_secret.txt")
    if os.path.exists(path):
        with open(path) as f:
            return f.read().strip()
    secret = secrets.token_urlsafe(48)
    with open(path, "w") as f:
        f.write(secret)
    return secret


JWT_SECRET = _load_jwt_secret()
JWT_ALGO = "HS256"
JWT_EXPIRE_HOURS = 12

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


def generate_agent_token() -> str:
    return secrets.token_urlsafe(32)


def create_admin_token(admin: Admin) -> str:
    payload = {
        "sub": str(admin.id),
        "type": "admin",
        "name": admin.name,
        "role": admin.role,
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=JWT_EXPIRE_HOURS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGO)


def get_current_admin(
    creds: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Admin:
    """Accepts BOTH roles ('owner' and 'manager') -- use this for read endpoints they can both access."""
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing token")
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=[JWT_ALGO])
        if payload.get("type") != "admin":
            raise JWTError("wrong token type")
        admin_id = int(payload["sub"])
    except (JWTError, KeyError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    admin = db.query(Admin).filter(Admin.id == admin_id).first()
    if not admin:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Admin not found")
    return admin


def get_current_owner(admin: Admin = Depends(get_current_admin)) -> Admin:
    """Owner-only -- use this for anything that creates/edits/deletes data (employees, region config, managers)."""
    if admin.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This action requires owner access")
    return admin


def get_visible_employee_ids(db: Session, admin: Admin):
    """
    Returns None if the admin can see ALL employees (owner),
    or a list of employee IDs if they're restricted to assigned ones (manager).
    """
    if admin.role == "owner":
        return None
    rows = db.query(ManagerAssignment).filter(ManagerAssignment.manager_id == admin.id).all()
    return [r.employee_id for r in rows]


def get_current_employee(
    creds: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Employee:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing agent token")
    employee = db.query(Employee).filter(Employee.agent_token == creds.credentials).first()
    if not employee or not employee.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown or inactive agent token")
    return employee