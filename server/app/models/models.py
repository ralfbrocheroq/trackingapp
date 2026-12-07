import datetime
from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, ForeignKey, Float, Text
)
from sqlalchemy.orm import relationship
from app.database import Base


def now():
    return datetime.datetime.utcnow()


class Admin(Base):
    __tablename__ = "admins"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    role = Column(String, nullable=False, default="owner")  # 'owner' | 'manager'
    created_at = Column(DateTime, default=now)

    managed_employees = relationship("ManagerAssignment", back_populates="manager")


class ManagerAssignment(Base):
    """Which employees a manager (role='manager') is allowed to view. Owners see everyone, no rows needed."""
    __tablename__ = "manager_assignments"
    id = Column(Integer, primary_key=True)
    manager_id = Column(Integer, ForeignKey("admins.id"), nullable=False)
    employee_id = Column(Integer, ForeignKey("employees.id"), nullable=False)
    created_at = Column(DateTime, default=now)

    manager = relationship("Admin", back_populates="managed_employees")


class Employee(Base):
    __tablename__ = "employees"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False, index=True)
    agent_token = Column(String, unique=True, nullable=False, index=True)
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=now)

    sessions = relationship("WorkSession", back_populates="employee")
    screenshots = relationship("Screenshot", back_populates="employee")
    breaks = relationship("BreakEvent", back_populates="employee")
    clicks = relationship("ClickSample", back_populates="employee")


class WorkSession(Base):
    __tablename__ = "work_sessions"
    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("employees.id"), nullable=False)
    login_at = Column(DateTime, default=now)
    logout_at = Column(DateTime, nullable=True)

    employee = relationship("Employee", back_populates="sessions")
    breaks = relationship("BreakEvent", back_populates="session")


class BreakEvent(Base):
    __tablename__ = "break_events"
    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("employees.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("work_sessions.id"), nullable=False)
    break_type = Column(String, nullable=False)  # 'bathroom' | 'break'
    start_at = Column(DateTime, default=now)
    end_at = Column(DateTime, nullable=True)
    duration_seconds = Column(Integer, nullable=True)
    flagged = Column(Boolean, default=False)
    flag_reason = Column(String, nullable=True)

    employee = relationship("Employee", back_populates="breaks")
    session = relationship("WorkSession", back_populates="breaks")


class Screenshot(Base):
    __tablename__ = "screenshots"
    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("employees.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("work_sessions.id"), nullable=True)
    ts = Column(DateTime, default=now)
    filepath = Column(String, nullable=False)
    clicks_last_minute = Column(Integer, default=0)
    region_status = Column(String, default="other")  # 'available' | 'flagged' | 'other'

    employee = relationship("Employee", back_populates="screenshots")


class ClickSample(Base):
    """One row per minute per employee -- lets us roll up to hour/day cheaply."""
    __tablename__ = "click_samples"
    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("employees.id"), nullable=False)
    minute_ts = Column(DateTime, nullable=False)
    count = Column(Integer, default=0)

    employee = relationship("Employee", back_populates="clicks")


class RegionConfig(Base):
    """Singleton row describing the admin-drawn 'availability' square."""
    __tablename__ = "region_config"
    id = Column(Integer, primary_key=True)
    label = Column(String, default="Availability indicator")
    x_pct = Column(Float, nullable=False)
    y_pct = Column(Float, nullable=False)
    w_pct = Column(Float, nullable=False)
    h_pct = Column(Float, nullable=False)
    mode = Column(String, nullable=False)  # 'color' | 'text'
    expected_color_hex = Column(String, nullable=True)
    color_tolerance = Column(Integer, default=40)
    flagged_color_hex = Column(String, nullable=True)
    flagged_color_tolerance = Column(Integer, default=40)
    expected_text = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=now)