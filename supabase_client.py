import json
import os
import urllib.error
import urllib.parse
import urllib.request

SUPABASE_URL = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_ANON_KEY") or ""
SUPABASE_APP_SECRET = os.environ.get("SUPABASE_APP_SECRET") or ""


def is_supabase_enabled() -> bool:
    return bool(SUPABASE_URL and SUPABASE_KEY and SUPABASE_APP_SECRET)


def _request(method: str, path: str, body: dict = None):
    url = f"{SUPABASE_URL}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
    }
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        raise RuntimeError(f"Supabase error {e.code}: {raw}")


def rpc(fn_name: str, params: dict = None):
    payload = {"p_secret": SUPABASE_APP_SECRET}
    if params:
        payload.update(params)
    return _request("POST", f"/rest/v1/rpc/{fn_name}", payload)


def get_active_products(category: str = "", q: str = "") -> tuple:
    rows = _request("GET", "/rest/v1/products?is_active=eq.1&order=id.asc") or []
    cats = sorted({r["category"] for r in rows})
    filtered = []
    q_low = (q or "").lower()
    for r in rows:
        if category and category != "Semua" and r["category"] != category:
            continue
        if q_low and q_low not in r["name"].lower() and q_low not in r["description"].lower():
            continue
        filtered.append(r)
    return filtered, ["Semua"] + cats
