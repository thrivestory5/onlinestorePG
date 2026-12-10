import hashlib
import hmac
import json
import os
import re
import secrets
import string
import time
from datetime import datetime
from typing import Optional

SECRET_KEY = os.environ.get("BANDENG_SECRET_KEY", "bandeng-nusantara-secret-2026-key").encode("utf-8")
ALPHANUM = string.ascii_uppercase + string.digits


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, salt, hex_dk = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return hmac.compare_digest(dk.hex(), hex_dk)
    except Exception:
        return False


def normalize_whatsapp(phone: str) -> str:
    digits = re.sub(r"\D+", "", phone or "")
    if digits.startswith("62"):
        digits = "0" + digits[2:]
    elif digits.startswith("8"):
        digits = "0" + digits
    return digits


def generate_member_code(conn=None, now: Optional[datetime] = None, exists_fn=None) -> str:
    """Generate unique random member code in format yymmddxxx (3 alphanumeric chars)."""
    dt = now or datetime.now()
    prefix = dt.strftime("%y%m%d")
    for _ in range(50):
        suffix = "".join(secrets.choice(ALPHANUM) for _ in range(3))
        code = f"{prefix}{suffix}"
        if exists_fn is not None:
            exists = exists_fn(code)
        elif conn is not None:
            exists = conn.execute("SELECT 1 FROM customers WHERE member_code = ?", (code,)).fetchone()
        else:
            exists = False
        if not exists:
            return code
    raise RuntimeError("Failed to generate unique member code")


def create_session_token(payload: dict, ttl_seconds: int = 86400 * 7) -> str:
    data = dict(payload)
    data["exp"] = int(time.time()) + ttl_seconds
    raw = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = raw.hex()
    sig = hmac.new(SECRET_KEY, b64.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: str) -> Optional[dict]:
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.split(".", 1)
        expected_sig = hmac.new(SECRET_KEY, b64.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        data = json.loads(bytes.fromhex(b64).decode("utf-8"))
        if data.get("exp", 0) < int(time.time()):
            return None
        return data
    except Exception:
        return None


def find_customer_by_identifier(conn, identifier: str):
    """Find customer by email, whatsapp number, or member_code (yymmddxxx)."""
    ident = (identifier or "").strip()
    if not ident:
        return None

    # 1. Try email (case-insensitive)
    if "@" in ident:
        row = conn.execute(
            "SELECT * FROM customers WHERE LOWER(email) = LOWER(?)",
            (ident,),
        ).fetchone()
        if row:
            return row

    # 2. Try member_code (case-insensitive, ignore spaces/hyphens, e.g. 261210A7K)
    clean_code = re.sub(r"[\s\-]+", "", ident).upper()
    row = conn.execute(
        "SELECT * FROM customers WHERE UPPER(REPLACE(REPLACE(member_code, ' ', ''), '-', '')) = ?",
        (clean_code,),
    ).fetchone()
    if row:
        return row

    # 3. Try whatsapp (normalized 08xxx or raw)
    norm_wa = normalize_whatsapp(ident)
    if norm_wa:
        row = conn.execute(
            "SELECT * FROM customers WHERE whatsapp = ? OR whatsapp = ?",
            (norm_wa, ident),
        ).fetchone()
        if row:
            return row

    return None
