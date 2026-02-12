"""
Smart Column Matcher — detects which uploaded CSV/XLSX columns map to system fields.

Strategy:
1. Synonym map: known column name aliases
2. Data-type detection: numeric codes vs text vs amounts
3. Value matching: compare sample values against existing DB SKUs
4. Confidence scoring: 0-1 score for each mapping suggestion
"""

import re
from typing import Optional

# Known synonyms for each target field
SYNONYM_MAP: dict[str, list[str]] = {
    "sku": [
        "article", "article_id", "รหัสสินค้า", "รหัส", "sku", "item_code",
        "item code", "product_code", "barcode", "article no", "article no.",
        "art", "art.", "รหัสสินค้า", "code",
    ],
    "name": [
        "description", "article_name_th", "ชื่อสินค้า", "product_name",
        "item_name", "name", "ชื่อ", "article name", "รายการ", "สินค้า",
    ],
    "brand": [
        "brand", "แบรนด์", "ยี่ห้อ", "brand_name",
    ],
    "category": [
        "category", "หมวดหมู่", "mch2", "mch3", "กลุ่มสินค้า", "ประเภท",
    ],
    "unit": [
        "unit", "หน่วย", "ชื่อหน่วย", "uom",
    ],
    "branch_code": [
        "รหัสสาขา", "branch", "branch_code", "store_code", "store",
    ],
    "branch_name": [
        "ชื่อสาขา", "สาขา", "branch_name", "store_name",
    ],
    "stock_qty": [
        "สต็อกคงเหลือ", "stock", "stock_qty", "quantity", "จำนวนคงเหลือ",
        "on_hand", "qty_on_hand",
    ],
    "sale_qty": [
        "sale_qty", "จำนวนขาย", "sales_qty", "qty_sold", "จำนวน",
    ],
    "sale_amount": [
        "net_inc_tax", "sale_amount", "ยอดขาย", "net_sales", "amount",
        "revenue", "sales_amount",
    ],
    "price": [
        "price", "ราคา", "unit_price", "retail_price", "rp", "ราคาขาย",
    ],
    "zone": [
        "zone", "ภาค", "region", "area",
    ],
    "channel": [
        "ช่องทางการขาย", "channel", "sales_channel",
    ],
    "month": [
        "month", "month_date_id", "เดือน",
    ],
    "year": [
        "year", "year_date_id", "ปี",
    ],
    "min_stock": [
        "min", "ค่า min", "min_stock", "minimum",
    ],
    "rp_type": [
        "rp type", "rp_type", "item_flag", "flag",
    ],
    "factory_code": [
        "vendor_id", "vendor_name", "factory_code", "รหัสโรงงาน",
        "vendor", "bu", "bw", "bp",
    ],
    "item_status": [
        "status", "item_status", "สถานะ", "สถานะสินค้า",
        "status code", "sts",
    ],
    "store_type": [
        "store type", "store_type", "ประเภทสาขา", "ประเภทร้าน",
    ],
    "sale_sqm": [
        "sale_sqm", "sqm", "ตร.ม.", "ตารางเมตร",
    ],
    "max_stock": [
        "max", "ค่า max", "max_stock", "maximum",
    ],
}


def normalize(text: str) -> str:
    """Normalize column name for comparison."""
    text = text.strip().lower()
    text = re.sub(r"[_\-\.]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text


def match_by_synonym(col_name: str) -> Optional[tuple[str, float]]:
    """Match column name against known synonyms."""
    norm = normalize(col_name)
    for target, synonyms in SYNONYM_MAP.items():
        for syn in synonyms:
            if normalize(syn) == norm:
                return (target, 1.0)
            # Partial match
            if norm in normalize(syn) or normalize(syn) in norm:
                return (target, 0.7)
    return None


def detect_data_type(values: list[str]) -> str:
    """Detect the likely data type from sample values."""
    if not values:
        return "unknown"

    numeric_count = 0
    code_count = 0
    for v in values:
        v = str(v).strip()
        if not v or v == "nan":
            continue
        # Pure numeric (could be SKU or quantity)
        try:
            float(v.replace(",", ""))
            numeric_count += 1
            # If it's a long integer (6+ digits), likely a product code
            if re.match(r"^\d{5,}$", v):
                code_count += 1
        except ValueError:
            pass

    total = len([v for v in values if str(v).strip() and str(v).strip() != "nan"])
    if total == 0:
        return "unknown"

    if code_count / total > 0.5:
        return "product_code"
    if numeric_count / total > 0.8:
        return "numeric"
    return "text"


def match_by_data_type(col_name: str, values: list[str]) -> Optional[tuple[str, float]]:
    """Guess field based on data type of values."""
    dtype = detect_data_type(values)
    norm = normalize(col_name)

    if dtype == "product_code":
        return ("sku", 0.5)
    if dtype == "numeric":
        # Check column name hints
        if any(kw in norm for kw in ["stock", "สต็อก", "คงเหลือ"]):
            return ("stock_qty", 0.6)
        if any(kw in norm for kw in ["sale", "ขาย", "qty"]):
            return ("sale_qty", 0.6)
        if any(kw in norm for kw in ["amount", "net", "ยอด", "บาท"]):
            return ("sale_amount", 0.6)
        if any(kw in norm for kw in ["price", "ราคา"]):
            return ("price", 0.6)
    return None


def match_by_value_lookup(values: list[str], existing_skus: set[str]) -> Optional[tuple[str, float]]:
    """Check if sample values overlap with existing SKUs in the DB."""
    if not existing_skus or not values:
        return None

    clean_values = {str(v).strip() for v in values if str(v).strip() and str(v).strip() != "nan"}
    overlap = clean_values & existing_skus
    if len(overlap) > 0:
        confidence = min(len(overlap) / max(len(clean_values), 1), 1.0)
        return ("sku", 0.4 + confidence * 0.5)
    return None


def suggest_column_mappings(
    columns: list[str],
    sample_data: dict[str, list[str]],
    existing_skus: set[str] | None = None,
) -> list[dict]:
    """
    Return suggested mappings for each uploaded column.

    Returns list of:
      {source_column, target_field, confidence, sample_values}
    """
    if existing_skus is None:
        existing_skus = set()

    suggestions = []
    used_targets = set()

    # First pass: try synonym matching (highest confidence)
    for col in columns:
        result = match_by_synonym(col)
        if result:
            target, conf = result
            suggestions.append({
                "source_column": col,
                "target_field": target,
                "confidence": conf,
                "sample_values": [str(v) for v in sample_data.get(col, [])[:5]],
            })
            used_targets.add(target)
        else:
            suggestions.append({
                "source_column": col,
                "target_field": "",
                "confidence": 0.0,
                "sample_values": [str(v) for v in sample_data.get(col, [])[:5]],
            })

    # Second pass: for unmatched columns, try data-type and value lookups
    for i, sug in enumerate(suggestions):
        if sug["target_field"]:
            continue

        col = sug["source_column"]
        values = sample_data.get(col, [])

        # Try value lookup first (for SKU matching)
        result = match_by_value_lookup(values, existing_skus)
        if result and result[0] not in used_targets:
            sug["target_field"] = result[0]
            sug["confidence"] = result[1]
            used_targets.add(result[0])
            continue

        # Try data type detection
        result = match_by_data_type(col, values)
        if result and result[0] not in used_targets:
            sug["target_field"] = result[0]
            sug["confidence"] = result[1]
            used_targets.add(result[0])

    return suggestions


# Available target fields for the UI dropdown
TARGET_FIELDS = [
    {"value": "", "label": "— ไม่เลือก —"},
    {"value": "sku", "label": "รหัสสินค้า (SKU)"},
    {"value": "name", "label": "ชื่อสินค้า"},
    {"value": "brand", "label": "แบรนด์"},
    {"value": "category", "label": "หมวดหมู่"},
    {"value": "unit", "label": "หน่วย"},
    {"value": "price", "label": "ราคา"},
    {"value": "min_stock", "label": "Min Stock"},
    {"value": "max_stock", "label": "Max Stock"},
    {"value": "rp_type", "label": "RP Type / Flag"},
    {"value": "factory_code", "label": "รหัสโรงงาน / Vendor"},
    {"value": "item_status", "label": "สถานะสินค้า (C/D/O/V/SC)"},
    {"value": "branch_code", "label": "รหัสสาขา"},
    {"value": "branch_name", "label": "ชื่อสาขา"},
    {"value": "zone", "label": "ภาค / Zone"},
    {"value": "channel", "label": "ช่องทางการขาย"},
    {"value": "store_type", "label": "ประเภทสาขา"},
    {"value": "stock_qty", "label": "จำนวนสต็อก"},
    {"value": "sale_qty", "label": "จำนวนขาย (ชิ้น)"},
    {"value": "sale_amount", "label": "ยอดขาย (บาท)"},
    {"value": "sale_sqm", "label": "ยอดขาย (ตร.ม.)"},
    {"value": "month", "label": "เดือน"},
    {"value": "year", "label": "ปี"},
]
