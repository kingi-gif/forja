#!/usr/bin/env python3
"""Pruebas de pagos reales (Stripe / Mercado Pago), comisiones y recibos por Gmail."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forja import payments  # noqa: E402
from forja.payments import (  # noqa: E402
    GmailAdapter,
    MercadoPagoAdapter,
    PaymentConfigError,
    PaymentError,
    StripeAdapter,
    gateway_status,
)
from forja.service import ForjaService, ValidationError  # noqa: E402

FIXED_ENV = {
    "STRIPE_SECRET_KEY": "sk_test_forja_SUPER_SECRET_123",
    "STRIPE_WEBHOOK_SECRET": "whsec_forja_webhook_SECRET_456",
    "MERCADOPAGO_ACCESS_TOKEN": "APP_USR-forja-mp-SECRET-789",
    "MERCADOPAGO_WEBHOOK_SECRET": "mp_webhook_SECRET_321",
    "GMAIL_USER": "ventas.forja@gmail.com",
    "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop",
}


def clean_env(**extra: str) -> dict[str, str]:
    base = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("STRIPE_", "MERCADOPAGO_", "MP_ACCESS_TOKEN", "GMAIL_", "FORJA_PUBLIC_URL"))
    }
    base.pop("STRIPE_WEBHOOK_TOLERANCE", None)
    base.update(extra)
    return base


class FakeSMTP:
    sent: list = []
    logins: list = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host = host
        self.port = port

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def login(self, user, password):
        FakeSMTP.logins.append((user, password))

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)
        return {}


class PaymentsModuleTest(unittest.TestCase):
    def test_gateway_status_never_exposes_secrets(self):
        with mock.patch.dict(os.environ, clean_env(), clear=True):
            st = gateway_status()
            self.assertFalse(st["providers"]["stripe"]["configured"])
            self.assertFalse(st["providers"]["mercadopago"]["configured"])
            self.assertFalse(st["email"]["configured"])
            self.assertFalse(st["security"]["secrets_stored_on_disk"])
            self.assertTrue(st["security"]["secrets_exposed_in_api"] is False)
        with mock.patch.dict(os.environ, clean_env(**FIXED_ENV), clear=True):
            st = gateway_status()
            self.assertTrue(st["providers"]["stripe"]["configured"])
            self.assertTrue(st["providers"]["stripe"]["webhook_configured"])
            self.assertTrue(st["providers"]["mercadopago"]["configured"])
            self.assertTrue(st["providers"]["mercadopago"]["webhook_configured"])
            self.assertTrue(st["email"]["configured"])
            blob = json.dumps(st, ensure_ascii=False)
            for secret in FIXED_ENV.values():
                self.assertNotIn(secret, blob)

    def test_stripe_signature_and_mercadopago_api_lookup(self):
        with mock.patch.dict(os.environ, clean_env(**FIXED_ENV), clear=True):
            stripe = StripeAdapter()
            payload = json.dumps({
                "id": "evt_1", "type": "checkout.session.completed",
                "data": {"object": {
                    "id": "cs_1", "payment_status": "paid", "client_reference_id": "FJ-1",
                    "amount_total": 4900, "currency": "mxn", "payment_intent": "pi_1",
                    "metadata": {"reference": "FJ-1"},
                }},
            }).encode()
            ts = str(int(time.time()))
            sig = hmac.new(FIXED_ENV["STRIPE_WEBHOOK_SECRET"].encode(), ts.encode() + b"." + payload, hashlib.sha256).hexdigest()
            event = stripe.verify_webhook(payload, {"Stripe-Signature": f"t={ts},v1={sig}"})
            self.assertEqual(event["status"], "paid")
            self.assertEqual(event["reference"], "FJ-1")
            self.assertEqual(event["amount_cents"], 4900)
            with self.assertRaises(PaymentError):
                stripe.verify_webhook(payload, {"Stripe-Signature": f"t={ts},v1=deadbeef"})
            with self.assertRaises(PaymentError):
                stripe.verify_webhook(payload, {})

            calls = []

            def fake_transport(method, url, *, headers=None, body=None, timeout=20.0):
                calls.append((method, url, headers or {}, body))
                if url.endswith("/v1/payments/999"):
                    return 200, {
                        "id": 999, "status": "approved", "external_reference": "FJ-2",
                        "transaction_amount": 49.0, "currency_id": "MXN",
                        "metadata": {"reference": "FJ-2"},
                    }
                raise AssertionError("URL inesperada: " + url)

            mp = MercadoPagoAdapter(transport=fake_transport)
            mp_payload = json.dumps({"type": "payment", "data": {"id": "999"}}).encode()
            ts = str(int(time.time()))
            manifest = f"id:999;request-id:req-1;ts:{ts};"
            mp_sig = hmac.new(FIXED_ENV["MERCADOPAGO_WEBHOOK_SECRET"].encode(), manifest.encode(), hashlib.sha256).hexdigest()
            mp_event = mp.verify_webhook(
                mp_payload,
                {"x-signature": f"ts={ts},v1={mp_sig}", "x-request-id": "req-1"},
                {},
            )
            self.assertEqual(mp_event["status"], "paid")
            self.assertEqual(mp_event["reference"], "FJ-2")
            self.assertEqual(mp_event["amount_cents"], 4900)
            self.assertNotIn("SECRET", calls[0][1])
            self.assertIn("Bearer", calls[0][2]["Authorization"])
            with self.assertRaises(PaymentError):
                mp.verify_webhook(mp_payload, {"x-signature": f"ts={ts},v1=bad", "x-request-id": "req-1"}, {})

    def test_unconfigured_adapters_raise_config_error(self):
        with mock.patch.dict(os.environ, clean_env(), clear=True):
            with self.assertRaises(PaymentConfigError):
                StripeAdapter().create_checkout(reference="FJ-X", amount_cents=100, title="X")
            with self.assertRaises(PaymentConfigError):
                MercadoPagoAdapter().create_checkout(reference="FJ-X", amount_cents=100, title="X")
            with self.assertRaises(PaymentConfigError):
                GmailAdapter().send_email("a@b.com", "Hola", "Texto")


class PaymentsServiceFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="forja-pay-test-"))
        self.svc = ForjaService(self.tmp / "data")
        FakeSMTP.sent = []
        FakeSMTP.logins = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _sign_stripe(self, payload: bytes, secret: str) -> dict[str, str]:
        ts = str(int(time.time()))
        sig = hmac.new(secret.encode(), ts.encode() + b"." + payload, hashlib.sha256).hexdigest()
        return {"Stripe-Signature": f"t={ts},v1={sig}"}

    def test_stripe_checkout_webhook_commission_gmail_receipt_idempotent(self):
        env = clean_env(**FIXED_ENV)
        with mock.patch.dict(os.environ, env, clear=True):
            transport_calls = []

            def fake_transport(method, url, *, headers=None, body=None, timeout=20.0):
                transport_calls.append({"method": method, "url": url, "headers": headers or {}, "body": body})
                if url.endswith("/v1/checkout/sessions"):
                    return 200, {"id": "cs_test_forja", "url": "https://checkout.stripe.com/c/pay/cs_test_forja", "status": "open"}
                raise AssertionError("URL inesperada: " + url)

            with mock.patch.object(payments, "_http_json", side_effect=fake_transport), \
                    mock.patch("forja.payments.smtplib.SMTP_SSL", FakeSMTP):
                acc = self.svc.account_register({
                    "email": "comprador@gmail.com", "name": "Comprador",
                    "password": "clave123", "password_confirm": "clave123",
                })
                token = acc["account"]["token"]
                status = self.svc.payments_status()
                self.assertTrue(status["providers"]["stripe"]["configured"])
                self.assertEqual(status["commission"]["base_pct"], 5.0)

                checkout = self.svc.create_payment_checkout({
                    "token": token, "app_slug": "cronos", "provider": "stripe",
                })
                ref = checkout["reference"]
                amount = checkout["order"]["amount_cents"]
                fee = checkout["order"]["fee_cents"]
                payout = checkout["order"]["payout_cents"]
                self.assertEqual(amount, 4900)
                self.assertGreater(fee, 0)
                self.assertEqual(fee + payout, amount)
                self.assertEqual(checkout["order"]["status"], "pending")
                self.assertEqual(checkout["checkout_url"], "https://checkout.stripe.com/c/pay/cs_test_forja")
                self.assertNotIn(FIXED_ENV["STRIPE_SECRET_KEY"], json.dumps(checkout))
                self.assertEqual(len(transport_calls), 1)
                self.assertEqual(transport_calls[0]["url"], "https://api.stripe.com/v1/checkout/sessions")
                self.assertIn(FIXED_ENV["STRIPE_SECRET_KEY"], transport_calls[0]["headers"]["Authorization"])
                self.assertNotIn(FIXED_ENV["STRIPE_SECRET_KEY"], transport_calls[0]["url"])
                self.assertIn(b"client_reference_id=", transport_calls[0]["body"])

                payload = json.dumps({
                    "id": "evt_paid_1",
                    "type": "checkout.session.completed",
                    "data": {"object": {
                        "id": "cs_test_forja", "payment_status": "paid",
                        "client_reference_id": ref, "amount_total": amount,
                        "currency": "mxn", "payment_intent": "pi_test_1",
                        "metadata": {"reference": ref},
                    }},
                }).encode()
                headers = self._sign_stripe(payload, FIXED_ENV["STRIPE_WEBHOOK_SECRET"])
                result = self.svc.handle_payment_webhook("stripe", payload, headers=headers, query={})
                self.assertTrue(result["ok"])
                self.assertEqual(result["status"], "paid")
                self.assertEqual(result["purchase"]["amount_cents"], amount)
                self.assertEqual(result["purchase"]["fee_cents"], fee)
                self.assertEqual(result["purchase"]["payout_cents"], payout)
                self.assertEqual(result["purchase"]["provider"], "stripe")
                self.assertTrue(result["purchase"]["license_key"].startswith("FORJA-CRONOS-"))
                self.assertTrue(result["email_queued"]["sent"])
                self.assertEqual(result["email_queued"]["provider"], "gmail")
                self.assertEqual(len(FakeSMTP.sent), 1)
                self.assertIn("Pago confirmado con Stripe", str(FakeSMTP.sent[0].get_body(preferencelist=("plain",)).get_content()))
                self.assertIn("comprador@gmail.com", str(FakeSMTP.sent[0]["To"]))
                self.assertIn(FIXED_ENV["GMAIL_USER"], str(FakeSMTP.sent[0]["From"]))

                acct = self.svc.account_me(token)
                self.assertTrue(any(x["app_slug"] == "cronos" and x["kind"] == "owned" for x in acct["library"]))
                self.assertEqual(acct["outbox"][0]["provider"], "gmail")
                self.assertEqual(acct["outbox"][0]["sent"], 1)
                order_status = self.svc.payment_order_status(token, ref)
                self.assertEqual(order_status["order"]["status"], "paid")
                self.assertEqual(order_status["purchase"]["receipt"]["provider"], "stripe")
                self.assertEqual(self.svc.get_app("cronos")["sales_count"], 1)

                # Webhook repetido: idempotente, sin duplicar compra ni correo.
                dup = self.svc.handle_payment_webhook("stripe", payload, headers=headers, query={})
                self.assertTrue(dup.get("duplicate"))
                self.assertEqual(len(FakeSMTP.sent), 1)
                acct2 = self.svc.account_me(token)
                self.assertEqual(len(acct2["purchases"]), 1)
                self.assertEqual(len(acct2["outbox"]), 1)

                # Ninguna clave quedó en disco (DB/WAL/logs/cualquier archivo del proyecto de datos).
                for path in self.tmp.rglob("*"):
                    if path.is_file():
                        blob = path.read_bytes()
                        for secret in (FIXED_ENV["STRIPE_SECRET_KEY"], FIXED_ENV["STRIPE_WEBHOOK_SECRET"],
                                       FIXED_ENV["GMAIL_APP_PASSWORD"]):
                            self.assertNotIn(secret.encode(), blob, f"clave filtrada en {path}")

    def test_mercadopago_flow_without_gmail_queues_receipt(self):
        env = clean_env(
            MERCADOPAGO_ACCESS_TOKEN=FIXED_ENV["MERCADOPAGO_ACCESS_TOKEN"],
            MERCADOPAGO_WEBHOOK_SECRET=FIXED_ENV["MERCADOPAGO_WEBHOOK_SECRET"],
        )
        with mock.patch.dict(os.environ, env, clear=True):
            calls = []

            def fake_transport(method, url, *, headers=None, body=None, timeout=20.0):
                calls.append((method, url, headers or {}, body))
                if url.endswith("/checkout/preferences"):
                    return 200, {
                        "id": "pref_forja_1",
                        "init_point": "https://www.mercadopago.com.mx/checkout/v1/redirect?pref_id=pref_forja_1",
                    }
                if url.endswith("/v1/payments/12345"):
                    return 200, {
                        "id": 12345, "status": "approved", "external_reference": ref,
                        "transaction_amount": 30.0, "currency_id": "MXN",
                        "metadata": {"reference": ref},
                    }
                raise AssertionError("URL inesperada: " + url)

            with mock.patch.object(payments, "_http_json", side_effect=fake_transport):
                acc = self.svc.account_register({
                    "email": "mp@gmail.com", "name": "MP", "password": "clave123",
                    "password_confirm": "clave123",
                })
                token = acc["account"]["token"]
                # Compra del módulo de IA de Brawlhalla Coach por Mercado Pago.
                checkout = self.svc.create_payment_checkout({
                    "token": token, "app_slug": "brawlhalla-coach",
                    "provider": "mercadopago", "kind": "addon", "addon_key": "ai",
                })
                ref = checkout["reference"]
                self.assertEqual(checkout["order"]["amount_cents"], 3000)
                self.assertEqual(checkout["order"]["kind"], "addon")
                self.assertIn("pref_id=pref_forja_1", checkout["checkout_url"])
                self.assertNotIn(FIXED_ENV["MERCADOPAGO_ACCESS_TOKEN"], checkout["checkout_url"])
                self.assertEqual(calls[0][0], "POST")
                self.assertNotIn("SECRET", calls[0][1])
                self.assertIn("Bearer", calls[0][2]["Authorization"])

                payload = json.dumps({"type": "payment", "data": {"id": "12345"}}).encode()
                ts = str(int(time.time()))
                manifest = f"id:12345;request-id:req-mp-1;ts:{ts};"
                sig = hmac.new(FIXED_ENV["MERCADOPAGO_WEBHOOK_SECRET"].encode(), manifest.encode(), hashlib.sha256).hexdigest()
                result = self.svc.handle_payment_webhook(
                    "mercadopago", payload,
                    headers={"x-signature": f"ts={ts},v1={sig}", "x-request-id": "req-mp-1"},
                    query={},
                )
                self.assertEqual(result["status"], "paid")
                self.assertEqual(result["addon"]["name"], "Análisis con IA")
                self.assertTrue(result["purchase"]["license_key"].startswith("BHIA-"))
                self.assertFalse(result["email_queued"]["sent"])
                self.assertEqual(result["email_queued"]["provider"], "local-demo")
                acct = self.svc.account_me(token)
                self.assertEqual(len(acct["addons"]), 1)
                self.assertEqual(acct["outbox"][0]["sent"], 0)

    def test_webhook_amount_mismatch_does_not_deliver(self):
        env = clean_env(**FIXED_ENV)
        with mock.patch.dict(os.environ, env, clear=True):
            def fake_transport(method, url, *, headers=None, body=None, timeout=20.0):
                return 200, {"id": "cs_bad", "url": "https://checkout.stripe.com/c/pay/cs_bad", "status": "open"}

            with mock.patch.object(payments, "_http_json", side_effect=fake_transport):
                acc = self.svc.account_register({
                    "email": "listo@gmail.com", "name": "Listo", "password": "clave123",
                    "password_confirm": "clave123",
                })
                token = acc["account"]["token"]
                checkout = self.svc.create_payment_checkout({
                    "token": token, "app_slug": "kineta", "provider": "stripe",
                })
                ref = checkout["reference"]
                payload = json.dumps({
                    "id": "evt_bad_amount", "type": "checkout.session.completed",
                    "data": {"object": {
                        "id": "cs_bad", "payment_status": "paid", "client_reference_id": ref,
                        "amount_total": 1, "currency": "mxn", "payment_intent": "pi_bad",
                    }},
                }).encode()
                headers = self._sign_stripe(payload, FIXED_ENV["STRIPE_WEBHOOK_SECRET"])
                with self.assertRaises(ValidationError):
                    self.svc.handle_payment_webhook("stripe", payload, headers=headers, query={})
                self.assertEqual(self.svc.payment_order_status(token, ref)["order"]["status"], "pending")
                self.assertEqual(len(self.svc.account_me(token)["purchases"]), 0)

    def test_direct_purchase_sends_gmail_receipt_when_configured(self):
        env = clean_env(GMAIL_USER=FIXED_ENV["GMAIL_USER"], GMAIL_APP_PASSWORD=FIXED_ENV["GMAIL_APP_PASSWORD"])
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("forja.payments.smtplib.SMTP_SSL", FakeSMTP):
            acc = self.svc.account_register({
                "email": "directo@gmail.com", "name": "Directo", "password": "clave123",
                "password_confirm": "clave123",
            })
            res = self.svc.purchase_app({"token": acc["account"]["token"], "app_slug": "kanban-ideas"})
            self.assertTrue(res["email_queued"]["sent"])
            self.assertEqual(res["email_queued"]["provider"], "gmail")
            self.assertEqual(len(FakeSMTP.sent), 1)
            self.assertEqual(res["outbox"][0]["provider"], "gmail")
            self.assertEqual(res["outbox"][0]["sent"], 1)


if __name__ == "__main__":
    unittest.main()
