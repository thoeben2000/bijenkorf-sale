import sqlite3
from datetime import datetime

DB_PATH = "bijenkorf.db"


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            url TEXT NOT NULL,
            image_url TEXT,
            category TEXT
        );

        CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL,
            original_price REAL,
            sale_price REAL NOT NULL,
            discount_pct INTEGER,
            scraped_at TEXT NOT NULL,
            FOREIGN KEY (product_id) REFERENCES products(product_id)
        );
    """)
    conn.commit()
    conn.close()


def upsert_product(product_id, name, url, image_url, category):
    conn = get_connection()
    conn.execute("""
        INSERT INTO products (product_id, name, url, image_url, category)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(product_id) DO UPDATE SET
            name=excluded.name,
            image_url=excluded.image_url,
            category=excluded.category
    """, (product_id, name, url, image_url, category))
    conn.commit()
    conn.close()


def insert_price(product_id, original_price, sale_price, discount_pct):
    conn = get_connection()
    conn.execute("""
        INSERT INTO price_history (product_id, original_price, sale_price, discount_pct, scraped_at)
        VALUES (?, ?, ?, ?, ?)
    """, (product_id, original_price, sale_price, discount_pct, datetime.now().isoformat()))
    conn.commit()
    conn.close()


def get_latest_deals(limit=100, min_discount=0, category=None):
    conn = get_connection()
    query = """
        SELECT
            p.name, p.url, p.image_url, p.category,
            ph.original_price, ph.sale_price, ph.discount_pct, ph.scraped_at
        FROM products p
        JOIN price_history ph ON p.product_id = ph.product_id
        WHERE ph.id IN (
            SELECT MAX(id) FROM price_history GROUP BY product_id
        )
        AND ph.discount_pct >= ?
    """
    params = [min_discount]
    if category:
        query += " AND p.category = ?"
        params.append(category)
    query += " ORDER BY ph.discount_pct DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_last_scrape_time():
    conn = get_connection()
    row = conn.execute("SELECT MAX(scraped_at) as t FROM price_history").fetchone()
    conn.close()
    return row["t"] if row else None


def get_categories():
    conn = get_connection()
    rows = conn.execute("SELECT DISTINCT category FROM products WHERE category IS NOT NULL ORDER BY category").fetchall()
    conn.close()
    return [r["category"] for r in rows]
