import sqlite3
import os
from contextlib import contextmanager

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "app.db")


def get_db_path():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    return DB_PATH


def get_connection():
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def get_db():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sku TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            brand TEXT DEFAULT '',
            category TEXT DEFAULT '',
            unit TEXT DEFAULT 'ชิ้น',
            min_stock REAL DEFAULT 0,
            max_stock REAL DEFAULT 0,
            price REAL DEFAULT 0,
            factory_code TEXT DEFAULT '',
            rp_type TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS branches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            zone TEXT DEFAULT '',
            channel TEXT DEFAULT '',
            store_type TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS stock_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            branch_id INTEGER NOT NULL,
            stock_qty REAL DEFAULT 0,
            record_date TEXT NOT NULL,
            source TEXT DEFAULT '',
            item_status TEXT DEFAULT '',
            is_dc INTEGER DEFAULT 0,
            upload_session_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (product_id) REFERENCES products(id),
            FOREIGN KEY (branch_id) REFERENCES branches(id)
        );

        CREATE TABLE IF NOT EXISTS sales_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            branch_id INTEGER NOT NULL,
            sale_qty REAL DEFAULT 0,
            sale_amount REAL DEFAULT 0,
            sale_sqm REAL DEFAULT 0,
            month TEXT DEFAULT '',
            year INTEGER DEFAULT 0,
            source TEXT DEFAULT '',
            upload_session_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (product_id) REFERENCES products(id),
            FOREIGN KEY (branch_id) REFERENCES branches(id)
        );

        CREATE TABLE IF NOT EXISTS display_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            branch_id INTEGER NOT NULL,
            has_display INTEGER DEFAULT 0,
            real_price REAL DEFAULT 0,
            store_price REAL DEFAULT 0,
            status TEXT DEFAULT '',
            note TEXT DEFAULT '',
            checked_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (product_id) REFERENCES products(id),
            FOREIGN KEY (branch_id) REFERENCES branches(id)
        );

        CREATE TABLE IF NOT EXISTS upload_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            file_type TEXT DEFAULT '',
            source_system TEXT DEFAULT '',
            total_rows INTEGER DEFAULT 0,
            matched_rows INTEGER DEFAULT 0,
            unmatched_rows INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            column_mapping TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_products_sku ON products(sku);
        CREATE INDEX IF NOT EXISTS idx_stock_product ON stock_records(product_id);
        CREATE INDEX IF NOT EXISTS idx_stock_branch ON stock_records(branch_id);
        CREATE INDEX IF NOT EXISTS idx_sales_product ON sales_records(product_id);
        CREATE INDEX IF NOT EXISTS idx_sales_branch ON sales_records(branch_id);
        CREATE INDEX IF NOT EXISTS idx_display_product ON display_items(product_id);

        -- ─── Sales Targets ───
        CREATE TABLE IF NOT EXISTS sales_targets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            branch_id INTEGER,
            product_id INTEGER,
            factory_code TEXT DEFAULT '',
            year INTEGER NOT NULL,
            month TEXT DEFAULT '',
            target_qty REAL DEFAULT 0,
            target_amount REAL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (branch_id) REFERENCES branches(id),
            FOREIGN KEY (product_id) REFERENCES products(id)
        );

        -- ─── PC Commission Rules ───
        CREATE TABLE IF NOT EXISTS pc_commission_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            factory_code TEXT DEFAULT '',
            category TEXT DEFAULT '',
            min_qty REAL DEFAULT 0,
            max_qty REAL DEFAULT 999999,
            commission_rate REAL DEFAULT 0,
            commission_per_unit REAL DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        -- ─── Purchase Orders ───
        CREATE TABLE IF NOT EXISTS purchase_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            po_number TEXT UNIQUE NOT NULL,
            branch_id INTEGER,
            product_id INTEGER,
            order_qty REAL DEFAULT 0,
            received_qty REAL DEFAULT 0,
            pending_qty REAL DEFAULT 0,
            status TEXT DEFAULT 'pending',
            order_date TEXT DEFAULT '',
            expected_date TEXT DEFAULT '',
            note TEXT DEFAULT '',
            source TEXT DEFAULT '',
            upload_session_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (branch_id) REFERENCES branches(id),
            FOREIGN KEY (product_id) REFERENCES products(id)
        );

        CREATE INDEX IF NOT EXISTS idx_po_product ON purchase_orders(product_id);
        CREATE INDEX IF NOT EXISTS idx_po_branch ON purchase_orders(branch_id);
        CREATE INDEX IF NOT EXISTS idx_targets_branch ON sales_targets(branch_id);
        """)

        # ─── Add store_chain to branches and sales_records ───
        _safe_add_column(conn, "branches", "store_chain", "TEXT DEFAULT ''")
        _safe_add_column(conn, "sales_records", "store_chain", "TEXT DEFAULT ''")
        _safe_add_column(conn, "sales_records", "document_no", "TEXT DEFAULT ''")
        _safe_add_column(conn, "stock_records", "store_chain", "TEXT DEFAULT ''")

        # ─── Alter existing tables if needed (add new columns safely) ───
        _safe_add_column(conn, "stock_records", "item_status", "TEXT DEFAULT ''")
        _safe_add_column(conn, "stock_records", "is_dc", "INTEGER DEFAULT 0")
        _safe_add_column(conn, "upload_sessions", "store_chain", "TEXT DEFAULT ''")


def _safe_add_column(conn, table: str, column: str, col_type: str):
    """Add a column to a table if it doesn't already exist."""
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
    except Exception:
        pass  # Column already exists
