from pydantic import BaseModel
from typing import Optional
from datetime import datetime


# ─── Product ───
class ProductBase(BaseModel):
    sku: str
    name: str
    brand: str = ""
    category: str = ""
    unit: str = "ชิ้น"
    min_stock: float = 0
    max_stock: float = 0
    price: float = 0
    factory_code: str = ""
    rp_type: str = ""


class ProductCreate(ProductBase):
    pass


class ProductUpdate(BaseModel):
    name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    unit: Optional[str] = None
    min_stock: Optional[float] = None
    max_stock: Optional[float] = None
    price: Optional[float] = None
    factory_code: Optional[str] = None
    rp_type: Optional[str] = None


class ProductOut(ProductBase):
    id: int
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


# ─── Branch ───
class BranchBase(BaseModel):
    code: str
    name: str
    zone: str = ""
    channel: str = ""
    store_type: str = ""


class BranchCreate(BranchBase):
    pass


class BranchOut(BranchBase):
    id: int


# ─── Stock Record ───
class StockRecordOut(BaseModel):
    id: int
    product_id: int
    branch_id: int
    stock_qty: float
    record_date: str
    source: str = ""
    item_status: str = ""
    is_dc: bool = False
    product_sku: Optional[str] = None
    product_name: Optional[str] = None
    branch_code: Optional[str] = None
    branch_name: Optional[str] = None


# ─── Sales Record ───
class SalesRecordOut(BaseModel):
    id: int
    product_id: int
    branch_id: int
    sale_qty: float
    sale_amount: float
    sale_sqm: float = 0
    month: str = ""
    year: int = 0
    source: str = ""
    product_sku: Optional[str] = None
    product_name: Optional[str] = None
    branch_code: Optional[str] = None
    branch_name: Optional[str] = None


# ─── Display Item ───
class DisplayItemBase(BaseModel):
    product_id: int
    branch_id: int
    has_display: bool = False
    real_price: float = 0
    store_price: float = 0
    status: str = ""
    note: str = ""


class DisplayItemCreate(DisplayItemBase):
    pass


class DisplayItemOut(DisplayItemBase):
    id: int
    checked_at: Optional[str] = None
    product_sku: Optional[str] = None
    product_name: Optional[str] = None
    branch_code: Optional[str] = None
    branch_name: Optional[str] = None
    price_mismatch: bool = False


# ─── Upload Session ───
class UploadSessionOut(BaseModel):
    id: int
    filename: str
    file_type: str = ""
    source_system: str = ""
    total_rows: int = 0
    matched_rows: int = 0
    unmatched_rows: int = 0
    status: str = "pending"
    column_mapping: str = "{}"
    created_at: Optional[str] = None


# ─── Column Mapping ───
class ColumnMappingSuggestion(BaseModel):
    source_column: str
    target_field: str
    confidence: float = 0.0
    sample_values: list[str] = []


class ColumnMappingRequest(BaseModel):
    session_id: int
    mappings: dict[str, str]  # source_col -> target_field


# ─── Comparison ───
class ComparisonRow(BaseModel):
    file_sku: str
    file_data: dict
    system_data: Optional[dict] = None
    matched: bool = False
    differences: list[str] = []


class ComparisonResult(BaseModel):
    session_id: int
    total_file_rows: int
    matched_count: int
    unmatched_count: int
    rows: list[ComparisonRow]


# ─── Stock Alert ───
class StockAlert(BaseModel):
    product_id: int
    product_sku: str
    product_name: str
    branch_code: str
    branch_name: str
    current_stock: float
    min_stock: float
    max_stock: float
    alert_type: str  # "below_min", "no_movement", "no_display", "price_mismatch"
    message: str


# ─── Sales Target ───
class SalesTargetCreate(BaseModel):
    branch_id: Optional[int] = None
    product_id: Optional[int] = None
    factory_code: str = ""
    year: int
    month: str = ""
    target_qty: float = 0
    target_amount: float = 0


class SalesTargetOut(SalesTargetCreate):
    id: int


# ─── PC Commission ───
class PCCommissionRuleCreate(BaseModel):
    name: str
    factory_code: str = ""
    category: str = ""
    min_qty: float = 0
    max_qty: float = 999999
    commission_rate: float = 0
    commission_per_unit: float = 0
    is_active: bool = True


class PCCommissionRuleOut(PCCommissionRuleCreate):
    id: int


# ─── Purchase Order ───
class POCreate(BaseModel):
    po_number: str
    branch_id: Optional[int] = None
    product_id: Optional[int] = None
    order_qty: float = 0
    received_qty: float = 0
    pending_qty: float = 0
    status: str = "pending"
    order_date: str = ""
    expected_date: str = ""
    note: str = ""
    source: str = ""


class POOut(POCreate):
    id: int
    product_sku: Optional[str] = None
    product_name: Optional[str] = None
    branch_code: Optional[str] = None
    branch_name: Optional[str] = None
    created_at: Optional[str] = None
