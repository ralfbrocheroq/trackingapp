from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.models import RegionConfig
from app.utils.security import get_current_admin, get_current_owner, get_current_employee

router = APIRouter(prefix="/region-config", tags=["region-config"])


class RegionConfigRequest(BaseModel):
    label: str = "Availability indicator"
    x_pct: float
    y_pct: float
    w_pct: float
    h_pct: float
    mode: str      # 'color' | 'text'
    expected_color_hex: Optional[str] = None
    color_tolerance: int = 40
    flagged_color_hex: Optional[str] = None
    flagged_color_tolerance: int = 40
    expected_text: Optional[str] = None


def _serialize(cfg: RegionConfig):
    return {
        "id": cfg.id,
        "label": cfg.label,
        "x_pct": cfg.x_pct,
        "y_pct": cfg.y_pct,
        "w_pct": cfg.w_pct,
        "h_pct": cfg.h_pct,
        "mode": cfg.mode,
        "expected_color_hex": cfg.expected_color_hex,
        "color_tolerance": cfg.color_tolerance,
        "flagged_color_hex": cfg.flagged_color_hex,
        "flagged_color_tolerance": cfg.flagged_color_tolerance,
        "expected_text": cfg.expected_text,
        "updated_at": cfg.updated_at.isoformat(),
    }


@router.get("/admin")
def get_region_config_admin(db: Session = Depends(get_db), admin=Depends(get_current_admin)):
    cfg = db.query(RegionConfig).first()
    return _serialize(cfg) if cfg else None


@router.post("/admin")
def set_region_config(body: RegionConfigRequest, db: Session = Depends(get_db), owner=Depends(get_current_owner)):
    if body.mode not in ("color", "text"):
        raise HTTPException(400, "mode must be 'color' or 'text'")
    if body.mode == "color" and not body.expected_color_hex:
        raise HTTPException(400, "expected_color_hex is required when mode is 'color'")
    if body.mode == "text" and not body.expected_text:
        raise HTTPException(400, "expected_text is required when mode is 'text'")

    cfg = db.query(RegionConfig).first()
    if not cfg:
        cfg = RegionConfig()
        db.add(cfg)

    cfg.label = body.label
    cfg.x_pct = body.x_pct
    cfg.y_pct = body.y_pct
    cfg.w_pct = body.w_pct
    cfg.h_pct = body.h_pct
    cfg.mode = body.mode
    cfg.expected_color_hex = body.expected_color_hex
    cfg.color_tolerance = body.color_tolerance
    cfg.flagged_color_hex = body.flagged_color_hex
    cfg.flagged_color_tolerance = body.flagged_color_tolerance
    cfg.expected_text = body.expected_text

    db.commit()
    db.refresh(cfg)
    return _serialize(cfg)


@router.get("/agent")
def get_region_config_agent(db: Session = Depends(get_db), employee=Depends(get_current_employee)):
    """Employee client polls this so it knows what square to sample and what counts as 'available'."""
    cfg = db.query(RegionConfig).first()
    return _serialize(cfg) if cfg else None
