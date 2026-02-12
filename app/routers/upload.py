import os
import json
import uuid
from datetime import datetime
from fastapi import APIRouter, UploadFile, File, HTTPException, Form, Query
from app.database import get_db
from app.services.file_parser import parse_file, get_sample_data, UPLOAD_DIR
from app.services import suggest_column_mappings, TARGET_FIELDS
from app.services.store_mapper import (
    STORE_FORMATS, detect_store_format,
    parse_hp_sale_detail, parse_dh_sales, parse_dh_stock,
)

router = APIRouter(prefix="/api/upload", tags=["upload"])


@router.get("/target-fields")
def get_target_fields():
    """Return available target fields for column mapping UI."""
    return {"fields": TARGET_FIELDS}


@router.get("/store-formats")
def get_store_formats():
    """Return available store chains and their format info."""
    result = {}
    for chain, info in STORE_FORMATS.items():
        result[chain] = {
            "name": info["name"],
            "description": info["description"],
            "formats": [
                {"id": f["id"], "name": f["name"]}
                for f in info["formats"]
            ],
        }
    return {"stores": result}


@router.post("/smart-upload")
async def smart_upload(
    file: UploadFile = File(...),
    store_chain: str = Form(""),
):
    """
    Smart upload: select store chain (DH/HP/MH), auto-detect format, auto-map columns.
    """
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".csv", ".xlsx", ".xls"):
        raise HTTPException(400, "Only CSV and XLSX files are supported")

    unique_name = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(UPLOAD_DIR, unique_name)
    content = await file.read()
    with open(filepath, "wb") as f:
        f.write(content)

    try:
        detected = detect_store_format(filepath, store_chain)
        if not detected and not store_chain:
            os.remove(filepath)
            raise HTTPException(400, "ไม่สามารถตรวจจับรูปแบบไฟล์ได้ กรุณาเลือกห้างก่อนอัพโหลด")

        actual_chain = store_chain or (detected["store_chain"] if detected else "")
        format_info = detected["format"] if detected else None
        format_id = format_info["id"] if format_info else ""

        if format_id in ("hp_sale_detail", "mh_sale_detail"):
            parsed = parse_hp_sale_detail(filepath, actual_chain)
        elif format_id == "dh_sales" or (actual_chain == "DH" and _is_dh_sales(filepath)):
            parsed = parse_dh_sales(filepath)
        elif format_id == "dh_stock" or (actual_chain == "DH" and _is_dh_stock(filepath)):
            parsed = parse_dh_stock(filepath)
        else:
            if actual_chain == "DH":
                try:
                    parsed = parse_dh_sales(filepath)
                    if parsed["total_rows"] == 0:
                        parsed = parse_dh_stock(filepath)
                except Exception:
                    parsed = parse_dh_stock(filepath)
            else:
                parsed = parse_hp_sale_detail(filepath, actual_chain)

        if not parsed or parsed["total_rows"] == 0:
            os.remove(filepath)
            raise HTTPException(400, "ไม่พบข้อมูลในไฟล์ หรือรูปแบบไฟล์ไม่ตรง")

        with get_db() as conn:
            cur = conn.execute(
                """INSERT INTO upload_sessions
                   (filename, file_type, source_system, total_rows, status, store_chain, column_mapping)
                   VALUES (?, ?, ?, ?, 'preview', ?, ?)""",
                (file.filename, ext, actual_chain, parsed["total_rows"],
                 actual_chain,
                 json.dumps({"saved_file": unique_name, "format_id": format_id})),
            )
            session_id = cur.lastrowid

        sample_rows = parsed["rows"][:20]
        return {
            "session_id": session_id,
            "filename": file.filename,
            "store_chain": actual_chain,
            "store_name": STORE_FORMATS.get(actual_chain, {}).get("name", actual_chain),
            "detected_format": format_id,
            "total_rows": parsed["total_rows"],
            "products_found": parsed.get("unique_products", 0),
            "branches_found": parsed.get("unique_branches", 0),
            "records_found": parsed["total_rows"],
            "mapped_columns": list(sample_rows[0].keys()) if sample_rows else [],
            "preview_data": sample_rows,
            "month": parsed.get("month", ""),
            "year": parsed.get("year", 0),
        }

    except HTTPException:
        raise
    except Exception as e:
        if os.path.exists(filepath):
            os.remove(filepath)
        raise HTTPException(400, f"เกิดข้อผิดพลาด: {str(e)}")


@router.post("/smart-import")
def smart_import(data: dict):
    """Import data from a smart-uploaded file."""
    session_id = data.get("session_id")
    if not session_id:
        raise HTTPException(400, "session_id required")

    with get_db() as conn:
        session = conn.execute(
            "SELECT * FROM upload_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not session:
            raise HTTPException(404, "Upload session not found")

        meta = json.loads(session["column_mapping"])
        saved_file = meta.get("saved_file")
        format_id = meta.get("format_id", "")
        store_chain = ""
        try:
            store_chain = session["store_chain"]
        except (KeyError, IndexError):
            pass

        if not saved_file:
            raise HTTPException(400, "Session file not found")

        filepath = os.path.join(UPLOAD_DIR, saved_file)
        if not os.path.exists(filepath):
            raise HTTPException(400, "Uploaded file no longer exists")

    # Re-parse the file
    if format_id in ("hp_sale_detail", "mh_sale_detail"):
        parsed = parse_hp_sale_detail(filepath, store_chain)
    elif format_id == "dh_sales" or (store_chain == "DH" and _is_dh_sales(filepath)):
        parsed = parse_dh_sales(filepath)
    elif format_id == "dh_stock" or (store_chain == "DH" and _is_dh_stock(filepath)):
        parsed = parse_dh_stock(filepath)
    else:
        if store_chain == "DH":
            try:
                parsed = parse_dh_sales(filepath)
                if parsed["total_rows"] == 0:
                    parsed = parse_dh_stock(filepath)
            except Exception:
                parsed = parse_dh_stock(filepath)
        else:
            parsed = parse_hp_sale_detail(filepath, store_chain)

    imported_products = 0
    imported_branches = 0
    imported_sales = 0
    imported_stock = 0
    updated = 0

    with get_db() as conn:
        for row in parsed["rows"]:
            sku = row.get("sku", "")
            if not sku:
                continue

            # Upsert product
            product = conn.execute("SELECT id FROM products WHERE sku = ?", (sku,)).fetchone()
            if product:
                product_id = product["id"]
                name = row.get("name", "")
                if name:
                    conn.execute(
                        "UPDATE products SET name = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND (name = '' OR name = ?)",
                        (name, product_id, sku)
                    )
                    updated += 1
            else:
                name = row.get("name", sku)
                cur = conn.execute(
                    """INSERT INTO products (sku, name, brand, category, unit, min_stock, factory_code, rp_type)
                       VALUES (?, ?, '', '', ?, ?, ?, '')""",
                    (sku, name, row.get("unit", ""), row.get("min_stock", 0), row.get("factory_code", "")),
                )
                product_id = cur.lastrowid
                imported_products += 1

            # Upsert branch
            branch_code = row.get("branch_code", "")
            if not branch_code:
                continue

            branch = conn.execute("SELECT id FROM branches WHERE code = ?", (branch_code,)).fetchone()
            if branch:
                branch_id = branch["id"]
                conn.execute(
                    "UPDATE branches SET store_chain = ? WHERE id = ? AND (store_chain = '' OR store_chain IS NULL)",
                    (row.get("store_chain", store_chain), branch_id)
                )
            else:
                cur = conn.execute(
                    "INSERT INTO branches (code, name, zone, channel, store_chain) VALUES (?, ?, ?, ?, ?)",
                    (branch_code, row.get("branch_name", branch_code),
                     row.get("zone", ""), row.get("channel", ""),
                     row.get("store_chain", store_chain)),
                )
                branch_id = cur.lastrowid
                imported_branches += 1

            today = datetime.now().strftime("%Y-%m-%d")

            # Insert stock
            if "stock_qty" in row and row["stock_qty"] != 0:
                conn.execute(
                    """INSERT INTO stock_records
                       (product_id, branch_id, stock_qty, record_date, source, item_status, is_dc, store_chain, upload_session_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (product_id, branch_id, row["stock_qty"], today,
                     f"smart_upload_{store_chain}",
                     row.get("item_status", ""),
                     row.get("is_dc", 0),
                     row.get("store_chain", store_chain),
                     session_id),
                )
                imported_stock += 1

            # Insert sales
            sale_qty = row.get("sale_qty", 0)
            sale_amount = row.get("sale_amount", 0)
            if sale_qty != 0 or sale_amount != 0:
                conn.execute(
                    """INSERT INTO sales_records
                       (product_id, branch_id, sale_qty, sale_amount, month, year, source, store_chain, document_no, upload_session_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (product_id, branch_id, sale_qty, sale_amount,
                     row.get("month", ""), row.get("year", 0),
                     f"smart_upload_{store_chain}",
                     row.get("store_chain", store_chain),
                     row.get("document_no", ""),
                     session_id),
                )
                imported_sales += 1

            # HP latest_stock
            if row.get("latest_stock", 0) != 0 and "stock_qty" not in row:
                conn.execute(
                    """INSERT INTO stock_records
                       (product_id, branch_id, stock_qty, record_date, source, item_status, is_dc, store_chain, upload_session_id)
                       VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)""",
                    (product_id, branch_id, row["latest_stock"], today,
                     f"smart_upload_{store_chain}",
                     row.get("item_status", ""),
                     row.get("store_chain", store_chain),
                     session_id),
                )
                imported_stock += 1

        conn.execute(
            """UPDATE upload_sessions SET status = 'imported',
               matched_rows = ?, unmatched_rows = ? WHERE id = ?""",
            (updated, imported_products, session_id),
        )

    return {
        "session_id": session_id,
        "store_chain": store_chain,
        "imported_products": imported_products,
        "imported_branches": imported_branches,
        "imported_sales": imported_sales,
        "imported_stock": imported_stock,
        "updated": updated,
        "message": (
            f"นำเข้าสำเร็จ ({STORE_FORMATS.get(store_chain, {}).get('name', store_chain)}): "
            f"สินค้าใหม่ {imported_products}, สาขาใหม่ {imported_branches}, "
            f"ยอดขาย {imported_sales}, สต็อก {imported_stock}"
        ),
    }


def _is_dh_sales(filepath: str) -> bool:
    try:
        import pandas as pd
        for enc in ["utf-8-sig", "utf-8", "tis-620"]:
            try:
                df = pd.read_csv(filepath, nrows=2, encoding=enc)
                cols = " ".join(str(c) for c in df.columns)
                if "เลขที่เอกสาร" in cols or "Vendor Name" in cols or "มูลค่า" in cols:
                    return True
                return False
            except Exception:
                continue
    except Exception:
        pass
    return False


def _is_dh_stock(filepath: str) -> bool:
    try:
        import pandas as pd
        for enc in ["utf-8-sig", "utf-8", "tis-620"]:
            try:
                df = pd.read_csv(filepath, nrows=2, encoding=enc)
                cols = " ".join(str(c) for c in df.columns)
                if "สต็อกคงเหลือ" in cols or "ชื่อหน่วย" in cols:
                    return True
                return False
            except Exception:
                continue
    except Exception:
        pass
    return False


@router.post("/file")
async def upload_file(file: UploadFile = File(...)):
    """
    Step 1: Upload file → parse → auto-detect columns → return suggestions.
    """
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".csv", ".xlsx", ".xls"):
        raise HTTPException(400, "Only CSV and XLSX files are supported")

    # Save uploaded file
    unique_name = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(UPLOAD_DIR, unique_name)
    content = await file.read()
    with open(filepath, "wb") as f:
        f.write(content)

    # Parse file
    try:
        columns, rows, total_rows = parse_file(filepath)
    except ValueError as e:
        os.remove(filepath)
        raise HTTPException(400, str(e))

    # Get sample data for column matching
    sample_data = get_sample_data(rows, columns)

    # Get existing SKUs for value-based matching
    with get_db() as conn:
        sku_rows = conn.execute("SELECT sku FROM products").fetchall()
        existing_skus = {r["sku"] for r in sku_rows}

    # Auto-suggest column mappings
    suggestions = suggest_column_mappings(columns, sample_data, existing_skus)

    # Create upload session
    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO upload_sessions (filename, file_type, total_rows, status, column_mapping)
               VALUES (?, ?, ?, 'mapping', ?)""",
            (file.filename, ext, total_rows, json.dumps({
                "saved_file": unique_name,
                "suggestions": suggestions,
            })),
        )
        session_id = cur.lastrowid

    return {
        "session_id": session_id,
        "filename": file.filename,
        "total_rows": total_rows,
        "columns": columns,
        "suggestions": suggestions,
        "sample_rows": rows[:10],
        "target_fields": TARGET_FIELDS,
    }


@router.post("/confirm-mapping")
def confirm_mapping(data: dict):
    """
    Step 2: User confirms column mapping → compare with system data.
    data = { session_id, mappings: { source_col: target_field } }
    """
    session_id = data.get("session_id")
    mappings = data.get("mappings", {})

    if not session_id or not mappings:
        raise HTTPException(400, "session_id and mappings required")

    # Verify SKU column is mapped
    sku_source = None
    for src, tgt in mappings.items():
        if tgt == "sku":
            sku_source = src
            break

    if not sku_source:
        raise HTTPException(400, "ต้องเลือก column ที่เป็นรหัสสินค้า (SKU) อย่างน้อย 1 column")

    # Load session
    with get_db() as conn:
        session = conn.execute(
            "SELECT * FROM upload_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not session:
            raise HTTPException(404, "Upload session not found")

        meta = json.loads(session["column_mapping"])
        saved_file = meta.get("saved_file")
        if not saved_file:
            raise HTTPException(400, "Session file not found")

        filepath = os.path.join(UPLOAD_DIR, saved_file)
        if not os.path.exists(filepath):
            raise HTTPException(400, "Uploaded file no longer exists")

    # Re-parse file
    columns, rows, total_rows = parse_file(filepath)

    # Load existing products
    with get_db() as conn:
        product_rows = conn.execute("SELECT * FROM products").fetchall()
        existing_products = {r["sku"]: dict(r) for r in product_rows}

    # Compare each row
    comparison_rows = []
    matched = 0
    unmatched = 0

    for row in rows:
        file_sku = str(row.get(sku_source, "")).strip()
        if not file_sku:
            continue

        # Build file_data from mapped columns
        file_data = {}
        for src, tgt in mappings.items():
            if tgt and src in row:
                file_data[tgt] = row[src]

        # Try to find matching product
        system_data = existing_products.get(file_sku)
        differences = []

        if system_data:
            matched += 1
            # Compare mapped fields
            for tgt_field, file_val in file_data.items():
                if tgt_field == "sku":
                    continue
                sys_val = str(system_data.get(tgt_field, ""))
                file_val_str = str(file_val).strip()
                if file_val_str and sys_val and file_val_str != sys_val:
                    differences.append(tgt_field)
        else:
            unmatched += 1

        comparison_rows.append({
            "file_sku": file_sku,
            "file_data": file_data,
            "file_raw": row,
            "system_data": dict(system_data) if system_data else None,
            "matched": system_data is not None,
            "differences": differences,
        })

    # Update session
    with get_db() as conn:
        meta["mappings"] = mappings
        conn.execute(
            """UPDATE upload_sessions
               SET matched_rows = ?, unmatched_rows = ?, status = 'compared',
                   column_mapping = ?
               WHERE id = ?""",
            (matched, unmatched, json.dumps(meta), session_id),
        )

    return {
        "session_id": session_id,
        "total_rows": len(comparison_rows),
        "matched_count": matched,
        "unmatched_count": unmatched,
        "rows": comparison_rows[:500],  # Limit for UI performance
    }


@router.post("/import")
def import_data(data: dict):
    """
    Step 3: Import data from file into the system.
    data = { session_id, import_mode: "update"|"insert_new"|"all", rows_to_import: [indices] }
    """
    session_id = data.get("session_id")
    import_mode = data.get("import_mode", "all")  # "update", "insert_new", "all"
    selected_rows = data.get("rows_to_import")  # None = all

    if not session_id:
        raise HTTPException(400, "session_id required")

    with get_db() as conn:
        session = conn.execute(
            "SELECT * FROM upload_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not session:
            raise HTTPException(404, "Upload session not found")

        meta = json.loads(session["column_mapping"])
        saved_file = meta.get("saved_file")
        mappings = meta.get("mappings", {})

        if not saved_file or not mappings:
            raise HTTPException(400, "No mapping found. Please confirm mapping first.")

    filepath = os.path.join(UPLOAD_DIR, saved_file)
    columns, rows, _ = parse_file(filepath)

    # Find SKU source column
    sku_source = None
    for src, tgt in mappings.items():
        if tgt == "sku":
            sku_source = src
            break

    if not sku_source:
        raise HTTPException(400, "SKU mapping not found")

    imported = 0
    updated = 0
    skipped = 0

    with get_db() as conn:
        for i, row in enumerate(rows):
            if selected_rows is not None and i not in selected_rows:
                continue

            file_sku = str(row.get(sku_source, "")).strip()
            if not file_sku:
                skipped += 1
                continue

            # Build product data from mappings
            product_data = {"sku": file_sku}
            for src, tgt in mappings.items():
                if tgt and tgt != "sku" and src in row:
                    val = row[src]
                    if tgt in ("min_stock", "max_stock", "price", "stock_qty", "sale_qty", "sale_amount"):
                        try:
                            val = float(str(val).replace(",", "").strip() or "0")
                        except ValueError:
                            val = 0
                    product_data[tgt] = val

            # Check if product exists
            existing = conn.execute(
                "SELECT * FROM products WHERE sku = ?", (file_sku,)
            ).fetchone()

            product_fields = {"name", "brand", "category", "unit", "min_stock", "max_stock", "price", "factory_code", "rp_type"}

            if existing:
                if import_mode == "insert_new":
                    skipped += 1
                    continue
                # Update existing product
                update_fields = {k: v for k, v in product_data.items() if k in product_fields and v}
                if update_fields:
                    set_clause = ", ".join(f"{k} = ?" for k in update_fields)
                    conn.execute(
                        f"UPDATE products SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE sku = ?",
                        list(update_fields.values()) + [file_sku],
                    )
                    updated += 1
                else:
                    skipped += 1

                # Also insert stock/sales records if mapped
                product_id = existing["id"]
                _insert_stock_sales(conn, product_data, product_id, session_id)
            else:
                if import_mode == "update":
                    skipped += 1
                    continue
                # Insert new product
                name = product_data.get("name", file_sku)
                cur = conn.execute(
                    """INSERT INTO products (sku, name, brand, category, unit, min_stock, max_stock, price, factory_code, rp_type)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        file_sku,
                        name,
                        product_data.get("brand", ""),
                        product_data.get("category", ""),
                        product_data.get("unit", "ชิ้น"),
                        product_data.get("min_stock", 0),
                        product_data.get("max_stock", 0),
                        product_data.get("price", 0),
                        product_data.get("factory_code", ""),
                        product_data.get("rp_type", ""),
                    ),
                )
                imported += 1
                _insert_stock_sales(conn, product_data, cur.lastrowid, session_id)

        # Update session status
        conn.execute(
            "UPDATE upload_sessions SET status = 'imported' WHERE id = ?",
            (session_id,),
        )

    return {
        "session_id": session_id,
        "imported": imported,
        "updated": updated,
        "skipped": skipped,
        "message": f"นำเข้าสำเร็จ: เพิ่มใหม่ {imported}, อัพเดท {updated}, ข้าม {skipped}",
    }


def _insert_stock_sales(conn, data: dict, product_id: int, session_id: int):
    """Helper to insert stock or sales records if those fields are mapped."""
    branch_code = data.get("branch_code", "")
    if not branch_code:
        return

    # Get or create branch
    branch = conn.execute("SELECT id FROM branches WHERE code = ?", (branch_code,)).fetchone()
    if not branch:
        branch_name = data.get("branch_name", branch_code)
        cur = conn.execute(
            "INSERT INTO branches (code, name, zone, channel) VALUES (?, ?, ?, ?)",
            (branch_code, branch_name, data.get("zone", ""), data.get("channel", "")),
        )
        branch_id = cur.lastrowid
    else:
        branch_id = branch["id"]

    today = datetime.now().strftime("%Y-%m-%d")

    # Stock record
    if "stock_qty" in data:
        conn.execute(
            """INSERT INTO stock_records (product_id, branch_id, stock_qty, record_date, source, item_status, is_dc, upload_session_id)
               VALUES (?, ?, ?, ?, 'file_upload', ?, ?, ?)""",
            (product_id, branch_id, data["stock_qty"], today,
             data.get("item_status", ""),
             1 if data.get("is_dc", False) else 0,
             session_id),
        )

    # Sales record
    if "sale_qty" in data or "sale_amount" in data:
        conn.execute(
            """INSERT INTO sales_records (product_id, branch_id, sale_qty, sale_amount, sale_sqm, month, year, source, upload_session_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'file_upload', ?)""",
            (
                product_id, branch_id,
                data.get("sale_qty", 0), data.get("sale_amount", 0), data.get("sale_sqm", 0),
                data.get("month", ""), data.get("year", 0),
                session_id,
            ),
        )


@router.get("/sessions")
def list_sessions():
    """List all upload sessions."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM upload_sessions ORDER BY created_at DESC LIMIT 50"
        ).fetchall()
        return {"items": [dict(r) for r in rows]}
