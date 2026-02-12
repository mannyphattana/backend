"""
Sales Analytics Router
- AVG yearly sales by product type
- Best sellers / Slow movers with date range
- Group by factory code
- Sales vs Target / YTD
- PC Commission calculation
"""
from fastapi import APIRouter, Query
from app.database import get_db

router = APIRouter(prefix="/api/sales", tags=["sales"])


# ─── 1. AVG Yearly Sales by Product Type ───
@router.get("/avg-yearly")
def avg_yearly_sales(
    factory_code: str = "",
    category: str = "",
):
    """เทียบค่าเฉลี่ย ยอดขาย ชนิดต่างๆ ในแต่ละปี"""
    with get_db() as conn:
        conditions = ["sal.year > 0"]
        params: list = []

        if factory_code:
            conditions.append("p.factory_code = ?")
            params.append(factory_code)
        if category:
            conditions.append("p.category = ?")
            params.append(category)

        where = f"WHERE {' AND '.join(conditions)}"

        rows = conn.execute(f"""
            SELECT p.factory_code, p.category, sal.year,
                   COUNT(DISTINCT p.id) as product_count,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount,
                   AVG(sal.sale_qty) as avg_qty,
                   AVG(sal.sale_amount) as avg_amount,
                   COUNT(DISTINCT sal.branch_id) as store_count,
                   COUNT(sal.id) as record_count
            FROM sales_records sal
            JOIN products p ON sal.product_id = p.id
            {where}
            GROUP BY p.factory_code, p.category, sal.year
            ORDER BY sal.year DESC, total_amount DESC
        """, params).fetchall()

        # Also get overall AVG per year
        yearly = conn.execute(f"""
            SELECT sal.year,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount,
                   AVG(sal.sale_qty) as avg_qty,
                   AVG(sal.sale_amount) as avg_amount,
                   COUNT(DISTINCT p.id) as product_count
            FROM sales_records sal
            JOIN products p ON sal.product_id = p.id
            {where}
            GROUP BY sal.year
            ORDER BY sal.year DESC
        """, params).fetchall()

        return {
            "by_category": [dict(r) for r in rows],
            "by_year": [dict(r) for r in yearly],
        }


# ─── 2. Sales by Item / Store / Zone (enhanced with factory filter) ───
@router.get("/summary")
def sales_summary(
    group_by: str = Query("product", enum=["product", "branch", "zone", "factory"]),
    year: int = 0,
    month: str = "",
    factory_code: str = "",
    date_from: str = "",
    date_to: str = "",
):
    """ดูยอดขาย จำนวนชิ้น/บาท (By Item, By Store, By Zone, By Factory)"""
    with get_db() as conn:
        conditions = ["1=1"]
        params: list = []

        if year:
            conditions.append("sal.year = ?")
            params.append(year)
        if month:
            conditions.append("sal.month = ?")
            params.append(month)
        if factory_code:
            conditions.append("p.factory_code = ?")
            params.append(factory_code)

        where = " AND ".join(conditions)

        if group_by == "product":
            rows = conn.execute(f"""
                SELECT p.sku, p.name, p.brand, p.factory_code, p.category,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT sal.branch_id) as store_count,
                       COUNT(DISTINCT sal.month || '-' || sal.year) as month_count,
                       CASE WHEN COUNT(DISTINCT sal.month || '-' || sal.year) > 0
                            THEN SUM(sal.sale_qty) * 1.0 / COUNT(DISTINCT sal.month || '-' || sal.year)
                            ELSE 0 END as avg_monthly_qty,
                       CASE WHEN COUNT(DISTINCT sal.month || '-' || sal.year) > 0
                            THEN SUM(sal.sale_amount) * 1.0 / COUNT(DISTINCT sal.month || '-' || sal.year)
                            ELSE 0 END as avg_monthly_amount
                FROM sales_records sal
                JOIN products p ON sal.product_id = p.id
                WHERE {where}
                GROUP BY p.id
                ORDER BY total_amount DESC
                LIMIT 500
            """, params).fetchall()

        elif group_by == "branch":
            rows = conn.execute(f"""
                SELECT b.code as branch_code, b.name as branch_name, b.zone, b.channel,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT sal.product_id) as product_count,
                       CASE WHEN COUNT(DISTINCT sal.month || '-' || sal.year) > 0
                            THEN SUM(sal.sale_amount) * 1.0 / COUNT(DISTINCT sal.month || '-' || sal.year)
                            ELSE 0 END as avg_monthly_amount
                FROM sales_records sal
                JOIN branches b ON sal.branch_id = b.id
                JOIN products p ON sal.product_id = p.id
                WHERE {where}
                GROUP BY b.id
                ORDER BY total_amount DESC
            """, params).fetchall()

        elif group_by == "zone":
            rows = conn.execute(f"""
                SELECT b.zone,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT b.id) as store_count,
                       COUNT(DISTINCT sal.product_id) as product_count,
                       CASE WHEN COUNT(DISTINCT sal.month || '-' || sal.year) > 0
                            THEN SUM(sal.sale_amount) * 1.0 / COUNT(DISTINCT sal.month || '-' || sal.year)
                            ELSE 0 END as avg_monthly_amount
                FROM sales_records sal
                JOIN branches b ON sal.branch_id = b.id
                JOIN products p ON sal.product_id = p.id
                WHERE {where}
                GROUP BY b.zone
                ORDER BY total_amount DESC
            """, params).fetchall()

        else:  # factory
            rows = conn.execute(f"""
                SELECT p.factory_code,
                       COUNT(DISTINCT p.id) as product_count,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       COUNT(DISTINCT sal.branch_id) as store_count,
                       CASE WHEN COUNT(DISTINCT sal.month || '-' || sal.year) > 0
                            THEN SUM(sal.sale_amount) * 1.0 / COUNT(DISTINCT sal.month || '-' || sal.year)
                            ELSE 0 END as avg_monthly_amount
                FROM sales_records sal
                JOIN products p ON sal.product_id = p.id
                JOIN branches b ON sal.branch_id = b.id
                WHERE {where}
                GROUP BY p.factory_code
                ORDER BY total_amount DESC
            """, params).fetchall()

        return {"items": [dict(r) for r in rows], "group_by": group_by}


# ─── 3. Best Sellers / Slow Move with Date Range ───
@router.get("/ranking")
def sales_ranking(
    mode: str = Query("best", enum=["best", "slow", "no_movement"]),
    factory_code: str = "",
    year: int = 0,
    months: int = Query(3, ge=1, le=24),
    limit: int = Query(50, ge=1, le=500),
):
    """ดูสินค้าขายดี / Slow move / สินค้าไม่เคลื่อนไหว"""
    with get_db() as conn:
        conditions = ["1=1"]
        params: list = []

        if factory_code:
            conditions.append("p.factory_code = ?")
            params.append(factory_code)
        if year:
            conditions.append("sal.year = ?")
            params.append(year)

        where = " AND ".join(conditions)

        if mode == "no_movement":
            # สินค้าที่มี stock แต่ไม่มียอดขายเลย
            no_move_cond = ["1=1"]
            no_move_params: list = []
            if factory_code:
                no_move_cond.append("p.factory_code = ?")
                no_move_params.append(factory_code)

            no_move_where = " AND ".join(no_move_cond)

            rows = conn.execute(f"""
                SELECT p.sku, p.name, p.brand, p.factory_code, p.category,
                       COALESCE(SUM(sr.stock_qty), 0) as current_stock,
                       0 as total_qty, 0 as total_amount, 0 as avg_monthly_qty
                FROM products p
                LEFT JOIN stock_records sr ON sr.product_id = p.id
                WHERE {no_move_where}
                AND NOT EXISTS (
                    SELECT 1 FROM sales_records sal
                    WHERE sal.product_id = p.id AND sal.sale_qty > 0
                )
                GROUP BY p.id
                HAVING current_stock > 0
                ORDER BY current_stock DESC
                LIMIT ?
            """, no_move_params + [limit]).fetchall()
        else:
            order = "DESC" if mode == "best" else "ASC"
            rows = conn.execute(f"""
                SELECT p.sku, p.name, p.brand, p.factory_code, p.category,
                       SUM(sal.sale_qty) as total_qty,
                       SUM(sal.sale_amount) as total_amount,
                       CASE WHEN COUNT(DISTINCT sal.month || '-' || sal.year) > 0
                            THEN SUM(sal.sale_qty) * 1.0 / COUNT(DISTINCT sal.month || '-' || sal.year)
                            ELSE 0 END as avg_monthly_qty,
                       COUNT(DISTINCT sal.branch_id) as store_count
                FROM sales_records sal
                JOIN products p ON sal.product_id = p.id
                WHERE {where}
                GROUP BY p.id
                HAVING total_qty > 0
                ORDER BY total_qty {order}
                LIMIT ?
            """, params + [limit]).fetchall()

        return {"items": [dict(r) for r in rows], "mode": mode}


# ─── 4. Sales vs Target / YTD ───
@router.get("/vs-target")
def sales_vs_target(
    year: int = 0,
    factory_code: str = "",
):
    """แสดงยอดขาย By Store เทียบเป้า / เทียบ YTD"""
    with get_db() as conn:
        conditions = ["1=1"]
        params: list = []
        if year:
            conditions.append("sal.year = ?")
            params.append(year)
        if factory_code:
            conditions.append("p.factory_code = ?")
            params.append(factory_code)

        where = " AND ".join(conditions)

        # Actual sales by branch
        actuals = conn.execute(f"""
            SELECT b.code as branch_code, b.name as branch_name, b.zone,
                   SUM(sal.sale_qty) as actual_qty,
                   SUM(sal.sale_amount) as actual_amount,
                   COUNT(DISTINCT sal.month) as months_with_sales
            FROM sales_records sal
            JOIN branches b ON sal.branch_id = b.id
            JOIN products p ON sal.product_id = p.id
            WHERE {where}
            GROUP BY b.id
            ORDER BY actual_amount DESC
        """, params).fetchall()

        # Targets by branch
        target_cond = ["1=1"]
        target_params: list = []
        if year:
            target_cond.append("st.year = ?")
            target_params.append(year)

        target_where = " AND ".join(target_cond)

        targets = conn.execute(f"""
            SELECT b.code as branch_code,
                   SUM(st.target_qty) as target_qty,
                   SUM(st.target_amount) as target_amount
            FROM sales_targets st
            JOIN branches b ON st.branch_id = b.id
            WHERE {target_where}
            GROUP BY b.id
        """, target_params).fetchall()

        target_map = {r["branch_code"]: dict(r) for r in targets}

        result = []
        for r in actuals:
            row = dict(r)
            tgt = target_map.get(r["branch_code"], {})
            row["target_qty"] = tgt.get("target_qty", 0) or 0
            row["target_amount"] = tgt.get("target_amount", 0) or 0
            row["achievement_pct"] = (
                round(row["actual_amount"] / row["target_amount"] * 100, 1)
                if row["target_amount"] > 0 else 0
            )
            # YTD = actual so far
            row["ytd_amount"] = row["actual_amount"]
            result.append(row)

        return {"items": result, "year": year}


# ─── 5. Sales Targets CRUD ───
@router.get("/targets")
def list_targets(year: int = 0):
    with get_db() as conn:
        if year:
            rows = conn.execute("""
                SELECT st.*, b.code as branch_code, b.name as branch_name
                FROM sales_targets st
                LEFT JOIN branches b ON st.branch_id = b.id
                WHERE st.year = ?
                ORDER BY st.year DESC, b.code
            """, (year,)).fetchall()
        else:
            rows = conn.execute("""
                SELECT st.*, b.code as branch_code, b.name as branch_name
                FROM sales_targets st
                LEFT JOIN branches b ON st.branch_id = b.id
                ORDER BY st.year DESC, b.code
            """).fetchall()
        return {"items": [dict(r) for r in rows]}


@router.post("/targets")
def create_target(data: dict):
    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO sales_targets (branch_id, product_id, factory_code, year, month, target_qty, target_amount)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (data.get("branch_id"), data.get("product_id"), data.get("factory_code", ""),
             data["year"], data.get("month", ""), data.get("target_qty", 0), data.get("target_amount", 0)),
        )
        return {"id": cur.lastrowid, "message": "Created"}


# ─── 6. PC Commission Calculation ───
@router.get("/pc-commission")
def pc_commission(
    year: int = 0,
    month: str = "",
    branch_code: str = "",
):
    """คำนวณค่าคอม PC"""
    with get_db() as conn:
        # Get commission rules
        rules = conn.execute(
            "SELECT * FROM pc_commission_rules WHERE is_active = 1"
        ).fetchall()
        rules = [dict(r) for r in rules]

        # Get sales data
        conditions = ["1=1"]
        params: list = []
        if year:
            conditions.append("sal.year = ?")
            params.append(year)
        if month:
            conditions.append("sal.month = ?")
            params.append(month)
        if branch_code:
            conditions.append("b.code = ?")
            params.append(branch_code)

        where = " AND ".join(conditions)

        rows = conn.execute(f"""
            SELECT b.code as branch_code, b.name as branch_name,
                   p.sku, p.name as product_name, p.factory_code, p.category,
                   SUM(sal.sale_qty) as total_qty,
                   SUM(sal.sale_amount) as total_amount
            FROM sales_records sal
            JOIN products p ON sal.product_id = p.id
            JOIN branches b ON sal.branch_id = b.id
            WHERE {where}
            GROUP BY b.id, p.id
            ORDER BY b.code, p.sku
        """, params).fetchall()

        result = []
        total_commission = 0
        for r in rows:
            row = dict(r)
            commission = 0
            applied_rule = ""

            for rule in rules:
                match = True
                if rule["factory_code"] and rule["factory_code"] != r["factory_code"]:
                    match = False
                if rule["category"] and rule["category"] != r["category"]:
                    match = False
                if r["total_qty"] < rule["min_qty"] or r["total_qty"] > rule["max_qty"]:
                    match = False

                if match:
                    if rule["commission_per_unit"] > 0:
                        commission = r["total_qty"] * rule["commission_per_unit"]
                    elif rule["commission_rate"] > 0:
                        commission = r["total_amount"] * rule["commission_rate"] / 100
                    applied_rule = rule["name"]
                    break

            row["commission"] = round(commission, 2)
            row["applied_rule"] = applied_rule
            total_commission += commission
            result.append(row)

        return {
            "items": result,
            "total_commission": round(total_commission, 2),
            "rules": rules,
        }


# ─── Commission Rules CRUD ───
@router.get("/commission-rules")
def list_commission_rules():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM pc_commission_rules ORDER BY factory_code, min_qty"
        ).fetchall()
        return {"items": [dict(r) for r in rows]}


@router.post("/commission-rules")
def create_commission_rule(data: dict):
    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO pc_commission_rules
               (name, factory_code, category, min_qty, max_qty, commission_rate, commission_per_unit, is_active)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (data["name"], data.get("factory_code", ""), data.get("category", ""),
             data.get("min_qty", 0), data.get("max_qty", 999999),
             data.get("commission_rate", 0), data.get("commission_per_unit", 0),
             1 if data.get("is_active", True) else 0),
        )
        return {"id": cur.lastrowid, "message": "Created"}


@router.delete("/commission-rules/{rule_id}")
def delete_commission_rule(rule_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM pc_commission_rules WHERE id = ?", (rule_id,))
        return {"message": "Deleted"}
