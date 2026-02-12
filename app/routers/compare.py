"""
Sales Comparison Router — Cross-store analytics for DH, HP, MH.

Features:
1. Cross-store comparison (same product across DH vs HP vs MH)
2. Branch-level comparison
3. Year-over-Year (YoY) comparison
4. Stock vs Sales analysis
5. Dashboard summary across all channels
"""
from fastapi import APIRouter, Query
from app.database import get_db

router = APIRouter(prefix="/api/compare", tags=["compare"])


# ─── 1. Dashboard Summary — total sales across all stores ───
@router.get("/dashboard")
def dashboard_summary():
    """Overall summary: total sales by store chain, top products, top branches."""
    with get_db() as conn:
        # Sales by store chain
        by_chain = conn.execute("""
            SELECT sal.store_chain,
                   COUNT(DISTINCT sal.product_id) as product_count,
                   COUNT(DISTINCT sal.branch_id) as branch_count,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount,
                   COUNT(DISTINCT sal.year) as year_count,
                   COUNT(DISTINCT sal.month || '-' || sal.year) as month_count
            FROM sales_records sal
            WHERE sal.store_chain != ''
            GROUP BY sal.store_chain
            ORDER BY total_amount DESC
        """).fetchall()

        # Stock by store chain
        stock_by_chain = conn.execute("""
            SELECT sr.store_chain,
                   COUNT(DISTINCT sr.product_id) as product_count,
                   COUNT(DISTINCT sr.branch_id) as branch_count,
                   SUM(sr.stock_qty) as total_stock
            FROM stock_records sr
            WHERE sr.store_chain != ''
            GROUP BY sr.store_chain
        """).fetchall()

        # Top 10 products across all stores
        top_products = conn.execute("""
            SELECT p.sku, p.name,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount,
                   COUNT(DISTINCT sal.store_chain) as chain_count,
                   GROUP_CONCAT(DISTINCT sal.store_chain) as chains
            FROM sales_records sal
            JOIN products p ON sal.product_id = p.id
            GROUP BY p.id
            ORDER BY total_qty DESC LIMIT 10
        """).fetchall()

        # Top 10 branches
        top_branches = conn.execute("""
            SELECT b.code as branch_code, b.name as branch_name,
                   b.store_chain, b.zone,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount,
                   COUNT(DISTINCT sal.product_id) as product_count
            FROM sales_records sal
            JOIN branches b ON sal.branch_id = b.id
            GROUP BY b.id
            ORDER BY total_qty DESC LIMIT 10
        """).fetchall()

        # Monthly trend (all stores)
        monthly = conn.execute("""
            SELECT sal.year, sal.month, sal.store_chain,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount
            FROM sales_records sal
            WHERE sal.month != '' AND sal.year > 0
            GROUP BY sal.year, sal.month, sal.store_chain
            ORDER BY sal.year, sal.month
        """).fetchall()

        # Upload history
        uploads = conn.execute("""
            SELECT id, filename, source_system as store_chain, total_rows,
                   status, created_at, store_chain as chain
            FROM upload_sessions
            ORDER BY created_at DESC LIMIT 20
        """).fetchall()

        return {
            "sales_by_chain": [dict(r) for r in by_chain],
            "stock_by_chain": [dict(r) for r in stock_by_chain],
            "top_products": [dict(r) for r in top_products],
            "top_branches": [dict(r) for r in top_branches],
            "monthly_trend": [dict(r) for r in monthly],
            "recent_uploads": [dict(r) for r in uploads],
        }


# ─── 2. Cross-store comparison (same product across stores) ───
@router.get("/cross-store")
def cross_store_comparison(
    search: str = "",
    year: int = 0,
    limit: int = Query(100, ge=1, le=500),
):
    """Compare the same product's sales across DH, HP, MH."""
    with get_db() as conn:
        conditions = ["1=1"]
        params: list = []
        if search:
            conditions.append("(p.sku LIKE ? OR p.name LIKE ?)")
            params.extend([f"%{search}%", f"%{search}%"])
        if year:
            conditions.append("sal.year = ?")
            params.append(year)
        where = " AND ".join(conditions)

        rows = conn.execute(f"""
            SELECT p.sku, p.name, sal.store_chain,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount,
                   COUNT(DISTINCT sal.branch_id) as branch_count,
                   COUNT(DISTINCT sal.month || '-' || sal.year) as month_count,
                   CASE WHEN COUNT(DISTINCT sal.month || '-' || sal.year) > 0
                        THEN ROUND(SUM(sal.sale_qty) * 1.0 / COUNT(DISTINCT sal.month || '-' || sal.year), 1)
                        ELSE 0 END as avg_monthly_qty
            FROM sales_records sal
            JOIN products p ON sal.product_id = p.id
            WHERE {where}
            GROUP BY p.id, sal.store_chain
            ORDER BY p.sku, sal.store_chain
        """, params).fetchall()

        # Pivot: group by product, with columns per store
        product_map: dict = {}
        for r in rows:
            sku = r["sku"]
            if sku not in product_map:
                product_map[sku] = {
                    "sku": sku,
                    "name": r["name"],
                    "stores": {},
                    "total_qty": 0,
                    "total_amount": 0,
                }
            chain = r["store_chain"] or "Unknown"
            product_map[sku]["stores"][chain] = {
                "total_qty": r["total_qty"],
                "total_amount": r["total_amount"],
                "branch_count": r["branch_count"],
                "avg_monthly_qty": r["avg_monthly_qty"],
            }
            product_map[sku]["total_qty"] += r["total_qty"]
            product_map[sku]["total_amount"] += r["total_amount"]

        result = sorted(product_map.values(), key=lambda x: x["total_qty"], reverse=True)[:limit]

        return {"items": result, "total": len(result)}


# ─── 3. Branch comparison across stores ───
@router.get("/branch")
def branch_comparison(
    zone: str = "",
    store_chain: str = "",
    year: int = 0,
):
    """Compare branches, optionally filtered by zone or store."""
    with get_db() as conn:
        conditions = ["1=1"]
        params: list = []
        if zone:
            conditions.append("b.zone = ?")
            params.append(zone)
        if store_chain:
            conditions.append("sal.store_chain = ?")
            params.append(store_chain)
        if year:
            conditions.append("sal.year = ?")
            params.append(year)
        where = " AND ".join(conditions)

        rows = conn.execute(f"""
            SELECT b.code as branch_code, b.name as branch_name,
                   b.zone, b.store_chain as branch_chain,
                   sal.store_chain,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount,
                   COUNT(DISTINCT sal.product_id) as product_count,
                   COUNT(DISTINCT sal.month || '-' || sal.year) as month_count
            FROM sales_records sal
            JOIN branches b ON sal.branch_id = b.id
            WHERE {where}
            GROUP BY b.id, sal.store_chain
            ORDER BY total_qty DESC
        """, params).fetchall()

        return {"items": [dict(r) for r in rows]}


# ─── 4. Year-over-Year comparison ───
@router.get("/yoy")
def year_over_year(
    store_chain: str = "",
    search: str = "",
    group_by: str = Query("product", enum=["product", "branch", "zone", "month"]),
):
    """Compare sales between years (2024 vs 2025)."""
    with get_db() as conn:
        conditions = ["sal.year > 0"]
        params: list = []
        if store_chain:
            conditions.append("sal.store_chain = ?")
            params.append(store_chain)
        if search:
            conditions.append("(p.sku LIKE ? OR p.name LIKE ?)")
            params.extend([f"%{search}%", f"%{search}%"])
        where = " AND ".join(conditions)

        if group_by == "product":
            rows = conn.execute(f"""
                SELECT p.sku, p.name, sal.year,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT sal.branch_id) as branch_count
                FROM sales_records sal
                JOIN products p ON sal.product_id = p.id
                WHERE {where}
                GROUP BY p.id, sal.year
                ORDER BY p.sku, sal.year
            """, params).fetchall()
        elif group_by == "branch":
            rows = conn.execute(f"""
                SELECT b.code as branch_code, b.name as branch_name, b.zone,
                       sal.year, sal.store_chain,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount
                FROM sales_records sal
                JOIN branches b ON sal.branch_id = b.id
                JOIN products p ON sal.product_id = p.id
                WHERE {where}
                GROUP BY b.id, sal.year
                ORDER BY b.code, sal.year
            """, params).fetchall()
        elif group_by == "zone":
            rows = conn.execute(f"""
                SELECT b.zone, sal.year, sal.store_chain,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT b.id) as branch_count,
                       COUNT(DISTINCT p.id) as product_count
                FROM sales_records sal
                JOIN branches b ON sal.branch_id = b.id
                JOIN products p ON sal.product_id = p.id
                WHERE {where}
                GROUP BY b.zone, sal.year
                ORDER BY b.zone, sal.year
            """, params).fetchall()
        else:  # month
            rows = conn.execute(f"""
                SELECT sal.month, sal.year, sal.store_chain,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT p.id) as product_count
                FROM sales_records sal
                JOIN products p ON sal.product_id = p.id
                WHERE {where} AND sal.month != ''
                GROUP BY sal.month, sal.year, sal.store_chain
                ORDER BY sal.year, sal.month
            """, params).fetchall()

        # Pivot years
        items_raw = [dict(r) for r in rows]

        if group_by in ("product", "branch", "zone"):
            pivot: dict = {}
            for r in items_raw:
                if group_by == "product":
                    key = r["sku"]
                    label = f"{r['sku']} - {r['name']}"
                elif group_by == "branch":
                    key = r["branch_code"]
                    label = f"{r['branch_code']} - {r['branch_name']}"
                else:
                    key = r["zone"]
                    label = r["zone"] or "ไม่ระบุ"

                if key not in pivot:
                    pivot[key] = {"key": key, "label": label}

                yr = r["year"]
                pivot[key][f"qty_{yr}"] = r["total_qty"]
                pivot[key][f"amount_{yr}"] = r["total_amount"]

            # Calculate growth
            for v in pivot.values():
                q24 = v.get("qty_2024", 0) or 0
                q25 = v.get("qty_2025", 0) or 0
                v["qty_growth"] = round((q25 - q24) / q24 * 100, 1) if q24 > 0 else (100 if q25 > 0 else 0)
                a24 = v.get("amount_2024", 0) or 0
                a25 = v.get("amount_2025", 0) or 0
                v["amount_growth"] = round((a25 - a24) / a24 * 100, 1) if a24 > 0 else (100 if a25 > 0 else 0)

            return {"items": sorted(pivot.values(), key=lambda x: abs(x.get("qty_growth", 0)), reverse=True)}

        return {"items": items_raw}


# ─── 5. Stock vs Sales analysis ───
@router.get("/stock-vs-sales")
def stock_vs_sales(
    store_chain: str = "",
    search: str = "",
    limit: int = Query(200, ge=1, le=1000),
):
    """Compare current stock vs monthly sales to identify overstock/understock."""
    with get_db() as conn:
        conditions = ["1=1"]
        params: list = []
        if store_chain:
            conditions.append("sr.store_chain = ?")
            params.append(store_chain)
        if search:
            conditions.append("(p.sku LIKE ? OR p.name LIKE ?)")
            params.extend([f"%{search}%", f"%{search}%"])
        where = " AND ".join(conditions)

        rows = conn.execute(f"""
            SELECT p.sku, p.name, p.min_stock, p.max_stock,
                   b.code as branch_code, b.name as branch_name, b.zone,
                   sr.store_chain,
                   sr.stock_qty,
                   COALESCE(sales.total_qty, 0) as total_sale_qty,
                   COALESCE(sales.total_amount, 0) as total_sale_amount,
                   COALESCE(sales.avg_monthly_qty, 0) as avg_monthly_qty,
                   CASE WHEN COALESCE(sales.avg_monthly_qty, 0) > 0
                       THEN ROUND(sr.stock_qty / sales.avg_monthly_qty, 1) ELSE -1
                   END as mos,
                   CASE
                       WHEN sr.stock_qty > 0 AND COALESCE(sales.total_qty, 0) = 0 THEN 'dead_stock'
                       WHEN COALESCE(sales.avg_monthly_qty, 0) > 0 AND sr.stock_qty / sales.avg_monthly_qty > 6 THEN 'overstock'
                       WHEN COALESCE(sales.avg_monthly_qty, 0) > 0 AND sr.stock_qty / sales.avg_monthly_qty < 1 THEN 'understock'
                       WHEN sr.stock_qty = 0 AND COALESCE(sales.total_qty, 0) > 0 THEN 'out_of_stock'
                       ELSE 'normal'
                   END as status
            FROM stock_records sr
            JOIN products p ON sr.product_id = p.id
            JOIN branches b ON sr.branch_id = b.id
            LEFT JOIN (
                SELECT product_id, branch_id,
                       SUM(sale_qty) as total_qty,
                       SUM(sale_amount) as total_amount,
                       CASE WHEN COUNT(DISTINCT month || '-' || year) > 0
                            THEN SUM(sale_qty) * 1.0 / COUNT(DISTINCT month || '-' || year)
                            ELSE 0 END as avg_monthly_qty
                FROM sales_records
                GROUP BY product_id, branch_id
            ) sales ON sales.product_id = sr.product_id AND sales.branch_id = sr.branch_id
            WHERE {where}
            ORDER BY
                CASE
                    WHEN sr.stock_qty > 0 AND COALESCE(sales.total_qty, 0) = 0 THEN 1
                    WHEN COALESCE(sales.avg_monthly_qty, 0) > 0 AND sr.stock_qty / sales.avg_monthly_qty > 6 THEN 2
                    WHEN sr.stock_qty = 0 AND COALESCE(sales.total_qty, 0) > 0 THEN 3
                    WHEN COALESCE(sales.avg_monthly_qty, 0) > 0 AND sr.stock_qty / sales.avg_monthly_qty < 1 THEN 4
                    ELSE 5
                END, sr.stock_qty DESC
            LIMIT ?
        """, params + [limit]).fetchall()

        # Summary counts
        status_counts: dict = {}
        for r in rows:
            s = r["status"]
            status_counts[s] = status_counts.get(s, 0) + 1

        return {
            "items": [dict(r) for r in rows],
            "total": len(rows),
            "status_counts": status_counts,
        }


# ─── 6. Monthly trend by store ───
@router.get("/monthly-trend")
def monthly_trend(
    store_chain: str = "",
    year: int = 0,
    sku: str = "",
):
    """Get monthly sales trend data for charting."""
    with get_db() as conn:
        conditions = ["sal.month != '' AND sal.year > 0"]
        params: list = []
        if store_chain:
            conditions.append("sal.store_chain = ?")
            params.append(store_chain)
        if year:
            conditions.append("sal.year = ?")
            params.append(year)
        if sku:
            conditions.append("p.sku = ?")
            params.append(sku)
        where = " AND ".join(conditions)

        rows = conn.execute(f"""
            SELECT sal.year, sal.month, sal.store_chain,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount,
                   COUNT(DISTINCT sal.product_id) as product_count,
                   COUNT(DISTINCT sal.branch_id) as branch_count
            FROM sales_records sal
            JOIN products p ON sal.product_id = p.id
            WHERE {where}
            GROUP BY sal.year, sal.month, sal.store_chain
            ORDER BY sal.year, sal.month, sal.store_chain
        """, params).fetchall()

        return {"items": [dict(r) for r in rows]}
