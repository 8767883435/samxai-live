from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    id: int
    username: str
    full_name: str
    role: str
    is_active: bool
    must_change_password: bool
    created_at: datetime
    model_config = {"from_attributes": True}


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    full_name: str = Field(default="", max_length=120)
    password: str = Field(min_length=8, max_length=128)
    role: str = "inspector"


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=120)
    role: Optional[str] = None
    is_active: Optional[bool] = None
    new_password: Optional[str] = Field(default=None, min_length=8, max_length=128)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class DrawingUpdate(BaseModel):
    drawing_no: Optional[str] = Field(default=None, max_length=80)
    part_no: Optional[str] = Field(default=None, max_length=80)
    part_name: Optional[str] = Field(default=None, max_length=160)
    revision: Optional[str] = Field(default=None, max_length=20)
    customer: Optional[str] = Field(default=None, max_length=160)
    material: Optional[str] = Field(default=None, max_length=120)
    thickness: Optional[str] = Field(default=None, max_length=40)
    general_tolerance: Optional[str] = Field(default=None, max_length=60)
    notes: Optional[str] = None
    status: Optional[str] = None
    balloon_size: Optional[int] = Field(default=None, ge=16, le=64)
    revision_of_id: Optional[int] = None


class DrawingOut(BaseModel):
    id: int
    drawing_no: str
    part_no: str
    part_name: str
    revision: str
    customer: str
    material: str
    thickness: str
    general_tolerance: str
    notes: str
    status: str
    original_filename: str
    mime_type: str
    file_size_bytes: int
    page_count: int
    balloon_size: int = 26
    template_filename: str = ""
    extraction_accuracy: Optional[float] = None
    has_inspection_plan: bool
    revision_of_id: Optional[int] = None
    revision_approved: bool = False
    revision_approved_by_name: str = ""
    revision_approved_at: Optional[datetime] = None
    created_by: Optional[int] = None
    created_by_name: str = ""
    dimension_count: int = 0
    unverified_count: int = 0
    created_at: datetime
    updated_at: Optional[datetime] = None
    model_config = {"from_attributes": True}


class DimensionCreate(BaseModel):
    page_no: int = Field(default=1, ge=1)
    quantity: int = Field(default=1, ge=1)
    dim_type: str = "linear"
    raw_text: str = Field(default="", max_length=240)
    nominal: Optional[float] = None
    nominal_text: str = Field(default="", max_length=80)
    unit: str = Field(default="mm", max_length=20)
    tol_type: str = "explicit"
    upper_tol: Optional[float] = None
    lower_tol: Optional[float] = None
    gdt_symbol: str = Field(default="", max_length=40)
    gdt_datum: str = Field(default="", max_length=40)
    zone_or_note: str = Field(default="", max_length=240)
    verified: bool = True
    bbox_x: Optional[float] = None
    bbox_y: Optional[float] = None
    bbox_w: Optional[float] = None
    bbox_h: Optional[float] = None
    balloon_x: Optional[float] = None
    balloon_y: Optional[float] = None


class CropOcrRequest(BaseModel):
    page_no: int = Field(default=1, ge=1)
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(gt=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)


class DimensionUpdate(BaseModel):
    item_no: Optional[int] = Field(default=None, ge=1)
    page_no: Optional[int] = Field(default=None, ge=1)
    quantity: Optional[int] = Field(default=None, ge=1)
    dim_type: Optional[str] = None
    raw_text: Optional[str] = Field(default=None, max_length=240)
    nominal: Optional[float] = None
    nominal_text: Optional[str] = Field(default=None, max_length=80)
    unit: Optional[str] = Field(default=None, max_length=20)
    tol_type: Optional[str] = None
    upper_tol: Optional[float] = None
    lower_tol: Optional[float] = None
    gdt_symbol: Optional[str] = Field(default=None, max_length=40)
    gdt_datum: Optional[str] = Field(default=None, max_length=40)
    zone_or_note: Optional[str] = Field(default=None, max_length=240)
    needs_verification: Optional[bool] = None
    verified: Optional[bool] = None
    balloon_x: Optional[float] = None
    balloon_y: Optional[float] = None


class DimensionOut(BaseModel):
    id: int
    drawing_id: int
    item_no: int
    page_no: int
    quantity: int = 1
    dim_type: str
    raw_text: str
    nominal: Optional[float] = None
    nominal_text: str
    unit: str
    tol_type: str
    tol_source: str = ""
    upper_tol: Optional[float] = None
    lower_tol: Optional[float] = None
    min_limit: Optional[float] = None
    max_limit: Optional[float] = None
    gdt_symbol: str
    gdt_datum: str
    zone_or_note: str
    source: str
    confidence: float
    needs_verification: bool
    verified: bool
    verified_by_name: str = ""
    bbox_x: Optional[float] = None
    bbox_y: Optional[float] = None
    bbox_w: Optional[float] = None
    bbox_h: Optional[float] = None
    balloon_x: Optional[float] = None
    balloon_y: Optional[float] = None
    model_config = {"from_attributes": True}


class InstrumentCreate(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=2, max_length=120)
    category: str = Field(default="caliper", max_length=60)
    supported_types: str = Field(default="linear,diameter", max_length=200)
    range_min: float = 0.0
    range_max: float = 150.0
    unit: str = Field(default="mm", max_length=20)
    resolution: float = 0.01
    min_tolerance_band: float = 0.05
    calibration_due: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=240)


class InstrumentUpdate(BaseModel):
    code: Optional[str] = Field(default=None, max_length=60)
    name: Optional[str] = Field(default=None, max_length=120)
    category: Optional[str] = Field(default=None, max_length=60)
    supported_types: Optional[str] = Field(default=None, max_length=200)
    range_min: Optional[float] = None
    range_max: Optional[float] = None
    unit: Optional[str] = Field(default=None, max_length=20)
    resolution: Optional[float] = None
    min_tolerance_band: Optional[float] = None
    calibration_due: Optional[str] = Field(default=None, max_length=40)
    is_active: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=240)


class InstrumentOut(BaseModel):
    id: int
    code: str
    name: str
    category: str
    supported_types: str
    range_min: float
    range_max: float
    unit: str
    resolution: float
    min_tolerance_band: float
    calibration_due: str
    is_active: bool
    notes: str
    model_config = {"from_attributes": True}


class InspectionPlanItemUpdate(BaseModel):
    method: Optional[str] = Field(default=None, max_length=120)
    instrument_id: Optional[int] = None
    instrument_approved: Optional[bool] = None
    frequency: Optional[str] = Field(default=None, max_length=80)
    sample_size: Optional[str] = Field(default=None, max_length=40)
    measured_value: Optional[float] = None
    measured_text: Optional[str] = Field(default=None, max_length=80)
    result: Optional[str] = None
    remarks: Optional[str] = Field(default=None, max_length=240)


class InspectionPlanItemOut(BaseModel):
    id: int
    drawing_id: int
    dimension_id: int
    item_no: int = 0
    quantity: int = 1
    dim_type: str = ""
    nominal: Optional[float] = None
    nominal_text: str = ""
    unit: str = "mm"
    tol_source: str = ""
    upper_tol: Optional[float] = None
    lower_tol: Optional[float] = None
    min_limit: Optional[float] = None
    max_limit: Optional[float] = None
    method: str
    suggested_instrument_id: Optional[int] = None
    suggested_instrument_name: str = ""
    instrument_id: Optional[int] = None
    instrument_name: str = ""
    instrument_code: str = ""
    instrument_approved: bool
    frequency: str
    sample_size: str
    measured_value: Optional[float] = None
    measured_text: str
    result: str
    remarks: str
    model_config = {"from_attributes": True}
