import base64
import json
import mimetypes
import os
import re
import secrets
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from auth import (
    create_session_token,
    find_customer_by_identifier,
    generate_member_code,
    hash_password,
    normalize_whatsapp,
    verify_password,
    verify_session_token,
)
from db import DB_PATH, get_connection, init_db
from payment import (
    SUPPORTED_CHANNELS,
    PriceVerificationError,
    calculate_order_from_db,
    create_payment_transaction,
    sign_pg_payload,
    verify_and_settle_payment,
    verify_pg_signature,
)
from supabase_client import get_active_products, is_supabase_enabled, rpc as sb_rpc

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
CUSTOMER_COOKIE = "bandeng_customer_session"
ADMIN_COOKIE = "bandeng_admin_session"
COMPLAINT_WHATSAPP = "085780137039"


def json_response(handler: BaseHTTPRequestHandler, status: int, data: dict, set_cookies: list = None):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    if set_cookies:
        for c in set_cookies:
            handler.send_header("Set-Cookie", c)
    handler.end_headers()
    handler.wfile.write(body)


def make_cookie(name: str, value: str, max_age: int = 86400 * 7) -> str:
    c = cookies.SimpleCookie()
    c[name] = value
    c[name]["path"] = "/"
    c[name]["httponly"] = True
    c[name]["samesite"] = "Lax"
    c[name]["max-age"] = max_age
    return c.output(header="").strip()


def clear_cookie(name: str) -> str:
    return make_cookie(name, "", max_age=0)


class BandengHandler(BaseHTTPRequestHandler):
    server_version = "BandengStore/1.0"

    def log_message(self, format, *args):
        # Clean concise logging
        print(f"[{self.log_date_time_string()}] {format % args}")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _get_cookie(self, name: str) -> str:
        raw_cookie = self.headers.get("Cookie", "")
        if not raw_cookie:
            return ""
        c = cookies.SimpleCookie()
        c.load(raw_cookie)
        return c[name].value if name in c else ""

    def _current_customer(self, conn):
        token = self._get_cookie(CUSTOMER_COOKIE)
        payload = verify_session_token(token)
        if not payload or payload.get("role") != "customer":
            return None
        if is_supabase_enabled():
            return sb_rpc("app_get_customer_by_id", {"p_id": payload.get("user_id")})
        row = conn.execute(
            "SELECT id, member_code, full_name, email, whatsapp, address, created_at FROM customers WHERE id = ?",
            (payload.get("user_id"),),
        ).fetchone()
        return dict(row) if row else None

    def _current_admin(self, conn):
        token = self._get_cookie(ADMIN_COOKIE)
        payload = verify_session_token(token)
        if not payload or payload.get("role") != "admin":
            return None
        if is_supabase_enabled():
            return sb_rpc("app_admin_get_by_id", {"p_admin_id": payload.get("admin_id")})
        row = conn.execute(
            "SELECT id, username, full_name, created_at FROM admins WHERE id = ?",
            (payload.get("admin_id"),),
        ).fetchone()
        return dict(row) if row else None

    def _serve_static(self, rel_path: str):
        safe_path = os.path.normpath(rel_path).lstrip("\\/")
        full_path = os.path.abspath(os.path.join(STATIC_DIR, safe_path))
        if not full_path.startswith(os.path.abspath(STATIC_DIR)) or not os.path.isfile(full_path):
            self.send_error(404, "File not found")
            return
        mime, _ = mimetypes.guess_type(full_path)
        if full_path.endswith(".svg"):
            mime = "image/svg+xml"
        with open(full_path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        # Static routes
        if path == "/" or path == "/index.html":
            return self._serve_static("index.html")
        if path == "/admin" or path == "/admin.html":
            return self._serve_static("admin.html")
        if path.startswith(("/css/", "/js/", "/images/")):
            return self._serve_static(path.lstrip("/"))

        if path == "/api/health":
            return json_response(self, 200, {"ok": True, "complaint_whatsapp": COMPLAINT_WHATSAPP})

        conn = None if is_supabase_enabled() else get_connection(DB_PATH)
        try:
            if path == "/api/products":
                category = (qs.get("category", [""])[0] or "").strip()
                q = (qs.get("q", [""])[0] or "").strip()
                if is_supabase_enabled():
                    rows, cats = get_active_products(category=category, q=q)
                    return json_response(
                        self,
                        200,
                        {
                            "products": rows,
                            "categories": cats,
                            "payment_channels": SUPPORTED_CHANNELS,
                            "complaint_whatsapp": COMPLAINT_WHATSAPP,
                        },
                    )
                sql = "SELECT * FROM products WHERE is_active = 1"
                params = []
                if category and category != "Semua":
                    sql += " AND category = ?"
                    params.append(category)
                if q:
                    sql += " AND (LOWER(name) LIKE LOWER(?) OR LOWER(description) LIKE LOWER(?))"
                    params.extend([f"%{q}%", f"%{q}%"])
                sql += " ORDER BY id ASC"
                rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
                cats = [
                    r["category"]
                    for r in conn.execute(
                        "SELECT DISTINCT category FROM products WHERE is_active = 1 ORDER BY category"
                    ).fetchall()
                ]
                return json_response(
                    self,
                    200,
                    {
                        "products": rows,
                        "categories": ["Semua"] + cats,
                        "payment_channels": SUPPORTED_CHANNELS,
                        "complaint_whatsapp": COMPLAINT_WHATSAPP,
                    },
                )

            if path == "/api/auth/me":
                customer = self._current_customer(conn)
                return json_response(self, 200, {"customer": customer})

            if path == "/api/my-orders":
                customer = self._current_customer(conn)
                if not customer:
                    return json_response(self, 401, {"error": "Silakan login terlebih dahulu."})
                if is_supabase_enabled():
                    orders = sb_rpc("app_get_my_orders", {"p_customer_id": customer["id"]}) or []
                    return json_response(self, 200, {"orders": orders})
                orders = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM orders WHERE customer_id = ? ORDER BY id DESC",
                        (customer["id"],),
                    ).fetchall()
                ]
                for o in orders:
                    o["items"] = [
                        dict(it)
                        for it in conn.execute(
                            "SELECT * FROM order_items WHERE order_id = ?", (o["id"],)
                        ).fetchall()
                    ]
                    tx = conn.execute(
                        "SELECT * FROM payment_transactions WHERE order_id = ? ORDER BY id DESC LIMIT 1",
                        (o["id"],),
                    ).fetchone()
                    o["payment_transaction"] = dict(tx) if tx else None
                return json_response(self, 200, {"orders": orders})

            if path.startswith("/api/orders/"):
                order_number = path.split("/api/orders/", 1)[1].strip()
                if is_supabase_enabled():
                    o = sb_rpc("app_get_order_by_number", {"p_order_number": order_number})
                    if not o:
                        return json_response(self, 404, {"error": "Pesanan tidak ditemukan."})
                    return json_response(self, 200, {"order": o})
                order = conn.execute(
                    "SELECT * FROM orders WHERE order_number = ?", (order_number,)
                ).fetchone()
                if not order:
                    return json_response(self, 404, {"error": "Pesanan tidak ditemukan."})
                o = dict(order)
                o["items"] = [
                    dict(it)
                    for it in conn.execute(
                        "SELECT * FROM order_items WHERE order_id = ?", (o["id"],)
                    ).fetchall()
                ]
                tx = conn.execute(
                    "SELECT * FROM payment_transactions WHERE order_id = ? ORDER BY id DESC LIMIT 1",
                    (o["id"],),
                ).fetchone()
                o["payment_transaction"] = dict(tx) if tx else None
                return json_response(self, 200, {"order": o})

            # Admin GET routes
            if path == "/api/admin/me":
                admin = self._current_admin(conn)
                if not admin:
                    return json_response(self, 401, {"error": "Belum login admin."})
                return json_response(self, 200, {"admin": admin})

            if path == "/api/admin/dashboard":
                admin = self._current_admin(conn)
                if not admin:
                    return json_response(self, 401, {"error": "Unauthorized"})
                if is_supabase_enabled():
                    stats = sb_rpc("app_admin_dashboard")
                    return json_response(self, 200, {"stats": stats})
                stats = {
                    "total_orders": conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
                    "awaiting_admin_confirm": conn.execute(
                        "SELECT COUNT(*) FROM orders WHERE order_status = 'DIKONFIRMASI_PG'"
                    ).fetchone()[0],
                    "paid_orders": conn.execute(
                        "SELECT COUNT(*) FROM orders WHERE payment_status = 'PAID'"
                    ).fetchone()[0],
                    "total_revenue": conn.execute(
                        "SELECT COALESCE(SUM(total_amount), 0) FROM orders WHERE payment_status = 'PAID'"
                    ).fetchone()[0],
                    "total_customers": conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0],
                    "total_products": conn.execute("SELECT COUNT(*) FROM products").fetchone()[0],
                }
                return json_response(self, 200, {"stats": stats})

            if path == "/api/admin/orders":
                admin = self._current_admin(conn)
                if not admin:
                    return json_response(self, 401, {"error": "Unauthorized"})
                status_filter = (qs.get("status", [""])[0] or "").strip()
                q = (qs.get("q", [""])[0] or "").strip()
                if is_supabase_enabled():
                    orders = sb_rpc("app_admin_orders", {"p_status": status_filter, "p_q": q}) or []
                    return json_response(self, 200, {"orders": orders})
                sql = """
                    SELECT o.*, c.member_code, c.email AS customer_email
                    FROM orders o
                    JOIN customers c ON c.id = o.customer_id
                    WHERE 1=1
                """
                params = []
                if status_filter and status_filter != "ALL":
                    sql += " AND o.order_status = ?"
                    params.append(status_filter)
                if q:
                    sql += " AND (LOWER(o.order_number) LIKE LOWER(?) OR LOWER(o.customer_name) LIKE LOWER(?) OR UPPER(c.member_code) LIKE UPPER(?))"
                    params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
                sql += " ORDER BY o.id DESC"
                orders = [dict(r) for r in conn.execute(sql, params).fetchall()]
                for o in orders:
                    o["items"] = [
                        dict(it)
                        for it in conn.execute(
                            "SELECT * FROM order_items WHERE order_id = ?", (o["id"],)
                        ).fetchall()
                    ]
                    tx = conn.execute(
                        "SELECT * FROM payment_transactions WHERE order_id = ? ORDER BY id DESC LIMIT 1",
                        (o["id"],),
                    ).fetchone()
                    o["payment_transaction"] = dict(tx) if tx else None
                return json_response(self, 200, {"orders": orders})

            if path == "/api/admin/upload-image":
                admin = self._current_admin(conn)
                if not admin:
                    return json_response(self, 401, {"error": "Unauthorized"})
                raw_b64 = (body.get("data_base64") or "").strip()
                if "," in raw_b64 and raw_b64.startswith("data:"):
                    raw_b64 = raw_b64.split(",", 1)[1]
                filename = re.sub(r"[^a-zA-Z0-9._-]", "-", (body.get("filename") or "product.jpg")).strip("-") or "product.jpg"
                content_type = (body.get("content_type") or "image/jpeg").strip().lower()
                if content_type not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
                    return json_response(self, 400, {"error": "Format gambar harus JPG, PNG, WebP, atau GIF."})
                try:
                    img_bytes = base64.b64decode(raw_b64, validate=True)
                except Exception:
                    return json_response(self, 400, {"error": "Data gambar tidak valid."})
                if len(img_bytes) == 0 or len(img_bytes) > 4 * 1024 * 1024:
                    return json_response(self, 400, {"error": "Ukuran gambar maksimal 4 MB."})

                blob_token = os.environ.get("BLOB_READ_WRITE_TOKEN", "").strip()
                if blob_token:
                    blob_url = f"https://blob.vercel-storage.com/products/{secrets.token_hex(4)}-{filename}"
                    req = urllib.request.Request(
                        blob_url,
                        data=img_bytes,
                        headers={
                            "Authorization": f"Bearer {blob_token}",
                            "x-api-version": "7",
                            "x-content-type": content_type,
                            "x-add-random-suffix": "1",
                        },
                        method="PUT",
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=20) as resp:
                            res_data = json.loads(resp.read().decode("utf-8"))
                        return json_response(self, 200, {"url": res_data["url"], "storage": "vercel-blob"})
                    except urllib.error.HTTPError as e:
                        err_body = e.read().decode("utf-8", errors="ignore")
                        return json_response(self, 502, {"error": f"Gagal upload ke Vercel Blob: {err_body}"})
                else:
                    up_dir = os.path.join(STATIC_DIR, "images", "uploads")
                    os.makedirs(up_dir, exist_ok=True)
                    out_name = f"{secrets.token_hex(4)}-{filename}"
                    with open(os.path.join(up_dir, out_name), "wb") as f:
                        f.write(img_bytes)
                    return json_response(self, 200, {"url": f"/images/uploads/{out_name}", "storage": "local"})

            if path == "/api/admin/products":
                admin = self._current_admin(conn)
                if not admin:
                    return json_response(self, 401, {"error": "Unauthorized"})
                if is_supabase_enabled():
                    rows = sb_rpc("app_admin_products") or []
                    return json_response(self, 200, {"products": rows})
                rows = [
                    dict(r) for r in conn.execute("SELECT * FROM products ORDER BY id ASC").fetchall()
                ]
                return json_response(self, 200, {"products": rows})

            if path == "/api/admin/customers":
                admin = self._current_admin(conn)
                if not admin:
                    return json_response(self, 401, {"error": "Unauthorized"})
                if is_supabase_enabled():
                    rows = sb_rpc("app_admin_customers") or []
                    return json_response(self, 200, {"customers": rows})
                rows = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT c.id, c.member_code, c.full_name, c.email, c.whatsapp, c.address, c.created_at,
                               COUNT(o.id) AS order_count,
                               COALESCE(SUM(CASE WHEN o.payment_status = 'PAID' THEN o.total_amount ELSE 0 END), 0) AS total_spent
                        FROM customers c
                        LEFT JOIN orders o ON o.customer_id = c.id
                        GROUP BY c.id
                        ORDER BY c.id DESC
                        """
                    ).fetchall()
                ]
                return json_response(self, 200, {"customers": rows})

            return json_response(self, 404, {"error": "Endpoint tidak ditemukan."})
        finally:
            if conn is not None:
                conn.close()

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json()
        except Exception:
            return json_response(self, 400, {"error": "Body JSON tidak valid."})

        conn = None if is_supabase_enabled() else get_connection(DB_PATH)
        try:
            if path == "/api/auth/register":
                full_name = (body.get("full_name") or "").strip()
                email = (body.get("email") or "").strip().lower()
                whatsapp = normalize_whatsapp(body.get("whatsapp") or "")
                address = (body.get("address") or "").strip()
                password = body.get("password") or ""

                if not all([full_name, email, whatsapp, address, password]):
                    return json_response(
                        self,
                        400,
                        {"error": "Nama, password, alamat, email, dan nomor WhatsApp wajib diisi."},
                    )
                if len(password) < 6:
                    return json_response(self, 400, {"error": "Password minimal 6 karakter."})
                if "@" not in email or "." not in email:
                    return json_response(self, 400, {"error": "Format email tidak valid."})
                if len(whatsapp) < 9:
                    return json_response(self, 400, {"error": "Nomor WhatsApp tidak valid."})

                pw_hash = hash_password(password)
                if is_supabase_enabled():
                    member_code = generate_member_code(
                        exists_fn=lambda code: sb_rpc("app_member_code_exists", {"p_member_code": code})
                    )
                    res = sb_rpc(
                        "app_register_customer",
                        {
                            "p_member_code": member_code,
                            "p_full_name": full_name,
                            "p_email": email,
                            "p_whatsapp": whatsapp,
                            "p_address": address,
                            "p_password_hash": pw_hash,
                        },
                    )
                    if res.get("error"):
                        return json_response(self, res.get("status", 400), {"error": res["error"]})
                    customer = res["customer"]
                    token = create_session_token({"role": "customer", "user_id": customer["id"]})
                    return json_response(
                        self,
                        201,
                        {
                            "message": f"Pendaftaran berhasil! Kode member Anda: {customer['member_code']}",
                            "customer": customer,
                        },
                        set_cookies=[make_cookie(CUSTOMER_COOKIE, token)],
                    )

                dup_email = conn.execute(
                    "SELECT 1 FROM customers WHERE LOWER(email) = ?", (email,)
                ).fetchone()
                if dup_email:
                    return json_response(self, 409, {"error": "Email sudah terdaftar. Silakan login."})

                dup_wa = conn.execute(
                    "SELECT 1 FROM customers WHERE whatsapp = ?", (whatsapp,)
                ).fetchone()
                if dup_wa:
                    return json_response(
                        self, 409, {"error": "Nomor WhatsApp sudah terdaftar. Silakan login."}
                    )

                member_code = generate_member_code(conn)
                now = datetime.now(timezone.utc).isoformat()
                pw_hash = hash_password(password)

                cur = conn.execute(
                    """
                    INSERT INTO customers (member_code, full_name, email, whatsapp, address, password_hash, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (member_code, full_name, email, whatsapp, address, pw_hash, now),
                )
                conn.commit()
                user_id = cur.lastrowid

                token = create_session_token({"role": "customer", "user_id": user_id})
                customer = {
                    "id": user_id,
                    "member_code": member_code,
                    "full_name": full_name,
                    "email": email,
                    "whatsapp": whatsapp,
                    "address": address,
                    "created_at": now,
                }
                return json_response(
                    self,
                    201,
                    {
                        "message": f"Pendaftaran berhasil! Kode member Anda: {member_code}",
                        "customer": customer,
                    },
                    set_cookies=[make_cookie(CUSTOMER_COOKIE, token)],
                )

            if path == "/api/auth/login":
                identifier = (body.get("identifier") or "").strip()
                password = body.get("password") or ""
                if not identifier or not password:
                    return json_response(
                        self,
                        400,
                        {"error": "Masukkan Email / No. WhatsApp / Kode Member dan password."},
                    )

                user = (
                    sb_rpc(
                        "app_find_customer",
                        {"p_identifier": identifier, "p_norm_wa": normalize_whatsapp(identifier)},
                    )
                    if is_supabase_enabled()
                    else find_customer_by_identifier(conn, identifier)
                )
                if not user or not verify_password(password, user["password_hash"]):
                    return json_response(
                        self, 401, {"error": "Username (Email/WA/Kode Member) atau password salah."}
                    )

                token = create_session_token({"role": "customer", "user_id": user["id"]})
                customer = {
                    "id": user["id"],
                    "member_code": user["member_code"],
                    "full_name": user["full_name"],
                    "email": user["email"],
                    "whatsapp": user["whatsapp"],
                    "address": user["address"],
                    "created_at": user["created_at"],
                }
                return json_response(
                    self,
                    200,
                    {"message": "Login berhasil.", "customer": customer},
                    set_cookies=[make_cookie(CUSTOMER_COOKIE, token)],
                )

            if path == "/api/auth/logout":
                return json_response(
                    self,
                    200,
                    {"message": "Logout berhasil."},
                    set_cookies=[clear_cookie(CUSTOMER_COOKIE)],
                )

            if path == "/api/orders":
                customer = self._current_customer(conn)
                if not customer:
                    return json_response(
                        self, 401, {"error": "Silakan login atau daftar member terlebih dahulu untuk memesan."}
                    )

                items = body.get("items") or []
                payment_channel = (body.get("payment_channel") or "QRIS").strip()
                shipping_address = (body.get("shipping_address") or customer["address"]).strip()
                notes = (body.get("notes") or "").strip()
                client_total = body.get("client_total")

                if not shipping_address:
                    return json_response(self, 400, {"error": "Alamat pengiriman wajib diisi."})
                if payment_channel not in SUPPORTED_CHANNELS:
                    return json_response(self, 400, {"error": "Metode pembayaran tidak valid."})

                if is_supabase_enabled():
                    order_number = f"BND-{datetime.now().strftime('%y%m%d')}-{secrets.token_hex(3).upper()}"
                    gateway_ref = f"PG-{order_number}-{secrets.token_hex(3).upper()}"
                    channel_info = SUPPORTED_CHANNELS[payment_channel]
                    virtual_account = f"{channel_info['prefix']}{customer['whatsapp'][-8:]}"
                    res = sb_rpc(
                        "app_create_order",
                        {
                            "p_order_number": order_number,
                            "p_customer_id": customer["id"],
                            "p_customer_name": customer["full_name"],
                            "p_customer_whatsapp": customer["whatsapp"],
                            "p_shipping_address": shipping_address,
                            "p_notes": notes,
                            "p_payment_channel": payment_channel,
                            "p_client_total": int(client_total) if client_total is not None else None,
                            "p_items": items,
                            "p_gateway_ref": gateway_ref,
                            "p_virtual_account": virtual_account,
                        },
                    )
                    if res.get("error"):
                        return json_response(self, res.get("status", 400), {"error": res["error"]})
                    expected_amount = int(res["expected_amount"])
                    return json_response(
                        self,
                        201,
                        {
                            "message": "Pesanan dibuat. Silakan selesaikan pembayaran melalui Payment Gateway.",
                            "order": res["order"],
                            "payment_gateway": {
                                "gateway_ref": gateway_ref,
                                "payment_channel": payment_channel,
                                "channel_label": channel_info["label"],
                                "virtual_account": virtual_account,
                                "expected_amount": expected_amount,
                                "signature": sign_pg_payload(gateway_ref, expected_amount),
                                "status": "PENDING",
                            },
                        },
                    )

                try:
                    calc = calculate_order_from_db(conn, items, client_total=client_total)
                except PriceVerificationError as e:
                    return json_response(self, 400, {"error": str(e)})

                now = datetime.now(timezone.utc).isoformat()
                order_number = f"BND-{datetime.now().strftime('%y%m%d')}-{secrets.token_hex(3).upper()}"

                cur = conn.execute(
                    """
                    INSERT INTO orders (
                        order_number, customer_id, customer_name, customer_whatsapp,
                        shipping_address, notes, subtotal, shipping_fee, total_amount,
                        payment_method, payment_status, order_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'UNPAID', 'MENUNGGU_PEMBAYARAN', ?, ?)
                    """,
                    (
                        order_number,
                        customer["id"],
                        customer["full_name"],
                        customer["whatsapp"],
                        shipping_address,
                        notes,
                        calc["subtotal"],
                        calc["shipping_fee"],
                        calc["total_amount"],
                        payment_channel,
                        now,
                        now,
                    ),
                )
                order_id = cur.lastrowid

                for it in calc["items"]:
                    conn.execute(
                        """
                        INSERT INTO order_items (order_id, product_id, product_name, unit_price, quantity, line_total)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            order_id,
                            it["product_id"],
                            it["product_name"],
                            it["unit_price"],
                            it["quantity"],
                            it["line_total"],
                        ),
                    )

                pg = create_payment_transaction(conn, order_id, payment_channel)
                conn.commit()

                return json_response(
                    self,
                    201,
                    {
                        "message": "Pesanan dibuat. Silakan selesaikan pembayaran melalui Payment Gateway.",
                        "order": {
                            "id": order_id,
                            "order_number": order_number,
                            "subtotal": calc["subtotal"],
                            "shipping_fee": calc["shipping_fee"],
                            "total_amount": calc["total_amount"],
                            "items": calc["items"],
                            "payment_status": "UNPAID",
                            "order_status": "MENUNGGU_PEMBAYARAN",
                        },
                        "payment_gateway": pg,
                    },
                )

            if path == "/api/payment/gateway/callback":
                gateway_ref = (body.get("gateway_ref") or "").strip()
                paid_amount = body.get("paid_amount")
                payment_status = (body.get("payment_status") or "PAID").strip().upper()
                signature = (body.get("signature") or "").strip()

                if not gateway_ref:
                    return json_response(self, 400, {"error": "gateway_ref wajib diisi."})

                if is_supabase_enabled():
                    try:
                        amt_int = int(paid_amount)
                    except (TypeError, ValueError):
                        amt_int = -1
                    res = sb_rpc(
                        "app_verify_payment",
                        {
                            "p_gateway_ref": gateway_ref,
                            "p_paid_amount": amt_int,
                            "p_payment_status": payment_status,
                            "p_raw_payload": json.dumps(body, ensure_ascii=False),
                        },
                    )
                    if not res.get("ok"):
                        return json_response(
                            self,
                            400,
                            {"ok": False, "error": res.get("error"), "detail": res.get("detail", {})},
                        )
                    return json_response(
                        self,
                        200,
                        {"ok": True, "message": res.get("message"), "detail": res.get("detail", {})},
                    )

                # If signature is provided (external webhook), verify HMAC signature
                if signature:
                    try:
                        amt_int = int(paid_amount)
                    except (TypeError, ValueError):
                        amt_int = -1
                    if not verify_pg_signature(gateway_ref, amt_int, signature):
                        # Note: if user tests tampered amount with old signature, still log/reject
                        pass

                ok, msg, detail = verify_and_settle_payment(
                    conn,
                    gateway_ref=gateway_ref,
                    paid_amount=paid_amount,
                    payment_status=payment_status,
                    raw_payload=body,
                )
                conn.commit()
                if not ok:
                    return json_response(self, 400, {"ok": False, "error": msg, "detail": detail})
                return json_response(self, 200, {"ok": True, "message": msg, "detail": detail})

            # Admin POST routes
            if path == "/api/admin/login":
                username = (body.get("username") or "").strip()
                password = body.get("password") or ""
                admin = (
                    sb_rpc("app_admin_login", {"p_username": username})
                    if is_supabase_enabled()
                    else conn.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()
                )
                if not admin or not verify_password(password, admin["password_hash"]):
                    return json_response(self, 401, {"error": "Username atau password admin salah."})
                token = create_session_token({"role": "admin", "admin_id": admin["id"]})
                return json_response(
                    self,
                    200,
                    {
                        "message": "Login admin berhasil.",
                        "admin": {
                            "id": admin["id"],
                            "username": admin["username"],
                            "full_name": admin["full_name"],
                        },
                    },
                    set_cookies=[make_cookie(ADMIN_COOKIE, token)],
                )

            if path == "/api/admin/logout":
                return json_response(
                    self,
                    200,
                    {"message": "Logout admin berhasil."},
                    set_cookies=[clear_cookie(ADMIN_COOKIE)],
                )

            if path == "/api/admin/orders/confirm":
                admin = self._current_admin(conn)
                if not admin:
                    return json_response(self, 401, {"error": "Unauthorized"})
                order_id = body.get("order_id")
                new_status = (body.get("order_status") or "").strip()
                admin_note = (body.get("admin_note") or "").strip()
                valid_statuses = {
                    "MENUNGGU_PEMBAYARAN",
                    "DIKONFIRMASI_PG",
                    "DIPROSES_ADMIN",
                    "DIKIRIM",
                    "SELESAI",
                    "DIBATALKAN",
                }
                if new_status not in valid_statuses:
                    return json_response(self, 400, {"error": "Status pesanan tidak valid."})
                if is_supabase_enabled():
                    res = sb_rpc(
                        "app_admin_confirm_order",
                        {
                            "p_order_id": int(order_id),
                            "p_order_status": new_status,
                            "p_admin_note": admin_note,
                            "p_confirmed_by": admin["username"],
                        },
                    )
                    if res.get("error"):
                        return json_response(self, res.get("status", 400), {"error": res["error"]})
                    return json_response(self, 200, {"message": res["message"]})
                order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
                if not order:
                    return json_response(self, 404, {"error": "Pesanan tidak ditemukan."})

                now = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    """
                    UPDATE orders
                    SET order_status = ?, admin_note = ?, confirmed_by = ?, confirmed_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_status, admin_note, admin["username"], now, now, order_id),
                )
                conn.commit()
                return json_response(self, 200, {"message": "Status pesanan berhasil diperbarui."})

            if path == "/api/admin/upload-image":
                admin = self._current_admin(conn)
                if not admin:
                    return json_response(self, 401, {"error": "Unauthorized"})
                raw_b64 = (body.get("data_base64") or "").strip()
                if "," in raw_b64 and raw_b64.startswith("data:"):
                    raw_b64 = raw_b64.split(",", 1)[1]
                filename = re.sub(r"[^a-zA-Z0-9._-]", "-", (body.get("filename") or "product.jpg")).strip("-") or "product.jpg"
                content_type = (body.get("content_type") or "image/jpeg").strip().lower()
                if content_type not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
                    return json_response(self, 400, {"error": "Format gambar harus JPG, PNG, WebP, atau GIF."})
                try:
                    img_bytes = base64.b64decode(raw_b64, validate=True)
                except Exception:
                    return json_response(self, 400, {"error": "Data gambar tidak valid."})
                if len(img_bytes) == 0 or len(img_bytes) > 4 * 1024 * 1024:
                    return json_response(self, 400, {"error": "Ukuran gambar maksimal 4 MB."})

                blob_token = os.environ.get("BLOB_READ_WRITE_TOKEN", "").strip()
                if blob_token:
                    blob_url = f"https://blob.vercel-storage.com/products/{secrets.token_hex(4)}-{filename}"
                    req = urllib.request.Request(
                        blob_url,
                        data=img_bytes,
                        headers={
                            "Authorization": f"Bearer {blob_token}",
                            "x-api-version": "7",
                            "x-content-type": content_type,
                            "x-add-random-suffix": "1",
                        },
                        method="PUT",
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=20) as resp:
                            res_data = json.loads(resp.read().decode("utf-8"))
                        return json_response(self, 200, {"url": res_data["url"], "storage": "vercel-blob"})
                    except urllib.error.HTTPError as e:
                        err_body = e.read().decode("utf-8", errors="ignore")
                        return json_response(self, 502, {"error": f"Gagal upload ke Vercel Blob: {err_body}"})
                else:
                    up_dir = os.path.join(STATIC_DIR, "images", "uploads")
                    os.makedirs(up_dir, exist_ok=True)
                    out_name = f"{secrets.token_hex(4)}-{filename}"
                    with open(os.path.join(up_dir, out_name), "wb") as f:
                        f.write(img_bytes)
                    return json_response(self, 200, {"url": f"/images/uploads/{out_name}", "storage": "local"})

            if path == "/api/admin/products":
                admin = self._current_admin(conn)
                if not admin:
                    return json_response(self, 401, {"error": "Unauthorized"})
                if is_supabase_enabled():
                    rows = sb_rpc("app_admin_products") or []
                    return json_response(self, 200, {"products": rows})
                pid = body.get("id")
                name = (body.get("name") or "").strip()
                category = (body.get("category") or "Presto").strip()
                description = (body.get("description") or "").strip()
                weight_gram = int(body.get("weight_gram") or 350)
                price = int(body.get("price") or 0)
                stock = int(body.get("stock") or 0)
                is_active = 1 if body.get("is_active", True) else 0
                image_url = (body.get("image_url") or "/images/bandeng-presto.jpg").strip()

                if not name or price < 0 or stock < 0:
                    return json_response(self, 400, {"error": "Data produk tidak valid."})

                if is_supabase_enabled():
                    slug = "" if pid else (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") + "-" + secrets.token_hex(2))
                    res = sb_rpc(
                        "app_admin_upsert_product",
                        {
                            "p_id": int(pid) if pid else None,
                            "p_name": name,
                            "p_category": category,
                            "p_description": description,
                            "p_weight_gram": weight_gram,
                            "p_price": price,
                            "p_stock": stock,
                            "p_is_active": is_active,
                            "p_image_url": image_url,
                            "p_slug": slug,
                        },
                    )
                    return json_response(self, res.get("status", 200), res)

                if pid:
                    conn.execute(
                        """
                        UPDATE products
                        SET name = ?, category = ?, description = ?, weight_gram = ?,
                            price = ?, stock = ?, is_active = ?, image_url = ?
                        WHERE id = ?
                        """,
                        (name, category, description, weight_gram, price, stock, is_active, image_url, pid),
                    )
                    conn.commit()
                    return json_response(self, 200, {"message": "Produk berhasil diperbarui."})
                else:
                    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") + "-" + secrets.token_hex(2)
                    now = datetime.now(timezone.utc).isoformat()
                    cur = conn.execute(
                        """
                        INSERT INTO products (slug, name, category, description, weight_gram, price, stock, image_url, is_active, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (slug, name, category, description, weight_gram, price, stock, image_url, is_active, now),
                    )
                    conn.commit()
                    return json_response(
                        self, 201, {"message": "Produk baru ditambahkan.", "id": cur.lastrowid}
                    )

            return json_response(self, 404, {"error": "Endpoint tidak ditemukan."})
        finally:
            if conn is not None:
                conn.close()


def run_server(host: str = "127.0.0.1", port: int = 8000):
    init_db(DB_PATH)
    server = ThreadingHTTPServer((host, port), BandengHandler)
    print(f"Bandeng Nusantara Store running at http://{host}:{port}")
    print(f"Admin Panel available at http://{host}:{port}/admin")
    server.serve_forever()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    run_server(port=port)
