import sqlite3
import os
from datetime import datetime, timezone

_DEFAULT_DB = (
    "/tmp/bandeng_store.db"
    if os.environ.get("VERCEL")
    else os.path.join(os.path.dirname(__file__), "bandeng_store.db")
)
DB_PATH = os.environ.get("BANDENG_DB_PATH", _DEFAULT_DB)
_INITIALIZED_PATHS = set()


def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: str = DB_PATH) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_code TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                whatsapp TEXT NOT NULL UNIQUE,
                address TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS admins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                weight_gram INTEGER NOT NULL,
                price INTEGER NOT NULL CHECK(price >= 0),
                stock INTEGER NOT NULL DEFAULT 0 CHECK(stock >= 0),
                image_url TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_number TEXT NOT NULL UNIQUE,
                customer_id INTEGER NOT NULL,
                customer_name TEXT NOT NULL,
                customer_whatsapp TEXT NOT NULL,
                shipping_address TEXT NOT NULL,
                notes TEXT DEFAULT '',
                subtotal INTEGER NOT NULL CHECK(subtotal >= 0),
                shipping_fee INTEGER NOT NULL DEFAULT 0 CHECK(shipping_fee >= 0),
                total_amount INTEGER NOT NULL CHECK(total_amount >= 0),
                payment_method TEXT NOT NULL,
                payment_status TEXT NOT NULL DEFAULT 'UNPAID',
                order_status TEXT NOT NULL DEFAULT 'MENUNGGU_PEMBAYARAN',
                admin_note TEXT DEFAULT '',
                confirmed_by TEXT DEFAULT '',
                confirmed_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                unit_price INTEGER NOT NULL CHECK(unit_price >= 0),
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                line_total INTEGER NOT NULL CHECK(line_total >= 0),
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
                FOREIGN KEY (product_id) REFERENCES products(id)
            );

            CREATE TABLE IF NOT EXISTS payment_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                gateway_ref TEXT NOT NULL UNIQUE,
                payment_channel TEXT NOT NULL,
                expected_amount INTEGER NOT NULL,
                paid_amount INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'PENDING',
                raw_payload TEXT DEFAULT '',
                verified_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
            );
            """
        )

        # Seed default admin if none exists
        now = datetime.now(timezone.utc).isoformat()
        existing_admin = conn.execute("SELECT id FROM admins WHERE username = ?", ("admin",)).fetchone()
        if not existing_admin:
            from auth import hash_password
            conn.execute(
                "INSERT INTO admins (username, full_name, password_hash, created_at) VALUES (?, ?, ?, ?)",
                ("admin", "Admin Bandeng Juwana", hash_password("admin123"), now),
            )

        # Seed initial processed bandeng products if empty
        product_count = conn.execute("SELECT COUNT(*) AS c FROM products").fetchone()["c"]
        if product_count == 0:
            seed_products = [
                (
                    "bandeng-presto-duri-lunak",
                    "Bandeng Presto Duri Lunak",
                    "Presto",
                    "Bandeng segar pilihan dipresto dengan bumbu kunyit, bawang putih, dan rempah khas hingga duri lunak sempurna. Siap goreng atau kukus, dilengkapi sambal terasi.",
                    450,
                    48000,
                    50,
                    "/images/bandeng-presto.svg",
                ),
                (
                    "bandeng-asap-khas-sidoarjo",
                    "Bandeng Asap Khas Nusantara",
                    "Asap",
                    "Diasap perlahan menggunakan batok kelapa dan kayu manis selama 6 jam. Aroma smokey menggoda, daging padat gurih, tahan hingga 5 hari suhu ruang.",
                    500,
                    55000,
                    40,
                    "/images/bandeng-asap.svg",
                ),
                (
                    "otak-otak-bandeng-bakar",
                    "Otak-Otak Bandeng Spesial",
                    "Otak-Otak",
                    "Daging bandeng halus dicampur santan kental, telur, dan bumbu rempah lalu dibungkus kulit ikan utuh dan dipanggang. Tanpa pengawet.",
                    350,
                    42000,
                    35,
                    "/images/otak-otak.svg",
                ),
                (
                    "bandeng-tanpa-duri-cabut",
                    "Bandeng Cabut Duri Segar (Vacum)",
                    "Cabut Duri",
                    "Ikan bandeng segar yang sudah dicabut durinya secara higienis, praktis untuk dimasak anak-anak dan keluarga. Dikemas vakum food-grade.",
                    400,
                    38000,
                    60,
                    "/images/cabut-duri.svg",
                ),
                (
                    "abon-bandeng-gurih",
                    "Abon Ikan Bandeng Premium",
                    "Keringan",
                    "Abon daging bandeng suwir halus dimasak dengan gula aren dan rempah pilihan. Renyah, gurih, cocok untuk lauk praktis & oleh-oleh.",
                    150,
                    35000,
                    75,
                    "/images/abon-bandeng.svg",
                ),
                (
                    "pepes-bandeng-daun-kemangi",
                    "Pepes Bandeng Kemangi Pedas",
                    "Siap Saji",
                    "Bandeng presto tanpa duri dibalut bumbu kuning pedas, tomat segar, cabai rawit, dan daun kemangi wangi dalam balutan daun pisang.",
                    300,
                    32000,
                    30,
                    "/images/pepes-bandeng.svg",
                ),
            ]
            for slug, name, category, desc, weight, price, stock, img in seed_products:
                conn.execute(
                    """
                    INSERT INTO products (slug, name, category, description, weight_gram, price, stock, image_url, is_active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (slug, name, category, desc, weight, price, stock, img, now),
                )

        conn.commit()
    finally:
        conn.close()
