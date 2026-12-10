import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timezone
from typing import List, Tuple

PG_WEBHOOK_SECRET = os.environ.get("BANDENG_PG_SECRET", "pg-webhook-secret-bandeng-2026").encode("utf-8")

SUPPORTED_CHANNELS = {
    "QRIS": {"label": "QRIS (Semua E-Wallet & M-Banking)", "prefix": "ID10200300"},
    "VA_BCA": {"label": "BCA Virtual Account", "prefix": "3901"},
    "VA_BRI": {"label": "BRI Virtual Account", "prefix": "88810"},
    "VA_MANDIRI": {"label": "Mandiri Virtual Account", "prefix": "89508"},
    "EWALLET_GOPAY": {"label": "GoPay / OVO / DANA", "prefix": "0857"},
}

FREE_SHIPPING_THRESHOLD = 150000
FLAT_SHIPPING_FEE = 15000


class PriceVerificationError(ValueError):
    pass


def compute_shipping_fee(subtotal: int) -> int:
    return 0 if subtotal >= FREE_SHIPPING_THRESHOLD else FLAT_SHIPPING_FEE


def calculate_order_from_db(conn, items: List[dict], client_total: int = None) -> dict:
    """
    Strictly calculate order line items, subtotal, shipping, and total_amount
    by querying product prices directly from the SQLite database.
    """
    if not items:
        raise PriceVerificationError("Keranjang belanja tidak boleh kosong.")

    merged_qty = {}
    for item in items:
        try:
            pid = int(item.get("product_id"))
            qty = int(item.get("quantity"))
        except (TypeError, ValueError):
            raise PriceVerificationError("Format produk atau jumlah tidak valid.")
        if qty <= 0:
            raise PriceVerificationError("Jumlah pesanan minimal 1.")
        merged_qty[pid] = merged_qty.get(pid, 0) + qty

    resolved_items = []
    subtotal = 0

    for pid, qty in merged_qty.items():
        product = conn.execute(
            "SELECT id, name, price, stock, is_active FROM products WHERE id = ?",
            (pid,),
        ).fetchone()
        if not product or not product["is_active"]:
            raise PriceVerificationError(f"Produk ID {pid} tidak tersedia.")
        if product["stock"] < qty:
            raise PriceVerificationError(
                f"Stok '{product['name']}' tidak mencukupi (tersisa {product['stock']})."
            )
        unit_price = int(product["price"])
        line_total = unit_price * qty
        subtotal += line_total
        resolved_items.append(
            {
                "product_id": product["id"],
                "product_name": product["name"],
                "unit_price": unit_price,
                "quantity": qty,
                "line_total": line_total,
            }
        )

    shipping_fee = compute_shipping_fee(subtotal)
    total_amount = subtotal + shipping_fee

    if client_total is not None and int(client_total) != total_amount:
        raise PriceVerificationError(
            f"Total harga tidak sesuai dengan database (client: Rp {int(client_total):,}, server: Rp {total_amount:,})."
        )

    return {
        "items": resolved_items,
        "subtotal": subtotal,
        "shipping_fee": shipping_fee,
        "total_amount": total_amount,
    }


def sign_pg_payload(gateway_ref: str, amount: int) -> str:
    msg = f"{gateway_ref}:{amount}".encode("utf-8")
    return hmac.new(PG_WEBHOOK_SECRET, msg, hashlib.sha256).hexdigest()


def verify_pg_signature(gateway_ref: str, amount: int, signature: str) -> bool:
    expected = sign_pg_payload(gateway_ref, amount)
    return hmac.compare_digest(expected, signature or "")


def create_payment_transaction(conn, order_id: int, payment_channel: str) -> dict:
    if payment_channel not in SUPPORTED_CHANNELS:
        raise ValueError("Metode pembayaran tidak didukung.")

    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        raise ValueError("Pesanan tidak ditemukan.")

    now = datetime.now(timezone.utc).isoformat()
    gateway_ref = f"PG-{order['order_number']}-{secrets.token_hex(3).upper()}"
    expected_amount = int(order["total_amount"])

    channel_info = SUPPORTED_CHANNELS[payment_channel]
    virtual_account = f"{channel_info['prefix']}{order['customer_whatsapp'][-8:]}"

    conn.execute(
        """
        INSERT INTO payment_transactions (
            order_id, gateway_ref, payment_channel, expected_amount, paid_amount, status, created_at
        ) VALUES (?, ?, ?, ?, 0, 'PENDING', ?)
        """,
        (order_id, gateway_ref, payment_channel, expected_amount, now),
    )

    return {
        "gateway_ref": gateway_ref,
        "payment_channel": payment_channel,
        "channel_label": channel_info["label"],
        "virtual_account": virtual_account,
        "expected_amount": expected_amount,
        "signature": sign_pg_payload(gateway_ref, expected_amount),
        "status": "PENDING",
    }


def verify_and_settle_payment(
    conn,
    gateway_ref: str,
    paid_amount: int,
    payment_status: str = "PAID",
    raw_payload: dict = None,
) -> Tuple[bool, str, dict]:
    """
    Verify payment from Payment Gateway by checking:
    1. Transaction exists and is not already settled.
    2. Order total matches live sum of order_items * current/recorded DB prices.
    3. paid_amount == expected_amount from database.
    """
    tx = conn.execute(
        "SELECT * FROM payment_transactions WHERE gateway_ref = ?",
        (gateway_ref,),
    ).fetchone()
    if not tx:
        return False, "Referensi transaksi Payment Gateway tidak ditemukan.", {}

    order = conn.execute("SELECT * FROM orders WHERE id = ?", (tx["order_id"],)).fetchone()
    if not order:
        return False, "Pesanan terkait tidak ditemukan.", {}

    if tx["status"] == "PAID" and order["payment_status"] == "PAID":
        return True, "Pembayaran sudah terverifikasi sebelumnya.", {
            "order_number": order["order_number"],
            "gateway_ref": gateway_ref,
            "total_amount": int(order["total_amount"]),
        }

    # Re-verify order total against database product prices & order_items
    items = conn.execute(
        """
        SELECT oi.product_id, oi.quantity, oi.unit_price, p.price AS db_price, p.name
        FROM order_items oi
        JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = ?
        """,
        (order["id"],),
    ).fetchall()

    recalculated_subtotal = sum(int(row["db_price"]) * int(row["quantity"]) for row in items)
    recalculated_total = recalculated_subtotal + compute_shipping_fee(recalculated_subtotal)

    # Ensure recorded order total matches DB prices
    db_expected_amount = int(order["total_amount"])
    if recalculated_total != db_expected_amount:
        # Use current DB price total as authoritative check if price changed or tampered
        db_expected_amount = recalculated_total

    now = datetime.now(timezone.utc).isoformat()
    payload_str = json.dumps(raw_payload or {}, ensure_ascii=False)

    try:
        paid_val = int(paid_amount)
    except (TypeError, ValueError):
        paid_val = -1

    if payment_status != "PAID":
        conn.execute(
            """
            UPDATE payment_transactions
            SET status = ?, paid_amount = ?, raw_payload = ?, verified_at = ?
            WHERE id = ?
            """,
            (payment_status, max(0, paid_val), payload_str, now, tx["id"]),
        )
        conn.execute(
            "UPDATE orders SET payment_status = ?, updated_at = ? WHERE id = ?",
            (payment_status, now, order["id"]),
        )
        return False, f"Status pembayaran dari gateway: {payment_status}.", {
            "order_number": order["order_number"],
            "expected_amount": db_expected_amount,
            "paid_amount": paid_val,
        }

    if paid_val != db_expected_amount:
        conn.execute(
            """
            UPDATE payment_transactions
            SET status = 'AMOUNT_MISMATCH', paid_amount = ?, raw_payload = ?, verified_at = ?
            WHERE id = ?
            """,
            (max(0, paid_val), payload_str, now, tx["id"]),
        )
        conn.execute(
            """
            UPDATE orders
            SET payment_status = 'MISMATCH',
                order_status = 'MENUNGGU_VERIFIKASI_PEMBAYARAN',
                admin_note = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                f"Nominal bayar (Rp {paid_val:,}) tidak sama dengan total DB (Rp {db_expected_amount:,}).",
                now,
                order["id"],
            ),
        )
        return False, (
            f"Jumlah bayar Rp {paid_val:,} tidak sesuai dengan total pesanan di database Rp {db_expected_amount:,}."
        ), {
            "order_number": order["order_number"],
            "expected_amount": db_expected_amount,
            "paid_amount": paid_val,
        }

    # Exact match! Settle payment and send confirmation into Admin Panel
    conn.execute(
        """
        UPDATE payment_transactions
        SET status = 'PAID', paid_amount = ?, raw_payload = ?, verified_at = ?
        WHERE id = ?
        """,
        (paid_val, payload_str, now, tx["id"]),
    )
    conn.execute(
        """
        UPDATE orders
        SET payment_status = 'PAID',
            order_status = 'DIKONFIRMASI_PG',
            updated_at = ?
        WHERE id = ?
        """,
        (now, order["id"]),
    )

    # Deduct stock
    for row in items:
        conn.execute(
            "UPDATE products SET stock = MAX(0, stock - ?) WHERE id = ?",
            (int(row["quantity"]), int(row["product_id"])),
        )

    return True, "Pembayaran terverifikasi & sama dengan harga database. Pesanan masuk ke Admin Panel.", {
        "order_number": order["order_number"],
        "gateway_ref": gateway_ref,
        "expected_amount": db_expected_amount,
        "paid_amount": paid_val,
        "order_status": "DIKONFIRMASI_PG",
        "payment_status": "PAID",
    }
