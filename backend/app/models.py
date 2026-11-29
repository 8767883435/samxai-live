from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


ROLES = ("admin", "inspector")
DRAWING_STATUSES = ("uploaded", "pending_verification", "verified", "ballooned", "completed")
PENDING_STATUSES = ("uploaded", "pending_verification")
DONE_STATUSES = ("ballooned", "completed")

DIM_TYPES = ("linear", "diameter", "radius", "angle", "thread", "chamfer", "gdt", "surface_finish", "note")
TOL_TYPES = ("explicit", "limit", "general", "none")
INSPECTION_RESULTS = ("PENDING", "OK", "NG")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(20), default="inspector")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Drawing(Base):
    __tablename__ = "drawings"
    id: Mapped[int] = mapped_column(primary_key=True)
    drawing_no: Mapped[str] = mapped_column(String(80), index=True, default="")
    part_no: Mapped[str] = mapped_column(String(80), default="")
    part_name: Mapped[str] = mapped_column(String(160), default="")
    revision: Mapped[str] = mapped_column(String(20), default="")
    customer: Mapped[str] = mapped_column(String(160), default="")
    material: Mapped[str] = mapped_column(String(120), default="")
    thickness: Mapped[str] = mapped_column(String(40), default="")
    general_tolerance: Mapped[str] = mapped_column(String(60), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="uploaded", index=True)
    file_path: Mapped[str] = mapped_column(String(400), default="")
    original_filename: Mapped[str] = mapped_column(String(260), default="")
    mime_type: Mapped[str] = mapped_column(String(80), default="")
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    page_count: Mapped[int] = mapped_column(Integer, default=1)
    balloon_size: Mapped[int] = mapped_column(Integer, default=26)
    template_path: Mapped[str] = mapped_column(String(400), default="")
    template_filename: Mapped[str] = mapped_column(String(260), default="")
    extraction_accuracy: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    has_inspection_plan: Mapped[bool] = mapped_column(Boolean, default=False)
    revision_of_id: Mapped[Optional[int]] = mapped_column(ForeignKey("drawings.id"), nullable=True)
    revision_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    revision_approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    revision_approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    creator: Mapped[Optional[User]] = relationship(foreign_keys=[created_by])
    revision_approver: Mapped[Optional[User]] = relationship(foreign_keys=[revision_approved_by])
    dimensions: Mapped[list["DrawingDimension"]] = relationship(
        back_populates="drawing", cascade="all, delete-orphan", order_by="DrawingDimension.item_no"
    )
    plan_items: Mapped[list["InspectionPlanItem"]] = relationship(
        back_populates="drawing", cascade="all, delete-orphan", order_by="InspectionPlanItem.id"
    )


class DrawingDimension(Base):
    __tablename__ = "drawing_dimensions"
    id: Mapped[int] = mapped_column(primary_key=True)
    drawing_id: Mapped[int] = mapped_column(ForeignKey("drawings.id", ondelete="CASCADE"), index=True)
    item_no: Mapped[int] = mapped_column(Integer, default=1)
    page_no: Mapped[int] = mapped_column(Integer, default=1)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    dim_type: Mapped[str] = mapped_column(String(30), default="linear")
    raw_text: Mapped[str] = mapped_column(String(240), default="")
    nominal: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    nominal_text: Mapped[str] = mapped_column(String(80), default="")
    unit: Mapped[str] = mapped_column(String(20), default="mm")
    tol_type: Mapped[str] = mapped_column(String(20), default="general")
    tol_source: Mapped[str] = mapped_column(String(80), default="")
    upper_tol: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    lower_tol: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    min_limit: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_limit: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    gdt_symbol: Mapped[str] = mapped_column(String(40), default="")
    gdt_datum: Mapped[str] = mapped_column(String(40), default="")
    zone_or_note: Mapped[str] = mapped_column(String(240), default="")
    source: Mapped[str] = mapped_column(String(30), default="ocr")
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    needs_verification: Mapped[bool] = mapped_column(Boolean, default=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verified_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    bbox_x: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    bbox_y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    bbox_w: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    bbox_h: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    balloon_x: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    balloon_y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    drawing: Mapped[Drawing] = relationship(back_populates="dimensions")
    verifier: Mapped[Optional[User]] = relationship()


class Instrument(Base):
    __tablename__ = "instruments"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(60), default="caliper")
    supported_types: Mapped[str] = mapped_column(String(200), default="linear,diameter")
    range_min: Mapped[float] = mapped_column(Float, default=0.0)
    range_max: Mapped[float] = mapped_column(Float, default=150.0)
    unit: Mapped[str] = mapped_column(String(20), default="mm")
    resolution: Mapped[float] = mapped_column(Float, default=0.01)
    min_tolerance_band: Mapped[float] = mapped_column(Float, default=0.05)
    calibration_due: Mapped[str] = mapped_column(String(40), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(String(240), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class InspectionPlanItem(Base):
    __tablename__ = "inspection_plan_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    drawing_id: Mapped[int] = mapped_column(ForeignKey("drawings.id", ondelete="CASCADE"), index=True)
    dimension_id: Mapped[int] = mapped_column(ForeignKey("drawing_dimensions.id", ondelete="CASCADE"), unique=True, index=True)
    method: Mapped[str] = mapped_column(String(120), default="Dimensional Measurement")
    suggested_instrument_id: Mapped[Optional[int]] = mapped_column(ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True)
    instrument_id: Mapped[Optional[int]] = mapped_column(ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True)
    instrument_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    frequency: Mapped[str] = mapped_column(String(80), default="100% / First-Off")
    sample_size: Mapped[str] = mapped_column(String(40), default="5 pcs")
    measured_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    measured_text: Mapped[str] = mapped_column(String(80), default="")
    result: Mapped[str] = mapped_column(String(20), default="PENDING")
    remarks: Mapped[str] = mapped_column(String(240), default="")
    inspected_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    drawing: Mapped[Drawing] = relationship(back_populates="plan_items")
    dimension: Mapped[DrawingDimension] = relationship()
    suggested_instrument: Mapped[Optional[Instrument]] = relationship(foreign_keys=[suggested_instrument_id])
    instrument: Mapped[Optional[Instrument]] = relationship(foreign_keys=[instrument_id])


class ActivityLog(Base):
    __tablename__ = "activity_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(60))
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    user: Mapped[Optional[User]] = relationship()
