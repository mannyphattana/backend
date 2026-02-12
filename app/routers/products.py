from fastapi import APIRouter, HTTPException, Query
from app.database import get_db
from app.models import ProductCreate, ProductUpdate, ProductOut

router = APIRouter(prefix="/api/products", tags=["products"])


@router.get("")
def list_products(
    search: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    with get_db() as conn:
        offset = (page - 1) * page_size

        if search:
            like = f"%{search}%"
            rows = conn.execute(
                "SELECT * FROM products WHERE sku LIKE ? OR name LIKE ? OR brand LIKE ? ORDER BY sku LIMIT ? OFFSET ?",
                (like, like, like, page_size, offset),
            ).fetchall()
            total = conn.execute(
                "SELECT COUNT(*) FROM products WHERE sku LIKE ? OR name LIKE ? OR brand LIKE ?",
                (like, like, like),
            ).fetchone()[0]
        else:
            rows = conn.execute(
                "SELECT * FROM products ORDER BY sku LIMIT ? OFFSET ?",
                (page_size, offset),
            ).fetchall()
            total = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]

        return {
            "items": [dict(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


@router.get("/{product_id}")
def get_product(product_id: int):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Product not found")
        return dict(row)


@router.post("", status_code=201)
def create_product(data: ProductCreate):
    with get_db() as conn:
        try:
            cur = conn.execute(
                """INSERT INTO products (sku, name, brand, category, unit, min_stock, max_stock, price, factory_code, rp_type)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (data.sku, data.name, data.brand, data.category, data.unit,
                 data.min_stock, data.max_stock, data.price, data.factory_code, data.rp_type),
            )
            return {"id": cur.lastrowid, **data.model_dump()}
        except Exception as e:
            if "UNIQUE" in str(e):
                raise HTTPException(409, f"SKU '{data.sku}' already exists")
            raise


@router.put("/{product_id}")
def update_product(product_id: int, data: ProductUpdate):
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if not existing:
            raise HTTPException(404, "Product not found")

        updates = {k: v for k, v in data.model_dump().items() if v is not None}
        if not updates:
            return dict(existing)

        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [product_id]
        conn.execute(
            f"UPDATE products SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            values,
        )
        row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        return dict(row)


@router.delete("/{product_id}")
def delete_product(product_id: int):
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if not existing:
            raise HTTPException(404, "Product not found")
        conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
        return {"message": "Deleted", "id": product_id}


@router.get("/export/all-skus")
def export_all_skus():
    """Return all SKUs for column matching."""
    with get_db() as conn:
        rows = conn.execute("SELECT sku FROM products").fetchall()
        return {"skus": [r["sku"] for r in rows]}
