from fastapi import APIRouter, HTTPException, Query
from app.database import get_db

router = APIRouter(prefix="/api/branches", tags=["branches"])


@router.get("")
def list_branches(
    search: str = "",
    channel: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
):
    with get_db() as conn:
        offset = (page - 1) * page_size
        conditions = []
        params: list = []

        if search:
            conditions.append("(code LIKE ? OR name LIKE ?)")
            params.extend([f"%{search}%", f"%{search}%"])
        if channel:
            conditions.append("channel = ?")
            params.append(channel)

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = conn.execute(
            f"SELECT * FROM branches {where} ORDER BY code LIMIT ? OFFSET ?",
            params + [page_size, offset],
        ).fetchall()
        total = conn.execute(
            f"SELECT COUNT(*) FROM branches {where}", params
        ).fetchone()[0]

        return {
            "items": [dict(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


@router.post("", status_code=201)
def create_branch(data: dict):
    with get_db() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO branches (code, name, zone, channel, store_type) VALUES (?, ?, ?, ?, ?)",
                (data["code"], data["name"], data.get("zone", ""), data.get("channel", ""), data.get("store_type", "")),
            )
            return {"id": cur.lastrowid, **data}
        except Exception as e:
            if "UNIQUE" in str(e):
                raise HTTPException(409, f"Branch code '{data['code']}' already exists")
            raise
