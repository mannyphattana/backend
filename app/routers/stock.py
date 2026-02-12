from fastapi import APIRouter, Query
from app.database import get_db

router = APIRouter(prefix="/api/stock", tags=["stock"])


@router.get("/overview")
def stock_overview(
    search: str = "",
    branch_code: str = "",
    zone: str = "",
    factory_code: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    group_by: str = Query("", enum=["", "item", "branch", "zone"]),
):
    """Stock overview — latest stock per product per branch, with grouping."""
    with get_db() as conn:
        conditions = []
        params: list = []

        if search:
            conditions.append("(p.sku LIKE ? OR p.name LIKE ?)")
            params.extend([f"%{search}%", f"%{search}%"])
        if branch_code:
            conditions.append("b.code = ?")
            params.append(branch_code)
        if zone:
            conditions.append("b.zone = ?")
            params.append(zone)
        if factory_code:
            conditions.append("p.factory_code = ?")
            params.append(factory_code)

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        offset = (page - 1) * page_size

        if group_by == "zone":
            rows = conn.execute(f"""
                SELECT b.zone,
                       COUNT(DISTINCT p.id) as product_count,
                       COUNT(DISTINCT b.id) as store_count,
                       SUM(sr.stock_qty) as total_stock
                FROM stock_records sr
                JOIN products p ON sr.product_id = p.id
                JOIN branches b ON sr.branch_id = b.id
                {where}
                GROUP BY b.zone
                ORDER BY total_stock DESC
            """, params).fetchall()
            return {"items": [dict(r) for r in rows], "group_by": "zone"}

        elif group_by == "item":
            rows = conn.execute(f"""
                SELECT p.sku, p.name, p.brand, p.factory_code, p.min_stock, p.max_stock,
                       SUM(sr.stock_qty) as total_stock,
                       COUNT(DISTINCT sr.branch_id) as store_count
                FROM stock_records sr
                JOIN products p ON sr.product_id = p.id
                JOIN branches b ON sr.branch_id = b.id
                {where}
                GROUP BY p.id
                ORDER BY p.sku
                LIMIT ? OFFSET ?
            """, params + [page_size, offset]).fetchall()
            total = conn.execute(f"""
                SELECT COUNT(DISTINCT p.id) FROM stock_records sr
                JOIN products p ON sr.product_id = p.id
                JOIN branches b ON sr.branch_id = b.id
                {where}
            """, params).fetchone()[0]
            return {"items": [dict(r) for r in rows], "total": total, "group_by": "item"}

        elif group_by == "branch":
            rows = conn.execute(f"""
                SELECT b.code as branch_code, b.name as branch_name, b.zone, b.channel,
                       COUNT(DISTINCT p.id) as product_count,
                       SUM(sr.stock_qty) as total_stock
                FROM stock_records sr
                JOIN products p ON sr.product_id = p.id
                JOIN branches b ON sr.branch_id = b.id
                {where}
                GROUP BY b.id
                ORDER BY b.code
            """, params).fetchall()
            return {"items": [dict(r) for r in rows], "group_by": "branch"}

        # Default: detailed view
        rows = conn.execute(f"""
            SELECT sr.id, p.sku, p.name, p.brand, p.factory_code,
                   p.min_stock, p.max_stock, p.price,
                   b.code as branch_code, b.name as branch_name, b.zone,
                   sr.stock_qty, sr.record_date, sr.source, sr.item_status, sr.is_dc
            FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            {where}
            ORDER BY p.sku, b.code
            LIMIT ? OFFSET ?
        """, params + [page_size, offset]).fetchall()

        total = conn.execute(f"""
            SELECT COUNT(*) FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            {where}
        """, params).fetchone()[0]

        return {
            "items": [dict(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


@router.get("/alerts")
def stock_alerts():
    """
    Generate stock alerts:
    1. Below min_stock
    2. No movement (stock > 0 but no sales)
    3. No display item
    4. Price mismatch (display price ≠ product price)
    """
    alerts = []
    with get_db() as conn:
        # 1. Below min_stock
        rows = conn.execute("""
            SELECT p.id as product_id, p.sku, p.name, p.min_stock, p.max_stock,
                   b.code as branch_code, b.name as branch_name,
                   sr.stock_qty
            FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            WHERE p.min_stock > 0 AND sr.stock_qty < p.min_stock
            ORDER BY sr.stock_qty ASC
            LIMIT 100
        """).fetchall()

        for r in rows:
            alerts.append({
                "product_id": r["product_id"],
                "product_sku": r["sku"],
                "product_name": r["name"],
                "branch_code": r["branch_code"],
                "branch_name": r["branch_name"],
                "current_stock": r["stock_qty"],
                "min_stock": r["min_stock"],
                "max_stock": r["max_stock"],
                "alert_type": "below_min",
                "message": f"สต็อกต่ำกว่า Min ({r['stock_qty']:.0f} < {r['min_stock']:.0f})",
            })

        # 2. No movement (products with stock but zero sales across all branches)
        rows = conn.execute("""
            SELECT p.id as product_id, p.sku, p.name, p.min_stock, p.max_stock,
                   b.code as branch_code, b.name as branch_name,
                   sr.stock_qty
            FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            WHERE sr.stock_qty > 0
            AND NOT EXISTS (
                SELECT 1 FROM sales_records sal
                WHERE sal.product_id = p.id AND sal.branch_id = b.id AND sal.sale_qty > 0
            )
            ORDER BY sr.stock_qty DESC
            LIMIT 100
        """).fetchall()

        for r in rows:
            alerts.append({
                "product_id": r["product_id"],
                "product_sku": r["sku"],
                "product_name": r["name"],
                "branch_code": r["branch_code"],
                "branch_name": r["branch_name"],
                "current_stock": r["stock_qty"],
                "min_stock": r["min_stock"],
                "max_stock": r["max_stock"],
                "alert_type": "no_movement",
                "message": f"สินค้าไม่เคลื่อนไหว (มีสต็อก {r['stock_qty']:.0f} แต่ไม่มียอดขาย)",
            })

        # 3. Price mismatch in display items
        rows = conn.execute("""
            SELECT p.id as product_id, p.sku, p.name, p.price, p.min_stock, p.max_stock,
                   b.code as branch_code, b.name as branch_name,
                   d.real_price, d.store_price, d.has_display
            FROM display_items d
            JOIN products p ON d.product_id = p.id
            JOIN branches b ON d.branch_id = b.id
            WHERE d.real_price > 0 AND d.store_price > 0 AND d.real_price != d.store_price
            ORDER BY ABS(d.real_price - d.store_price) DESC
            LIMIT 100
        """).fetchall()

        for r in rows:
            alerts.append({
                "product_id": r["product_id"],
                "product_sku": r["sku"],
                "product_name": r["name"],
                "branch_code": r["branch_code"],
                "branch_name": r["branch_name"],
                "current_stock": 0,
                "min_stock": r["min_stock"],
                "max_stock": r["max_stock"],
                "alert_type": "price_mismatch",
                "message": f"ราคาไม่ตรง: ราคาจริง {r['real_price']:.2f} ≠ ราคาหน้างาน {r['store_price']:.2f}",
            })

    return {"alerts": alerts, "total": len(alerts)}


# ─── MOS (Months of Stock) ───
@router.get("/mos")
def months_of_stock(
    search: str = "",
    factory_code: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    """MOS = Stock On Hand / AVG Monthly Sales"""
    with get_db() as conn:
        conditions = ["sr.stock_qty > 0"]
        params: list = []
        if search:
            conditions.append("(p.sku LIKE ? OR p.name LIKE ?)")
            params.extend([f"%{search}%", f"%{search}%"])
        if factory_code:
            conditions.append("p.factory_code = ?")
            params.append(factory_code)

        where = " AND ".join(conditions)
        offset = (page - 1) * page_size

        rows = conn.execute(f"""
            SELECT p.sku, p.name, p.brand, p.factory_code,
                   b.code as branch_code, b.name as branch_name, b.zone,
                   sr.stock_qty,
                   COALESCE(sales.avg_monthly_qty, 0) as avg_monthly_qty,
                   CASE
                       WHEN COALESCE(sales.avg_monthly_qty, 0) > 0
                       THEN ROUND(sr.stock_qty / sales.avg_monthly_qty, 1)
                       ELSE -1
                   END as mos
            FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            LEFT JOIN (
                SELECT product_id, branch_id,
                       CASE WHEN COUNT(DISTINCT month || '-' || year) > 0
                            THEN SUM(sale_qty) * 1.0 / COUNT(DISTINCT month || '-' || year)
                            ELSE 0 END as avg_monthly_qty
                FROM sales_records
                GROUP BY product_id, branch_id
            ) sales ON sales.product_id = sr.product_id AND sales.branch_id = sr.branch_id
            WHERE {where}
            ORDER BY mos ASC
            LIMIT ? OFFSET ?
        """, params + [page_size, offset]).fetchall()

        total = conn.execute(f"""
            SELECT COUNT(*) FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            WHERE {where}
        """, params).fetchone()[0]

        return {
            "items": [dict(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


# ─── Item Status (C, D, O, V, SC) ───
@router.get("/status-summary")
def status_summary(zone: str = ""):
    """แสดง STATUS (HP&MH) แบ่งเป็น C, D, O, V, SC"""
    with get_db() as conn:
        conditions = ["sr.item_status != ''"]
        params: list = []
        if zone:
            conditions.append("b.zone = ?")
            params.append(zone)

        where = " AND ".join(conditions)

        # Summary by status
        summary = conn.execute(f"""
            SELECT sr.item_status,
                   COUNT(*) as count,
                   SUM(sr.stock_qty) as total_stock,
                   COUNT(DISTINCT p.id) as product_count,
                   COUNT(DISTINCT b.id) as store_count
            FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            WHERE {where}
            GROUP BY sr.item_status
            ORDER BY count DESC
        """, params).fetchall()

        # Detail
        detail = conn.execute(f"""
            SELECT p.sku, p.name, p.brand,
                   b.code as branch_code, b.name as branch_name,
                   sr.stock_qty, sr.item_status
            FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            WHERE {where}
            ORDER BY sr.item_status, p.sku
            LIMIT 500
        """, params).fetchall()

        return {
            "summary": [dict(r) for r in summary],
            "detail": [dict(r) for r in detail],
        }


# ─── Stock Replenishment Calculation ───
@router.get("/replenishment")
def stock_replenishment(
    factory_code: str = "",
    search: str = "",
):
    """คำนวณจำนวนขอเติม Stock = max_stock - current_stock (considering AVG sales & PO pending)"""
    with get_db() as conn:
        conditions = ["p.max_stock > 0"]
        params: list = []
        if factory_code:
            conditions.append("p.factory_code = ?")
            params.append(factory_code)
        if search:
            conditions.append("(p.sku LIKE ? OR p.name LIKE ?)")
            params.extend([f"%{search}%", f"%{search}%"])

        where = " AND ".join(conditions)

        rows = conn.execute(f"""
            SELECT p.sku, p.name, p.brand, p.factory_code, p.min_stock, p.max_stock,
                   b.code as branch_code, b.name as branch_name, b.zone,
                   sr.stock_qty as current_stock,
                   COALESCE(sales.avg_monthly_qty, 0) as avg_monthly_sales,
                   COALESCE(po.pending_qty, 0) as po_pending,
                   -- Replenishment = max_stock - current_stock - po_pending
                   CASE
                       WHEN (p.max_stock - sr.stock_qty - COALESCE(po.pending_qty, 0)) > 0
                       THEN ROUND(p.max_stock - sr.stock_qty - COALESCE(po.pending_qty, 0), 0)
                       ELSE 0
                   END as replenish_qty,
                   -- DC stock
                   COALESCE(dc.dc_stock, 0) as dc_stock,
                   CASE
                       WHEN sr.stock_qty < p.min_stock AND COALESCE(dc.dc_stock, 0) > 0 THEN 'pull_from_dc'
                       WHEN sr.stock_qty < p.min_stock AND COALESCE(dc.dc_stock, 0) = 0 THEN 'order_factory'
                       WHEN sr.stock_qty < p.max_stock THEN 'can_replenish'
                       ELSE 'ok'
                   END as action
            FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            LEFT JOIN (
                SELECT product_id, branch_id,
                       CASE WHEN COUNT(DISTINCT month || '-' || year) > 0
                            THEN SUM(sale_qty) * 1.0 / COUNT(DISTINCT month || '-' || year)
                            ELSE 0 END as avg_monthly_qty
                FROM sales_records
                GROUP BY product_id, branch_id
            ) sales ON sales.product_id = sr.product_id AND sales.branch_id = sr.branch_id
            LEFT JOIN (
                SELECT product_id, branch_id, SUM(pending_qty) as pending_qty
                FROM purchase_orders WHERE status IN ('pending', 'partial')
                GROUP BY product_id, branch_id
            ) po ON po.product_id = sr.product_id AND po.branch_id = sr.branch_id
            LEFT JOIN (
                SELECT sr2.product_id, SUM(sr2.stock_qty) as dc_stock
                FROM stock_records sr2
                WHERE sr2.is_dc = 1
                GROUP BY sr2.product_id
            ) dc ON dc.product_id = sr.product_id
            WHERE {where} AND sr.is_dc = 0
            ORDER BY replenish_qty DESC
            LIMIT 500
        """, params).fetchall()

        return {"items": [dict(r) for r in rows]}


# ─── DC Stock Alerts ───
@router.get("/dc-alerts")
def dc_alerts():
    """
    Stock น้อย ดู DC มีของหรือไม่:
    1.1 ถ้ามีของ DC → แจ้งเตือนดึงของจาก DC
    1.2 ถ้าไม่มีของ → แจ้งเตือนเติมจากโรงงาน
    """
    alerts = []
    with get_db() as conn:
        rows = conn.execute("""
            SELECT p.id as product_id, p.sku, p.name, p.factory_code,
                   p.min_stock, p.max_stock,
                   b.code as branch_code, b.name as branch_name, b.zone,
                   sr.stock_qty as current_stock,
                   COALESCE(dc.dc_stock, 0) as dc_stock,
                   COALESCE(dc.dc_branch, '') as dc_branch
            FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            LEFT JOIN (
                SELECT sr2.product_id,
                       SUM(sr2.stock_qty) as dc_stock,
                       GROUP_CONCAT(DISTINCT b2.name) as dc_branch
                FROM stock_records sr2
                JOIN branches b2 ON sr2.branch_id = b2.id
                WHERE sr2.is_dc = 1 AND sr2.stock_qty > 0
                GROUP BY sr2.product_id
            ) dc ON dc.product_id = sr.product_id
            WHERE sr.is_dc = 0 AND p.min_stock > 0 AND sr.stock_qty < p.min_stock
            ORDER BY sr.stock_qty ASC
            LIMIT 200
        """).fetchall()

        for r in rows:
            row = dict(r)
            if r["dc_stock"] > 0:
                row["alert_type"] = "pull_from_dc"
                row["message"] = (
                    f"สต็อกต่ำ ({r['current_stock']:.0f} < Min {r['min_stock']:.0f}) "
                    f"— DC มีของ {r['dc_stock']:.0f} ชิ้น ({r['dc_branch']}) → ดึงของจาก DC"
                )
                row["action"] = "ดึงของจาก DC"
            else:
                row["alert_type"] = "order_factory"
                row["message"] = (
                    f"สต็อกต่ำ ({r['current_stock']:.0f} < Min {r['min_stock']:.0f}) "
                    f"— DC ไม่มีของ → สั่งเติมจากโรงงาน ({r['factory_code']})"
                )
                row["action"] = f"สั่งเติมจากโรงงาน {r['factory_code']}"
            alerts.append(row)

    return {
        "alerts": alerts,
        "total": len(alerts),
        "pull_from_dc": sum(1 for a in alerts if a["alert_type"] == "pull_from_dc"),
        "order_factory": sum(1 for a in alerts if a["alert_type"] == "order_factory"),
    }


@router.get("/sales-summary")
def sales_summary(
    group_by: str = Query("product", enum=["product", "branch", "zone"]),
    year: int = 0,
):
    """Sales summary grouped by product/branch/zone."""
    with get_db() as conn:
        year_filter = "AND sal.year = ?" if year else ""
        params = [year] if year else []

        if group_by == "product":
            rows = conn.execute(f"""
                SELECT p.sku, p.name, p.brand,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT sal.branch_id) as store_count
                FROM sales_records sal
                JOIN products p ON sal.product_id = p.id
                WHERE 1=1 {year_filter}
                GROUP BY p.id
                ORDER BY total_amount DESC
                LIMIT 200
            """, params).fetchall()
        elif group_by == "branch":
            rows = conn.execute(f"""
                SELECT b.code as branch_code, b.name as branch_name, b.zone,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT sal.product_id) as product_count
                FROM sales_records sal
                JOIN branches b ON sal.branch_id = b.id
                WHERE 1=1 {year_filter}
                GROUP BY b.id
                ORDER BY total_amount DESC
            """, params).fetchall()
        else:  # zone
            rows = conn.execute(f"""
                SELECT b.zone,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT b.id) as store_count,
                       COUNT(DISTINCT sal.product_id) as product_count
                FROM sales_records sal
                JOIN branches b ON sal.branch_id = b.id
                WHERE 1=1 {year_filter}
                GROUP BY b.zone
                ORDER BY total_amount DESC
            """, params).fetchall()

        return {"items": [dict(r) for r in rows], "group_by": group_by}


@router.get("/display-checklist")
def display_checklist(
    branch_code: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    """Display item checklist — show/price verification."""
    with get_db() as conn:
        conditions = []
        params: list = []
        if branch_code:
            conditions.append("b.code = ?")
            params.append(branch_code)

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        offset = (page - 1) * page_size

        rows = conn.execute(f"""
            SELECT d.id, p.sku, p.name, p.price as system_price,
                   b.code as branch_code, b.name as branch_name,
                   d.has_display, d.real_price, d.store_price,
                   d.status, d.note, d.checked_at,
                   CASE WHEN d.real_price > 0 AND d.store_price > 0 AND d.real_price != d.store_price
                        THEN 1 ELSE 0 END as price_mismatch,
                   CASE WHEN d.has_display = 0 THEN 1 ELSE 0 END as no_display
            FROM display_items d
            JOIN products p ON d.product_id = p.id
            JOIN branches b ON d.branch_id = b.id
            {where}
            ORDER BY price_mismatch DESC, no_display DESC, p.sku
            LIMIT ? OFFSET ?
        """, params + [page_size, offset]).fetchall()

        total = conn.execute(f"""
            SELECT COUNT(*) FROM display_items d
            JOIN products p ON d.product_id = p.id
            JOIN branches b ON d.branch_id = b.id
            {where}
        """, params).fetchone()[0]

        return {
            "items": [dict(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


@router.post("/display-checklist")
def create_display_item(data: dict):
    """Create or update a display checklist item."""
    with get_db() as conn:
        product_id = data.get("product_id")
        branch_id = data.get("branch_id")

        if not product_id or not branch_id:
            return {"error": "product_id and branch_id required"}

        existing = conn.execute(
            "SELECT id FROM display_items WHERE product_id = ? AND branch_id = ?",
            (product_id, branch_id),
        ).fetchone()

        if existing:
            conn.execute(
                """UPDATE display_items SET has_display = ?, real_price = ?, store_price = ?,
                   status = ?, note = ?, checked_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (
                    data.get("has_display", 0),
                    data.get("real_price", 0),
                    data.get("store_price", 0),
                    data.get("status", ""),
                    data.get("note", ""),
                    existing["id"],
                ),
            )
            return {"id": existing["id"], "message": "Updated"}
        else:
            cur = conn.execute(
                """INSERT INTO display_items (product_id, branch_id, has_display, real_price, store_price, status, note, checked_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                (
                    product_id, branch_id,
                    data.get("has_display", 0),
                    data.get("real_price", 0),
                    data.get("store_price", 0),
                    data.get("status", ""),
                    data.get("note", ""),
                ),
            )
            return {"id": cur.lastrowid, "message": "Created"}
