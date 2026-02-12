"""
Purchase Order Tracking Router
- CRUD for PO
- PO Summary (in-hand)
"""
from fastapi import APIRouter, Query, HTTPException
from app.database import get_db

router = APIRouter(prefix="/api/po", tags=["purchase-orders"])


@router.get("/")
def list_po(
    status: str = "",
    search: str = "",
    branch_code: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    """ตรวจสอบ PO ในมือปัจจุบัน"""
    conditions = []
    params: list = []

    if status:
        conditions.append("po.status = ?")
        params.append(status)
    if search:
        conditions.append("(po.po_number LIKE ? OR p.sku LIKE ? OR p.name LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])
    if branch_code:
        conditions.append("b.code = ?")
        params.append(branch_code)

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    offset = (page - 1) * page_size

    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT po.*,
                   p.sku as product_sku, p.name as product_name, p.factory_code,
                   b.code as branch_code, b.name as branch_name
            FROM purchase_orders po
            LEFT JOIN products p ON po.product_id = p.id
            LEFT JOIN branches b ON po.branch_id = b.id
            {where}
            ORDER BY po.created_at DESC
            LIMIT ? OFFSET ?
        """, params + [page_size, offset]).fetchall()

        total = conn.execute(f"""
            SELECT COUNT(*) FROM purchase_orders po
            LEFT JOIN products p ON po.product_id = p.id
            LEFT JOIN branches b ON po.branch_id = b.id
            {where}
        """, params).fetchone()[0]

        return {
            "items": [dict(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


@router.get("/summary")
def po_summary():
    """PO summary — overall statistics"""
    with get_db() as conn:
        stats = conn.execute("""
            SELECT
                COUNT(*) as total_po,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) as pending_count,
                SUM(CASE WHEN status = 'partial' THEN 1 ELSE 0 END) as partial_count,
                SUM(CASE WHEN status = 'received' THEN 1 ELSE 0 END) as received_count,
                SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) as cancelled_count,
                SUM(order_qty) as total_order_qty,
                SUM(received_qty) as total_received_qty,
                SUM(pending_qty) as total_pending_qty
            FROM purchase_orders
        """).fetchone()

        # PO by factory
        by_factory = conn.execute("""
            SELECT p.factory_code,
                   COUNT(*) as po_count,
                   SUM(po.order_qty) as total_order_qty,
                   SUM(po.pending_qty) as total_pending_qty
            FROM purchase_orders po
            JOIN products p ON po.product_id = p.id
            WHERE po.status IN ('pending', 'partial')
            GROUP BY p.factory_code
            ORDER BY total_pending_qty DESC
        """).fetchall()

        return {
            "stats": dict(stats) if stats else {},
            "by_factory": [dict(r) for r in by_factory],
        }


@router.post("/")
def create_po(data: dict):
    """Create a new PO"""
    po_number = data.get("po_number", "")
    if not po_number:
        raise HTTPException(400, "po_number is required")

    order_qty = data.get("order_qty", 0)
    received_qty = data.get("received_qty", 0)
    pending_qty = data.get("pending_qty", order_qty - received_qty)

    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO purchase_orders
               (po_number, branch_id, product_id, order_qty, received_qty, pending_qty,
                status, order_date, expected_date, note, source)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                po_number, data.get("branch_id"), data.get("product_id"),
                order_qty, received_qty, pending_qty,
                data.get("status", "pending"),
                data.get("order_date", ""), data.get("expected_date", ""),
                data.get("note", ""), data.get("source", ""),
            ),
        )
        return {"id": cur.lastrowid, "message": "Created"}


@router.put("/{po_id}")
def update_po(po_id: int, data: dict):
    """Update PO (e.g., receive goods, update status)"""
    with get_db() as conn:
        existing = conn.execute(
            "SELECT * FROM purchase_orders WHERE id = ?", (po_id,)
        ).fetchone()
        if not existing:
            raise HTTPException(404, "PO not found")

        received_qty = data.get("received_qty", existing["received_qty"])
        order_qty = data.get("order_qty", existing["order_qty"])
        pending_qty = order_qty - received_qty

        # Auto-set status
        status = data.get("status", existing["status"])
        if received_qty >= order_qty:
            status = "received"
        elif received_qty > 0:
            status = "partial"

        conn.execute(
            """UPDATE purchase_orders SET
               order_qty = ?, received_qty = ?, pending_qty = ?,
               status = ?, expected_date = ?, note = ?
               WHERE id = ?""",
            (order_qty, received_qty, pending_qty,
             status, data.get("expected_date", existing["expected_date"]),
             data.get("note", existing["note"]), po_id),
        )
        return {"id": po_id, "status": status, "pending_qty": pending_qty, "message": "Updated"}


@router.delete("/{po_id}")
def delete_po(po_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM purchase_orders WHERE id = ?", (po_id,))
        return {"message": "Deleted"}
