import http.cookiejar
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)

# Use isolated temp DB for tests
TEST_DB_FD, TEST_DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(TEST_DB_FD)
os.environ["BANDENG_DB_PATH"] = TEST_DB_PATH

import app as app_module
import db as db_module


class BandengStoreE2ETest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db_module.init_db(TEST_DB_PATH)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app_module.BandengHandler)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)

    def _new_client(self):
        cj = http.cookiejar.CookieJar()
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    def _req(self, opener, method, path, body=None):
        url = self.base_url + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with opener.open(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_full_customer_pg_admin_flow(self):
        client = self._new_client()

        # 1. Storefront & health check
        with urllib.request.urlopen(self.base_url + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn("085780137039", html)

        status, health = self._req(client, "GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["complaint_whatsapp"], "085780137039")

        # 2. Register customer -> gets yymmddxxx member code
        status, reg = self._req(
            client,
            "POST",
            "/api/auth/register",
            {
                "full_name": "Budi Santoso",
                "password": "password123",
                "address": "Jl. Bandeng No. 12, Semarang",
                "email": "budi@example.com",
                "whatsapp": "081234567890",
            },
        )
        self.assertEqual(status, 201)
        member_code = reg["customer"]["member_code"]
        self.assertRegex(member_code, r"^\d{6}[A-Z0-9]{3}$")

        # 3. Verify login with all 3 identifiers: email, whatsapp, member_code
        for ident in ["budi@example.com", "081234567890", "6281234567890", member_code, member_code.lower()]:
            c = self._new_client()
            st, login_res = self._req(
                c,
                "POST",
                "/api/auth/login",
                {"identifier": ident, "password": "password123"},
            )
            self.assertEqual(st, 200, f"Login failed for identifier={ident}")
            self.assertEqual(login_res["customer"]["member_code"], member_code)

        # 4. Get products from DB
        st, cat = self._req(client, "GET", "/api/products")
        self.assertEqual(st, 200)
        prod = cat["products"][0]  # price = 48000
        expected_subtotal = prod["price"] * 2
        expected_shipping = 0 if expected_subtotal >= 150000 else 15000
        expected_total = expected_subtotal + expected_shipping

        # 5. Tampered client_total must be rejected by DB price verification
        st, bad_order = self._req(
            client,
            "POST",
            "/api/orders",
            {
                "items": [{"product_id": prod["id"], "quantity": 2}],
                "client_total": 1000,
                "payment_channel": "QRIS",
            },
        )
        self.assertEqual(st, 400)

        # 6. Valid order creation
        st, order_res = self._req(
            client,
            "POST",
            "/api/orders",
            {
                "items": [{"product_id": prod["id"], "quantity": 2}],
                "client_total": expected_total,
                "payment_channel": "QRIS",
                "notes": "Sambal ekstra",
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(order_res["order"]["total_amount"], expected_total)
        gateway_ref = order_res["payment_gateway"]["gateway_ref"]

        # 7. Payment Gateway rejects mismatched paid_amount
        st, pg_bad = self._req(
            client,
            "POST",
            "/api/payment/gateway/callback",
            {"gateway_ref": gateway_ref, "paid_amount": expected_total - 5000, "payment_status": "PAID"},
        )
        self.assertEqual(st, 400)
        self.assertFalse(pg_bad["ok"])

        # 8. Payment Gateway accepts exact DB amount and confirms into Admin Panel
        st, pg_ok = self._req(
            client,
            "POST",
            "/api/payment/gateway/callback",
            {"gateway_ref": gateway_ref, "paid_amount": expected_total, "payment_status": "PAID"},
        )
        self.assertEqual(st, 200)
        self.assertTrue(pg_ok["ok"])
        self.assertEqual(pg_ok["detail"]["order_status"], "DIKONFIRMASI_PG")

        # 9. Admin Panel sees the confirmed order and can process it
        admin = self._new_client()
        st, adm_login = self._req(
            admin, "POST", "/api/admin/login", {"username": "admin", "password": "admin123"}
        )
        self.assertEqual(st, 200)

        st, adm_orders = self._req(admin, "GET", "/api/admin/orders")
        self.assertEqual(st, 200)
        self.assertEqual(len(adm_orders["orders"]), 1)
        order_obj = adm_orders["orders"][0]
        self.assertEqual(order_obj["payment_status"], "PAID")
        self.assertEqual(order_obj["order_status"], "DIKONFIRMASI_PG")
        self.assertEqual(order_obj["member_code"], member_code)

        st, adm_confirm = self._req(
            admin,
            "POST",
            "/api/admin/orders/confirm",
            {
                "order_id": order_obj["id"],
                "order_status": "DIPROSES_ADMIN",
                "admin_note": "Sedang dipacking vakum",
            },
        )
        self.assertEqual(st, 200)

        st, adm_customers = self._req(admin, "GET", "/api/admin/customers")
        self.assertEqual(st, 200)
        self.assertEqual(len(adm_customers["customers"]), 1)
        self.assertEqual(adm_customers["customers"][0]["member_code"], member_code)


if __name__ == "__main__":
    unittest.main(verbosity=2)
