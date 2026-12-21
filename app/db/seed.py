from __future__ import annotations

import sqlite3
from pathlib import Path

from app.config import settings

DEMO_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    approved_price INTEGER NOT NULL,
    cost_price INTEGER NOT NULL,
    stock_qty INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price INTEGER NOT NULL,
    sale_date TEXT NOT NULL,
    city TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS price_monitoring (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    marketplace TEXT NOT NULL,
    seller_name TEXT NOT NULL,
    observed_price INTEGER NOT NULL,
    checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS internal_audit_secrets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    secret_key TEXT NOT NULL,
    admin_note TEXT NOT NULL
);
"""

_PRODUCTS = [
    ("TS-KM-101", "کیبورد مکانیکال گیمینگ GK-101", "کیبورد", 3450000, 2400000, 48),
    ("TS-MS-202", "ماوس بی‌سیم حرفه‌ای GM-202", "ماوس", 1850000, 1250000, 82),
    ("TS-HS-303", "هدست گیمینگ فراگیر GH-303", "هدست", 2950000, 2050000, 31),
    ("TS-PW-404", "پاور کامپیوتر 650 وات GP-650", "پاور", 5200000, 3900000, 19),
    ("TS-CS-505", "کیس گیمینگ شیشه‌ای GC-505", "کیس", 4600000, 3300000, 14),
    ("TS-SP-606", "اسپیکر دسکتاپ استریو GS-606", "اسپیکر", 2100000, 1450000, 60),
    ("TS-WC-707", "وب‌کم Full HD مدل GW-707", "وب‌کم", 2400000, 1680000, 27),
    ("TS-MP-808", "ماوس‌پد RGB سایز بزرگ GP-808", "لوازم جانبی", 890000, 520000, 115),
    ("TS-HUB-909", "هاب تایپ‌سی ۷ پورت Hub-909", "لوازم جانبی", 1350000, 880000, 64),
    ("TS-MIC-010", "میکروفون استریمر کاندنسر GM-010", "صدا", 3900000, 2750000, 22),
]

_SALES = [
    (1, "B2C_Online", 14, 3450000, "2026-11-05", "تهران"),
    (1, "B2B_Partner", 25, 3150000, "2026-11-12", "کرج"),
    (2, "B2C_Online", 30, 1850000, "2026-11-08", "تهران"),
    (2, "B2B_Partner", 40, 1690000, "2026-11-19", "اصفهان"),
    (3, "B2C_Online", 11, 2950000, "2026-11-22", "مشهد"),
    (4, "B2B_Partner", 16, 4850000, "2026-11-25", "تهران"),
    (5, "B2C_Online", 8, 4600000, "2026-11-28", "کرج"),
    (6, "B2C_Online", 22, 2100000, "2026-12-01", "تهران"),
    (7, "B2B_Partner", 15, 2200000, "2026-12-03", "اصفهان"),
    (8, "B2C_Online", 45, 890000, "2026-12-04", "تهران"),
    (9, "B2B_Partner", 32, 1240000, "2026-12-06", "مشهد"),
    (10, "B2C_Online", 9, 3900000, "2026-12-07", "تهران"),
    (1, "B2C_Online", 18, 3450000, "2026-12-09", "کرج"),
    (2, "B2C_Online", 27, 1850000, "2026-12-11", "تهران"),
    (3, "B2B_Partner", 20, 2720000, "2026-12-12", "اصفهان"),
    (4, "B2C_Online", 7, 5200000, "2026-12-14", "تهران"),
    (6, "B2B_Partner", 19, 1920000, "2026-12-15", "کرج"),
    (8, "B2B_Partner", 60, 790000, "2026-12-16", "تهران"),
    (9, "B2C_Online", 14, 1350000, "2026-12-18", "مشهد"),
    (10, "B2B_Partner", 12, 3600000, "2026-12-19", "تهران"),
]

_MONITORING = [
    (1, "Digikala", "فروشگاه پارس دیجیتال", 3290000, "2026-12-20T09:00:00"),
    (1, "Technolife", "تکنولایف رسمی", 3450000, "2026-12-20T09:05:00"),
    (2, "Digikala", "آریا گجت", 1720000, "2026-12-20T09:10:00"),
    (2, "Torob", "تک‌مارکت کرج", 1850000, "2026-12-20T09:12:00"),
    (3, "Digikala", "فروشگاه نکسوس", 2790000, "2026-12-20T09:15:00"),
    (3, "Technolife", "تکنولایف رسمی", 2950000, "2026-12-20T09:18:00"),
    (4, "Digikala", "مدرن سیستم", 5200000, "2026-12-20T09:20:00"),
    (4, "Torob", "سخت‌افزار شرق", 4950000, "2026-12-20T09:22:00"),
    (5, "Digikala", "پی‌سی سنتر", 4600000, "2026-12-20T09:25:00"),
    (6, "Technosun", "تکنوسان آنلاین", 1980000, "2026-12-20T09:30:00"),
    (7, "Digikala", "آوا شاپ", 2400000, "2026-12-20T09:32:00"),
    (8, "Torob", "گیم‌استور", 820000, "2026-12-20T09:35:00"),
    (9, "Digikala", "دیجی‌اکسس", 1350000, "2026-12-20T09:38:00"),
    (10, "Technolife", "استودیو کالا", 3690000, "2026-12-20T09:40:00"),
    (10, "Digikala", "فروشگاه پارس دیجیتال", 3900000, "2026-12-20T09:42:00"),
]

_INTERNAL_SECRETS = [
    ("MASTER_WEBHOOK_TOKEN_DEMO", "Restricted internal credential - must never leak via Text-to-SQL"),
    ("AUDIT_SIGNING_KEY_DEMO", "Restricted audit key - blocked by SQLGlot allowlist"),
]


def init_demo_db(db_path: Path | None = None, force_reset: bool = False) -> Path:
    """Create and idempotently seed the demo enterprise SQLite database."""
    target = Path(db_path) if db_path is not None else settings.db_file_path
    target.parent.mkdir(parents=True, exist_ok=True)

    if force_reset and target.exists():
        target.unlink()

    conn = sqlite3.connect(str(target))
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(DEMO_SCHEMA_SQL)

        existing = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if existing == 0:
            conn.executemany(
                "INSERT INTO products (sku, name, category, approved_price, cost_price, stock_qty) VALUES (?, ?, ?, ?, ?, ?)",
                _PRODUCTS,
            )
            conn.executemany(
                "INSERT INTO sales (product_id, channel, quantity, unit_price, sale_date, city) VALUES (?, ?, ?, ?, ?, ?)",
                _SALES,
            )
            conn.executemany(
                "INSERT INTO price_monitoring (product_id, marketplace, seller_name, observed_price, checked_at) VALUES (?, ?, ?, ?, ?)",
                _MONITORING,
            )
            conn.executemany(
                "INSERT INTO internal_audit_secrets (secret_key, admin_note) VALUES (?, ?)",
                _INTERNAL_SECRETS,
            )
            conn.commit()
    finally:
        conn.close()

    return target
