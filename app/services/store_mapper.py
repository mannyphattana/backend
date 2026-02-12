"""
Store-specific column auto-mapper for DH (DoHome), HP (HomePro), MH (MegaHome).

Each store chain has its own CSV format. This module defines:
1. Format detection rules
2. Pre-defined column mappings per store
3. Special parsers for complex formats (e.g. HP multi-row headers)
"""

import os
import re
import pandas as pd
from typing import Optional
from datetime import datetime

# ─── Store Format Definitions ───

STORE_FORMATS = {
    "DH": {
        "name": "DoHome",
        "description": "ไฟล์ยอดขาย/สต็อก DoHome",
        "formats": [
            {
                "id": "dh_sales",
                "name": "ยอดขาย DH",
                "detect_keywords": ["เลขที่เอกสาร", "มูลค่าสินค้า", "Vendor Name"],
                "header_row": 0,
                "column_map": {
                    "รหัสสินค้า": "sku",
                    "ชื่อสินค้า": "name",
                    "จำนวนขาย": "sale_qty",
                    "มูลค่าสินค้า(รวมVat)": "sale_amount",
                    "Vendor Name": "factory_code",
                    "เลขที่เอกสาร": "document_no",
                },
                "branch_col_index": 1,  # สาขา.1 (2-char branch code)
                "unit_col": "รหัสหน่ื้นฐาน",
            },
            {
                "id": "dh_stock",
                "name": "สต็อก DH",
                "detect_keywords": ["สต็อกคงเหลือ", "ชื่อหน่วย", "รหัสสาขา"],
                "header_row": 0,
                "column_map": {
                    "รหัสสินค้า": "sku",
                    "ชื่อสินค้า": "name",
                    "รหัสสาขา": "branch_code",
                    "ชื่อสาขา": "branch_name",
                    "สต็อกคงเหลือ": "stock_qty",
                    "จำนวนขาย": "sale_qty",
                    "หน่วย": "unit_code",
                    "ชื่อหน่วย": "unit",
                },
            },
        ],
    },
    "HP": {
        "name": "HomePro",
        "description": "ไฟล์ยอดขาย HomePro (Sale Detail By Zone)",
        "formats": [
            {
                "id": "hp_sale_detail",
                "name": "Sale Detail HP",
                "detect_keywords": ["Homepro", "ARTICLE", "STOCK", "AVG"],
                "header_row": 2,  # Row 3 (0-indexed)
                "is_multi_header": True,
                "parse_mode": "hp_sale_detail",
            },
        ],
    },
    "MH": {
        "name": "MegaHome",
        "description": "ไฟล์ยอดขาย MegaHome",
        "formats": [
            {
                "id": "mh_sale_detail",
                "name": "Sale Detail MH",
                "detect_keywords": ["Megahome", "ARTICLE", "STOCK"],
                "header_row": 2,
                "is_multi_header": True,
                "parse_mode": "hp_sale_detail",  # Same format as HP
            },
        ],
    },
}


def detect_store_format(filepath: str, store_chain: str = "") -> Optional[dict]:
    """Auto-detect which store format a file belongs to."""
    ext = os.path.splitext(filepath)[1].lower()
    
    # Read first 5 rows to analyze
    try:
        if ext in (".xlsx", ".xls"):
            df_raw = pd.read_excel(filepath, header=None, nrows=5)
        else:
            for enc in ["utf-8-sig", "utf-8", "tis-620", "cp874"]:
                try:
                    df_raw = pd.read_csv(filepath, header=None, nrows=5, encoding=enc)
                    break
                except (UnicodeDecodeError, UnicodeError):
                    continue
            else:
                df_raw = pd.read_csv(filepath, header=None, nrows=5, encoding="latin-1")
    except Exception:
        return None

    # Flatten all cell values for keyword search
    all_text = " ".join(
        str(v) for row in df_raw.values for v in row if pd.notna(v)
    ).lower()

    # If store_chain specified, only search that store's formats
    stores_to_check = [store_chain] if store_chain and store_chain in STORE_FORMATS else STORE_FORMATS.keys()

    for chain in stores_to_check:
        store = STORE_FORMATS[chain]
        for fmt in store["formats"]:
            keywords = fmt["detect_keywords"]
            matches = sum(1 for kw in keywords if kw.lower() in all_text)
            if matches >= len(keywords) * 0.5:  # 50%+ keyword match
                return {
                    "store_chain": chain,
                    "store_name": store["name"],
                    "format": fmt,
                }

    return None


def parse_hp_sale_detail(filepath: str, store_filter: str = "") -> dict:
    """
    Parse the complex HP/MH Sale Detail CSV with multi-row headers.
    Returns structured data with monthly sales for 2024 & 2025.
    """
    # Read with proper encoding
    ext = os.path.splitext(filepath)[1].lower()
    for enc in ["utf-8-sig", "utf-8", "tis-620", "cp874"]:
        try:
            df = pd.read_csv(filepath, header=None, encoding=enc) if ext == ".csv" else pd.read_excel(filepath, header=None)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    else:
        df = pd.read_csv(filepath, header=None, encoding="latin-1")

    # Header row 3 (index 2) has the main column names
    header_row = df.iloc[2].fillna("")
    headers = [str(v).strip() for v in header_row.values]

    # Data starts from row 5 (index 4)
    data_df = df.iloc[4:].copy()
    data_df.columns = range(len(data_df.columns))
    
    # Drop rows where ARTICLE (col 1) is empty
    data_df = data_df.dropna(subset=[1])
    data_df = data_df[data_df[1].astype(str).str.strip() != ""]

    # Column positions (from analysis):
    # 0: row#, 1: ARTICLE, 2: Description, 3: Code(C/D), 4: RP TYPE
    # 5: ห้าง, 6: รหัสสาขา, 7: สาขา, 8: ภาค, 9: PC, 10: ค่าMin
    # 11-27: STOCK snapshots  
    # 28-39: Sales monthly Jan.25~Dec.25
    # 40: Total.25, 41: AVG.25
    # 42-53: Sales monthly Jan.24~Dec.24
    # 54: Total.24, 55: AVG.24
    # 56: MOS 25, 57: Schematic, 58: MOS 24

    months_25 = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    months_24 = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    rows = []
    products_set = set()
    branches_set = set()

    for _, row in data_df.iterrows():
        try:
            article = str(row[1]).strip()
            if not article or article == "nan":
                continue

            store = str(row[5]).strip() if pd.notna(row[5]) else ""

            # Filter by store if specified
            if store_filter:
                if store_filter == "HP" and store != "Homepro":
                    continue
                if store_filter == "MH" and store != "Megahome":
                    continue

            desc = str(row[2]).strip() if pd.notna(row[2]) else ""
            code = str(row[3]).strip() if pd.notna(row[3]) else ""
            branch_code = str(row[6]).strip() if pd.notna(row[6]) else ""
            branch_name = str(row[7]).strip() if pd.notna(row[7]) else ""
            zone = str(row[8]).strip() if pd.notna(row[8]) else ""
            pc = str(row[9]).strip() if pd.notna(row[9]) else ""

            # Parse min stock
            min_stock = _parse_num(row[10])
            
            # Latest stock (col 27 = most recent stock snapshot)
            latest_stock = _parse_num(row[27]) if len(row) > 27 else 0

            products_set.add(article)
            branches_set.add(branch_code)

            # Sales 2025 (cols 28-39)
            for m_idx, month_name in enumerate(months_25):
                col_idx = 28 + m_idx
                if col_idx < len(row):
                    sale_qty = _parse_num(row[col_idx])
                    if sale_qty != 0:
                        rows.append({
                            "sku": article,
                            "name": desc,
                            "item_status": code,
                            "branch_code": branch_code,
                            "branch_name": branch_name,
                            "zone": zone,
                            "store_chain": "HP" if store == "Homepro" else "MH",
                            "store_name": store,
                            "pc": pc,
                            "min_stock": min_stock,
                            "sale_qty": sale_qty,
                            "month": month_name,
                            "year": 2025,
                            "latest_stock": latest_stock,
                        })

            # Sales 2024 (cols 42-53)
            for m_idx, month_name in enumerate(months_24):
                col_idx = 42 + m_idx
                if col_idx < len(row):
                    sale_qty = _parse_num(row[col_idx])
                    if sale_qty != 0:
                        rows.append({
                            "sku": article,
                            "name": desc,
                            "item_status": code,
                            "branch_code": branch_code,
                            "branch_name": branch_name,
                            "zone": zone,
                            "store_chain": "HP" if store == "Homepro" else "MH",
                            "store_name": store,
                            "pc": pc,
                            "min_stock": min_stock,
                            "sale_qty": sale_qty,
                            "month": month_name,
                            "year": 2024,
                            "latest_stock": latest_stock,
                        })

            # Also record total/avg as summary
            total_25 = _parse_num(row[40]) if len(row) > 40 else 0
            avg_25 = _parse_num(row[41]) if len(row) > 41 else 0
            total_24 = _parse_num(row[54]) if len(row) > 54 else 0
            avg_24 = _parse_num(row[55]) if len(row) > 55 else 0

            # If no monthly data but has totals, add a summary row
            if total_25 == 0 and total_24 == 0 and latest_stock > 0:
                rows.append({
                    "sku": article,
                    "name": desc,
                    "item_status": code,
                    "branch_code": branch_code,
                    "branch_name": branch_name,
                    "zone": zone,
                    "store_chain": "HP" if store == "Homepro" else "MH",
                    "store_name": store,
                    "pc": pc,
                    "min_stock": min_stock,
                    "sale_qty": 0,
                    "month": "",
                    "year": 2025,
                    "latest_stock": latest_stock,
                    "is_stock_only": True,
                })

        except Exception:
            continue

    return {
        "rows": rows,
        "total_rows": len(rows),
        "unique_products": len(products_set),
        "unique_branches": len(branches_set),
    }


def parse_dh_sales(filepath: str) -> dict:
    """Parse DH sales file (transaction-level data)."""
    ext = os.path.splitext(filepath)[1].lower()
    for enc in ["utf-8-sig", "utf-8", "tis-620", "cp874"]:
        try:
            df = pd.read_csv(filepath, encoding=enc) if ext == ".csv" else pd.read_excel(filepath)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    else:
        df = pd.read_csv(filepath, encoding="latin-1")

    cols = df.columns.tolist()
    rows = []
    products_set = set()
    branches_set = set()

    # Extract month/year from filename
    filename = os.path.basename(filepath)
    month_match = re.search(r'(\d{1,2})-(\d{4})', filename)
    file_month = ""
    file_year = 0
    if month_match:
        month_num = int(month_match.group(1))
        file_year = int(month_match.group(2))
        month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        if 1 <= month_num <= 12:
            file_month = month_names[month_num - 1]

    for _, row in df.iterrows():
        try:
            sku = str(row[cols[3]]).strip()  # รหัสสินค้า
            if not sku or sku == "nan":
                continue
            
            # Clean float SKU
            try:
                if float(sku) == int(float(sku)):
                    sku = str(int(float(sku)))
            except (ValueError, OverflowError):
                pass

            name = str(row[cols[4]]).strip() if pd.notna(row[cols[4]]) else ""
            branch_code = str(row[cols[1]]).strip()  # สาขา.1 (2-char)
            sale_qty = _parse_num(row[cols[5]])  # จำนวนขาย
            
            # มูลค่าสินค้า(รวมVat) - may have commas
            sale_amount_str = str(row[cols[6]]).replace(",", "").strip() if pd.notna(row[cols[6]]) else "0"
            try:
                sale_amount = float(sale_amount_str)
            except ValueError:
                sale_amount = 0

            unit = str(row[cols[7]]).strip() if pd.notna(row[cols[7]]) else ""  # รหัสหน่ื้นฐาน
            vendor = str(row[cols[8]]).strip() if pd.notna(row[cols[8]]) else ""  # Vendor Name
            doc_no = str(row[cols[2]]).strip() if pd.notna(row[cols[2]]) else ""

            # Clean float doc_no
            try:
                if float(doc_no) == int(float(doc_no)):
                    doc_no = str(int(float(doc_no)))
            except (ValueError, OverflowError):
                pass

            products_set.add(sku)
            branches_set.add(branch_code)

            rows.append({
                "sku": sku,
                "name": name,
                "branch_code": branch_code,
                "store_chain": "DH",
                "sale_qty": sale_qty,
                "sale_amount": sale_amount,
                "unit": unit,
                "factory_code": vendor,
                "document_no": doc_no,
                "month": file_month,
                "year": file_year,
            })

        except Exception:
            continue

    return {
        "rows": rows,
        "total_rows": len(rows),
        "unique_products": len(products_set),
        "unique_branches": len(branches_set),
        "month": file_month,
        "year": file_year,
    }


def parse_dh_stock(filepath: str) -> dict:
    """Parse DH stock file."""
    ext = os.path.splitext(filepath)[1].lower()
    for enc in ["utf-8-sig", "utf-8", "tis-620", "cp874"]:
        try:
            df = pd.read_csv(filepath, encoding=enc) if ext == ".csv" else pd.read_excel(filepath)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    else:
        df = pd.read_csv(filepath, encoding="latin-1")

    rows = []
    products_set = set()
    branches_set = set()

    for _, row in df.iterrows():
        try:
            sku = str(row.iloc[2]).strip()
            if not sku or sku == "nan":
                continue
            try:
                if float(sku) == int(float(sku)):
                    sku = str(int(float(sku)))
            except (ValueError, OverflowError):
                pass

            branch_code = str(row.iloc[0]).strip()
            branch_name = str(row.iloc[1]).strip() if pd.notna(row.iloc[1]) else ""
            name = str(row.iloc[3]).strip() if pd.notna(row.iloc[3]) else ""
            stock_qty = _parse_num(row.iloc[6])
            sale_qty = _parse_num(row.iloc[7]) if len(row) > 7 else 0

            is_dc = 1 if branch_code.upper() == "DC" else 0

            products_set.add(sku)
            branches_set.add(branch_code)

            rows.append({
                "sku": sku,
                "name": name,
                "branch_code": branch_code,
                "branch_name": branch_name,
                "store_chain": "DH",
                "stock_qty": stock_qty,
                "sale_qty": sale_qty,
                "is_dc": is_dc,
            })
        except Exception:
            continue

    return {
        "rows": rows,
        "total_rows": len(rows),
        "unique_products": len(products_set),
        "unique_branches": len(branches_set),
    }


def _parse_num(val) -> float:
    """Parse a numeric value, handling - , spaces, commas."""
    if pd.isna(val):
        return 0
    s = str(val).strip().replace(",", "").replace(" ", "")
    if not s or s == "-" or s == "nan":
        return 0
    try:
        return float(s)
    except ValueError:
        return 0
