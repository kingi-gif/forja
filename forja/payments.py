"""Pasarelas reales de pago de Forja (Stripe y Mercado Pago) y recibos por Gmail.

Reglas de seguridad:
- Las claves se leen ÚNICAMENTE de variables de entorno en el momento de usarse.
- Nunca se guardan en disco, en la base de datos, en el catálogo ni en los logs.
- Las respuestas de estado solo indican si una variable está configurada; jamás su valor.
- Los webhooks se validan con firma (si hay secreto) y/o consultando la API autenticada.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import smtplib
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from typing import Any, Callable

STRIPE_API = "https://api.stripe.com/v1"
MERCADOPAGO_API = "https://api.mercadopago.com"
DEFAULT_PUBLIC_URL = "http://127.0.0.1:8796"

ENV_NAMES: dict[str, dict[str, Any]] = {
    "stripe": {
        "required": ["STRIPE_SECRET_KEY"],
        "webhook": ["STRIPE_WEBHOOK_SECRET"],
        "optional": ["STRIPE_CURRENCY", "STRIPE_SUCCESS_URL", "STRIPE_CANCEL_URL", "STRIPE_WEBHOOK_TOLERANCE"],
    },
    "mercadopago": {
        "required": ["MERCADOPAGO_ACCESS_TOKEN"],
        "webhook": ["MERCADOPAGO_WEBHOOK_SECRET"],
        "optional": ["MP_ACCESS_TOKEN", "MERCADOPAGO_SANDBOX", "FORJA_PUBLIC_URL"],
    },
    "gmail": {
        "required": ["GMAIL_USER", "GMAIL_APP_PASSWORD"],
        "optional": ["GMAIL_FROM", "GMAIL_SMTP_HOST", "GMAIL_SMTP_PORT", "GMAIL_SMTP_SSL"],
    },
}


class PaymentError(RuntimeError):
    """Fallo controlado de una pasarela o del correo de recibos."""


class PaymentConfigError(PaymentError):
    """Falta configurar una variable de entorno necesaria."""


def _clean_env(name: str) -> str:
    return str(os.environ.get(name) or "").strip()


def _truthy(value: str) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "si", "sí", "on")


def _public_url() -> str:
    return (_clean_env("FORJA_PUBLIC_URL") or DEFAULT_PUBLIC_URL).rstrip("/")


def _http_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 20.0,
) -> tuple[int, dict[str, Any]]:
    """Cliente HTTP mínimo con stdlib. Nunca incluye claves en los mensajes de error."""
    req = urllib.request.Request(url, data=body, headers=dict(headers or {}), method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read() or b"{}"
            status = int(getattr(resp, "status", 200) or 200)
    except urllib.error.HTTPError as exc:
        status = int(getattr(exc, "code", 0) or 0)
        detail = ""
        try:
            payload = json.loads((exc.read() or b"{}").decode("utf-8", "replace"))
            err = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("code") or "")[:220]
            elif isinstance(payload, dict):
                detail = str(payload.get("message") or "")[:220]
        except Exception:
            detail = ""
        raise PaymentError(f"La pasarela rechazó la solicitud (HTTP {status}). {detail}".strip()) from None
    except urllib.error.URLError:
        raise PaymentError("No se pudo conectar con la pasarela de pago.") from None
    except TimeoutError:
        raise PaymentError("La pasarela de pago tardó demasiado en responder.") from None
    try:
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return status, data


def _payload_bytes(payload: bytes | str) -> bytes:
    return payload if isinstance(payload, bytes) else str(payload or "").encode("utf-8")


def _normal_headers(headers: Any) -> dict[str, str]:
    if not headers:
        return {}
    try:
        items = headers.items()
    except AttributeError:
        items = []
    return {str(k).lower(): str(v) for k, v in items}


class StripeAdapter:
    """Checkout Sessions de Stripe con secreto únicamente en variables de entorno."""

    provider = "stripe"

    def __init__(
        self,
        *,
        secret_key: str | None = None,
        webhook_secret: str | None = None,
        transport: Callable[..., tuple[int, dict[str, Any]]] | None = None,
    ):
        self._secret_key = (secret_key if secret_key is not None else _clean_env("STRIPE_SECRET_KEY")).strip()
        self._webhook_secret = (webhook_secret if webhook_secret is not None else _clean_env("STRIPE_WEBHOOK_SECRET")).strip()
        self._transport = transport or _http_json

    @property
    def configured(self) -> bool:
        return bool(self._secret_key)

    @property
    def webhook_configured(self) -> bool:
        return bool(self._webhook_secret)

    def create_checkout(
        self,
        *,
        reference: str,
        amount_cents: int,
        title: str,
        customer_email: str = "",
        description: str = "",
        currency: str = "MXN",
        metadata: dict[str, Any] | None = None,
        success_url: str | None = None,
        cancel_url: str | None = None,
    ) -> dict[str, Any]:
        if not self.configured:
            raise PaymentConfigError("Stripe no está configurado. Define STRIPE_SECRET_KEY en el entorno.")
        amount = int(amount_cents)
        if amount <= 0:
            raise PaymentError("El monto de Stripe debe ser mayor que cero.")
        base = _public_url()
        success = success_url or _clean_env("STRIPE_SUCCESS_URL") or f"{base}/?pago=exito&referencia={urllib.parse.quote(reference)}"
        cancel = cancel_url or _clean_env("STRIPE_CANCEL_URL") or f"{base}/?pago=cancelado&referencia={urllib.parse.quote(reference)}"
        curr = (currency or _clean_env("STRIPE_CURRENCY") or "mxn").lower()
        fields: list[tuple[str, str]] = [
            ("mode", "payment"),
            ("success_url", success),
            ("cancel_url", cancel),
            ("client_reference_id", reference),
            ("line_items[0][price_data][currency]", curr),
            ("line_items[0][price_data][product_data][name]", title[:240]),
            ("line_items[0][price_data][unit_amount]", str(amount)),
            ("line_items[0][quantity]", "1"),
            ("metadata[reference]", reference),
            ("payment_intent_data[metadata][reference]", reference),
        ]
        if description:
            fields.append(("line_items[0][price_data][product_data][description]", description[:400]))
        if customer_email:
            fields.append(("customer_email", customer_email))
        for key, value in (metadata or {}).items():
            if key and value not in (None, ""):
                fields.append((f"metadata[{str(key)[:40]}]", str(value)[:200]))
        body = urllib.parse.urlencode(fields).encode("utf-8")
        _status, data = self._transport(
            "POST",
            f"{STRIPE_API}/checkout/sessions",
            headers={
                "Authorization": f"Bearer {self._secret_key}",
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "Idempotency-Key": f"forja-{reference}",
            },
            body=body,
        )
        session_id = str(data.get("id") or "")
        checkout_url = str(data.get("url") or "")
        if not session_id or not checkout_url:
            raise PaymentError("Stripe no devolvió una sesión de pago válida.")
        return {
            "provider": self.provider,
            "session_id": session_id,
            "checkout_url": checkout_url,
            "status": str(data.get("status") or "open"),
        }

    def _verify_signature(self, payload: bytes, headers: dict[str, str]) -> None:
        if not self._webhook_secret:
            raise PaymentConfigError("Falta STRIPE_WEBHOOK_SECRET para verificar el webhook de Stripe.")
        sig_header = headers.get("stripe-signature", "")
        timestamp = ""
        signatures: list[str] = []
        for part in sig_header.split(","):
            piece = part.strip()
            if "=" not in piece:
                continue
            key, value = piece.split("=", 1)
            if key == "t":
                timestamp = value.strip()
            elif key == "v1":
                signatures.append(value.strip())
        if not timestamp or not signatures:
            raise PaymentError("Firma de webhook de Stripe ausente o inválida.")
        try:
            ts_int = int(timestamp)
        except ValueError:
            raise PaymentError("Firma de webhook de Stripe inválida.") from None
        try:
            tolerance = int(_clean_env("STRIPE_WEBHOOK_TOLERANCE") or "300")
        except ValueError:
            tolerance = 300
        if tolerance > 0 and abs(int(time.time()) - ts_int) > tolerance:
            raise PaymentError("Firma de webhook de Stripe expirada.")
        signed = f"{timestamp}.".encode("utf-8") + payload
        expected = hmac.new(self._webhook_secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
        if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
            raise PaymentError("Firma de webhook de Stripe inválida.")

    def verify_webhook(
        self,
        payload: bytes | str,
        headers: Any = None,
        query: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        raw = _payload_bytes(payload)
        hdrs = _normal_headers(headers)
        self._verify_signature(raw, hdrs)
        try:
            event = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            raise PaymentError("Webhook de Stripe con JSON inválido.") from None
        if not isinstance(event, dict):
            raise PaymentError("Webhook de Stripe con formato inválido.")
        event_type = str(event.get("type") or "")
        obj = (event.get("data") or {}).get("object") if isinstance(event.get("data"), dict) else {}
        if not isinstance(obj, dict):
            obj = {}
        metadata = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else {}
        reference = str(obj.get("client_reference_id") or metadata.get("reference") or metadata.get("reference_id") or "")
        payment_id = str(obj.get("payment_intent") or obj.get("id") or "")
        amount = obj.get("amount_total") if obj.get("amount_total") is not None else obj.get("amount_received")
        currency = str(obj.get("currency") or "").upper()
        status = "ignored"
        if event_type in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            payment_status = str(obj.get("payment_status") or "")
            if event_type == "checkout.session.async_payment_succeeded" or payment_status in ("paid", "no_payment_required"):
                status = "paid"
            elif payment_status == "unpaid":
                status = "pending"
        elif event_type == "payment_intent.succeeded":
            status = "paid"
        elif event_type in ("payment_intent.payment_failed", "checkout.session.expired"):
            status = "failed"
        elif event_type in ("charge.refunded", "charge.dispute.created"):
            status = "refunded"
        event_id = str(event.get("id") or "")
        if not event_id:
            event_id = f"stripe-{payment_id or reference}-{event_type or 'event'}"
        return {
            "provider": self.provider,
            "event_id": event_id,
            "type": event_type,
            "status": status,
            "reference": reference,
            "payment_id": payment_id,
            "amount_cents": int(amount) if isinstance(amount, (int, float)) or (isinstance(amount, str) and amount.isdigit()) else None,
            "currency": currency,
        }


class MercadoPagoAdapter:
    """Checkout Pro (preferencias) de Mercado Pago, solo con token en el entorno."""

    provider = "mercadopago"

    def __init__(
        self,
        *,
        access_token: str | None = None,
        webhook_secret: str | None = None,
        transport: Callable[..., tuple[int, dict[str, Any]]] | None = None,
    ):
        if access_token is None:
            access_token = _clean_env("MERCADOPAGO_ACCESS_TOKEN") or _clean_env("MP_ACCESS_TOKEN")
        self._access_token = str(access_token or "").strip()
        self._webhook_secret = (
            webhook_secret if webhook_secret is not None else _clean_env("MERCADOPAGO_WEBHOOK_SECRET")
        ).strip()
        self._transport = transport or _http_json
        self._sandbox = _truthy(_clean_env("MERCADOPAGO_SANDBOX"))

    @property
    def configured(self) -> bool:
        return bool(self._access_token)

    @property
    def webhook_configured(self) -> bool:
        return bool(self._webhook_secret)

    def create_checkout(
        self,
        *,
        reference: str,
        amount_cents: int,
        title: str,
        customer_email: str = "",
        description: str = "",
        currency: str = "MXN",
        metadata: dict[str, Any] | None = None,
        success_url: str | None = None,
        cancel_url: str | None = None,
    ) -> dict[str, Any]:
        if not self.configured:
            raise PaymentConfigError(
                "Mercado Pago no está configurado. Define MERCADOPAGO_ACCESS_TOKEN en el entorno."
            )
        amount = int(amount_cents)
        if amount <= 0:
            raise PaymentError("El monto de Mercado Pago debe ser mayor que cero.")
        base = _public_url()
        success = success_url or f"{base}/?pago=exito&referencia={urllib.parse.quote(reference)}"
        cancel = cancel_url or f"{base}/?pago=cancelado&referencia={urllib.parse.quote(reference)}"
        payload: dict[str, Any] = {
            "items": [{
                "title": title[:240],
                "description": description[:400] or title[:240],
                "quantity": 1,
                "currency_id": (currency or "MXN").upper(),
                "unit_price": round(amount / 100.0, 2),
            }],
            "external_reference": reference,
            "statement_descriptor": "FORJA",
            "notification_url": f"{base}/api/payments/webhook/mercadopago",
            "back_urls": {"success": success, "failure": cancel, "pending": cancel},
            "auto_return": "approved",
        }
        if customer_email:
            payload["payer"] = {"email": customer_email}
        meta = {"reference": reference}
        for key, value in (metadata or {}).items():
            if key and value not in (None, ""):
                meta[str(key)[:40]] = str(value)[:200]
        payload["metadata"] = meta
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        _status, data = self._transport(
            "POST",
            f"{MERCADOPAGO_API}/checkout/preferences",
            headers={
                "Authorization": f"Bearer {self._access_token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-Idempotency-Key": f"forja-{reference}",
            },
            body=body,
        )
        preference_id = str(data.get("id") or "")
        init_point = str(data.get("sandbox_init_point") if self._sandbox else data.get("init_point") or "")
        if not preference_id or not init_point:
            raise PaymentError("Mercado Pago no devolvió una preferencia de pago válida.")
        return {
            "provider": self.provider,
            "preference_id": preference_id,
            "checkout_url": init_point,
            "status": "open",
        }

    def _verify_signature(self, payload: bytes, headers: dict[str, str], query: dict[str, Any], data_id: str) -> None:
        if not self._webhook_secret:
            return
        sig_header = headers.get("x-signature", "")
        request_id = headers.get("x-request-id", "")
        timestamp = ""
        signature = ""
        for part in sig_header.split(","):
            piece = part.strip()
            if "=" not in piece:
                continue
            key, value = piece.split("=", 1)
            if key.strip() == "ts":
                timestamp = value.strip()
            elif key.strip() == "v1":
                signature = value.strip()
        if not timestamp or not signature:
            raise PaymentError("Firma de webhook de Mercado Pago ausente o inválida.")
        if not data_id:
            raise PaymentError("Webhook de Mercado Pago sin identificador de pago.")
        if not request_id:
            query_request = str(query.get("x-request-id") or query.get("request-id") or "")
            request_id = query_request
        manifest_id = str(data_id).lower() if not str(data_id).isdigit() else str(data_id)
        manifest = f"id:{manifest_id};request-id:{request_id};ts:{timestamp};"
        expected = hmac.new(self._webhook_secret.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise PaymentError("Firma de webhook de Mercado Pago inválida.")

    def verify_webhook(
        self,
        payload: bytes | str,
        headers: Any = None,
        query: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        raw = _payload_bytes(payload)
        hdrs = _normal_headers(headers)
        query = query or {}
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            raise PaymentError("Webhook de Mercado Pago con JSON inválido.") from None
        if not isinstance(body, dict):
            raise PaymentError("Webhook de Mercado Pago con formato inválido.")
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        data_id = str(
            data.get("id")
            or query.get("data.id")
            or query.get("id")
            or body.get("id")
            or ""
        ).strip()
        topic = str(body.get("type") or body.get("topic") or query.get("type") or query.get("topic") or "").lower()
        if self._webhook_secret:
            self._verify_signature(raw, hdrs, query, data_id)
        elif not self.configured:
            raise PaymentConfigError(
                "Mercado Pago no está configurado. Define MERCADOPAGO_ACCESS_TOKEN o MERCADOPAGO_WEBHOOK_SECRET."
            )
        if not topic:
            topic = "payment" if data_id else ""
        if topic not in ("payment", "merchant_order"):
            return {
                "provider": self.provider,
                "event_id": str(body.get("id") or hdrs.get("x-request-id") or f"mp-{data_id}"),
                "type": topic,
                "status": "ignored",
                "reference": "",
                "payment_id": data_id,
                "amount_cents": None,
                "currency": "",
            }
        if topic == "merchant_order":
            # Para merchant_order se consulta el pago incluido en la orden; por seguridad solo pagos directos.
            return {
                "provider": self.provider,
                "event_id": str(body.get("id") or hdrs.get("x-request-id") or f"mp-order-{data_id}"),
                "type": topic,
                "status": "ignored",
                "reference": "",
                "payment_id": "",
                "amount_cents": None,
                "currency": "",
            }
        if not data_id:
            raise PaymentError("Webhook de Mercado Pago sin data.id.")
        if not self.configured:
            raise PaymentConfigError(
                "Mercado Pago no está configurado. Define MERCADOPAGO_ACCESS_TOKEN para confirmar el pago."
            )
        _status, payment = self._transport(
            "GET",
            f"{MERCADOPAGO_API}/v1/payments/{urllib.parse.quote(data_id, safe='')}",
            headers={"Authorization": f"Bearer {self._access_token}", "Accept": "application/json"},
            body=None,
        )
        if not payment:
            raise PaymentError("Mercado Pago no devolvió el pago a confirmar.")
        mp_status = str(payment.get("status") or "").lower()
        if mp_status == "approved":
            status = "paid"
        elif mp_status in ("pending", "in_process", "authorized", "in_mediation"):
            status = "pending"
        elif mp_status in ("rejected", "cancelled"):
            status = "failed"
        elif mp_status in ("refunded", "charged_back"):
            status = "refunded"
        else:
            status = "ignored"
        payment_meta = payment.get("metadata") if isinstance(payment.get("metadata"), dict) else {}
        reference = str(payment.get("external_reference") or payment_meta.get("reference") or "")
        transaction_amount = payment.get("transaction_amount")
        amount_cents: int | None = None
        try:
            if transaction_amount is not None:
                amount_cents = int(round(float(transaction_amount) * 100))
        except (TypeError, ValueError):
            amount_cents = None
        payment_id = str(payment.get("id") or data_id)
        return {
            "provider": self.provider,
            "event_id": f"mp-{payment_id}-{mp_status or 'unknown'}",
            "type": "payment",
            "status": status,
            "reference": reference,
            "payment_id": payment_id,
            "amount_cents": amount_cents,
            "currency": str(payment.get("currency_id") or "").upper(),
        }


class GmailAdapter:
    """Envío de recibos por Gmail SMTP usando usuario y contraseña de aplicación del entorno."""

    provider = "gmail"

    def __init__(
        self,
        *,
        user: str | None = None,
        app_password: str | None = None,
    ):
        self._user = (user if user is not None else _clean_env("GMAIL_USER")).strip()
        self._app_password = (app_password if app_password is not None else _clean_env("GMAIL_APP_PASSWORD")).strip()

    @property
    def configured(self) -> bool:
        return bool(self._user and self._app_password)

    def send_email(self, to_email: str, subject: str, body: str, html_body: str | None = None) -> dict[str, Any]:
        if not self.configured:
            raise PaymentConfigError("Gmail no está configurado. Define GMAIL_USER y GMAIL_APP_PASSWORD en el entorno.")
        recipient = str(to_email or "").strip()
        if not recipient or "@" not in recipient:
            raise PaymentError("Correo de destino inválido.")
        host = _clean_env("GMAIL_SMTP_HOST") or "smtp.gmail.com"
        try:
            port = int(_clean_env("GMAIL_SMTP_PORT") or "465")
        except ValueError:
            port = 465
        use_ssl = _clean_env("GMAIL_SMTP_SSL")
        use_ssl_bool = True if not use_ssl else _truthy(use_ssl)
        sender = _clean_env("GMAIL_FROM") or self._user
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = recipient
        msg["Subject"] = str(subject or "Forja")
        msg.set_content(str(body or ""))
        if html_body:
            msg.add_alternative(str(html_body), subtype="html")
        context = ssl.create_default_context()
        try:
            if use_ssl_bool:
                with smtplib.SMTP_SSL(host, port, timeout=20, context=context) as smtp:
                    smtp.login(self._user, self._app_password)
                    smtp.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=20) as smtp:
                    smtp.ehlo()
                    smtp.starttls(context=context)
                    smtp.ehlo()
                    smtp.login(self._user, self._app_password)
                    smtp.send_message(msg)
        except Exception as exc:
            raise PaymentError(f"No se pudo enviar el recibo por Gmail ({type(exc).__name__}).") from None
        return {"ok": True, "sent": True, "provider": self.provider}


def text_to_html(body: str) -> str:
    escaped = html.escape(str(body or "")).replace("\n", "<br>\n")
    return (
        "<!doctype html><html><body style=\"font-family:system-ui,Segoe UI,Arial,sans-serif;"
        "background:#fff7ed;color:#1c1917;padding:24px\">"
        f"<div style=\"max-width:620px;margin:auto;background:#fff;border:1px solid #fed7aa;"
        f"border-radius:14px;padding:24px\">{escaped}</div></body></html>"
    )


def gateway_status() -> dict[str, Any]:
    """Estado público de pasarelas y correo: jamás incluye valores de claves."""
    stripe = StripeAdapter()
    mp = MercadoPagoAdapter()
    gmail = GmailAdapter()
    return {
        "ok": True,
        "providers": {
            "stripe": {
                "configured": stripe.configured,
                "webhook_configured": stripe.webhook_configured,
                "env": list(ENV_NAMES["stripe"]["required"]),
                "webhook_env": list(ENV_NAMES["stripe"]["webhook"]),
                "currency": "MXN",
            },
            "mercadopago": {
                "configured": mp.configured,
                "webhook_configured": mp.webhook_configured,
                "env": list(ENV_NAMES["mercadopago"]["required"]),
                "webhook_env": list(ENV_NAMES["mercadopago"]["webhook"]),
                "currency": "MXN",
            },
        },
        "email": {
            "provider": "gmail",
            "configured": gmail.configured,
            "env": list(ENV_NAMES["gmail"]["required"]),
        },
        "security": {
            "secrets_source": "environment",
            "secrets_stored_on_disk": False,
            "secrets_exposed_in_api": False,
        },
        "note": (
            "Configura las claves solo como variables de entorno. Los recibos se envían por Gmail cuando "
            "GMAIL_USER/GMAIL_APP_PASSWORD están configurados; si no, quedan en la bandeja local de Forja."
        ),
    }
