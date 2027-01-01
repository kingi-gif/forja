"""Servidor HTTP local de Forja."""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import APP_ID, APP_NAME, VERSION
from .service import ForjaService, NotFoundError, ValidationError
from .payments import PaymentConfigError, PaymentError
from . import catalog as system_catalog
from . import system_ops

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_PORT = 8796
MAX_BODY = 40 * 1024 * 1024
LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
MIME = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8", ".svg": "image/svg+xml",
    ".png": "image/png", ".ico": "image/x-icon",
}
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; worker-src 'self'; base-uri 'none'; frame-ancestors 'none'",
}


def default_data_dir() -> Path:
    import os
    env = os.environ.get("FORJA_DATA_DIR")
    return Path(env).expanduser() if env else ROOT / "data"


class ForjaServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr: tuple[str, int], service: ForjaService):
        self.service = service
        self.bind_host = addr[0]
        super().__init__(addr, ForjaHandler)

    @property
    def port(self) -> int:
        return int(self.server_address[1])


class ForjaHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = f"{APP_NAME}/{VERSION}"
    sys_version = ""
    server: ForjaServer

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _is_local(self) -> bool:
        return self.client_address[0] in LOCAL

    def _send(self, body: bytes, status: int = 200, *, ctype: str = "application/octet-stream", cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for k, v in HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD" and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(body, status, ctype="application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._json({"ok": False, "error": message}, status)

    def _read_raw_body(self, max_bytes: int | None = None) -> bytes:
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return b""
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValidationError("Content-Length inválido.") from exc
        if length <= 0:
            return b""
        limit = max_bytes if max_bytes is not None else MAX_BODY
        if length > limit:
            self.close_connection = True
            raise ValidationError("El cuerpo es demasiado grande.")
        return self.rfile.read(length)

    def _read_json(self) -> dict[str, Any]:
        raw = self._read_raw_body()
        if not raw:
            return {}
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype and ctype != "application/json":
            raise ValidationError("Se requiere Content-Type application/json.")
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ValidationError("JSON inválido.") from exc
        if not isinstance(data, dict):
            raise ValidationError("El cuerpo debe ser un objeto JSON.")
        return data

    def _serve_static(self, path: str) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        if rel.startswith("static/"):
            rel = rel[len("static/"):]
        if ".." in rel or rel.startswith("/") or "\\" in rel:
            self._error(400, "Ruta inválida.")
            return
        target = (STATIC_DIR / rel).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            target = STATIC_DIR / "index.html"
        if not target.is_file():
            self._error(404, "No encontrado.")
            return
        data = target.read_bytes()
        ctype = MIME.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        cache = "no-store" if target.name in ("index.html", "sw.js", "manifest.json") else "public, max-age=3600"
        self._send(data, ctype=ctype, cache=cache)

    def do_GET(self) -> None:
        self._handle("GET")

    def do_HEAD(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def _handle(self, method: str) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items()}
        svc = self.server.service
        try:
            if path == "/api/health":
                self._json({"ok": True, "app": APP_NAME, "app_id": APP_ID, "version": VERSION})
                return
            is_payment_webhook = bool(re.fullmatch(r"/api/payments/webhook/(stripe|mercadopago)", path))
            if path.startswith("/api/") and method != "GET" and not self._is_local() and not is_payment_webhook:
                self._error(403, "La escritura solo está permitida desde este equipo.")
                return
            if is_payment_webhook and method == "POST":
                raw = self._read_raw_body(max_bytes=2 * 1024 * 1024)
                headers = {str(k).lower(): str(v) for k, v in self.headers.items()}
                self._json(svc.handle_payment_webhook(path.rsplit("/", 1)[-1], raw, headers=headers, query=query))
                return
            if path == "/api/payments/status" and method == "GET":
                self._json(svc.payments_status())
                return
            if path == "/api/payments/checkout" and method == "POST":
                self._json(svc.create_payment_checkout(self._read_json()), 201)
                return
            if path == "/api/payments/order" and method == "GET":
                self._json(svc.payment_order_status(query.get("token") or "", query.get("reference") or ""))
                return
            if path == "/api/meta" and method == "GET":
                self._json({"ok": True, "app": APP_NAME, "version": VERSION, **svc.meta(), **svc.stats(),
                            "environment": system_ops.detect_environment()})
                return
            if path == "/api/apps" and method == "GET":
                self._json(svc.list_apps(query))
                return
            if path == "/api/pack" and method == "GET":
                self._json(svc.get_pack(query.get("slug") or "pack-esencial"))
                return
            if path == "/api/system" and method == "GET":
                refresh = str(query.get("refresh") or "").lower() in ("1", "true", "yes", "si")
                self._json(system_catalog.system_catalog(
                    source=query.get("source") or "local",
                    q=query.get("q") or "",
                    refresh=refresh,
                ))
                return
            if path == "/api/export/catalog" and method == "GET":
                self._json(svc.export_catalog())
                return
            if path == "/api/terms" and method == "GET":
                terms_path = ROOT / "TERMINOS_Y_CONDICIONES.md"
                try:
                    text = terms_path.read_text(encoding="utf-8")
                except OSError:
                    text = "Los términos y condiciones no están disponibles."
                self._json({"ok": True, "text": text})
                return
            if path == "/api/environment" and method == "GET":
                self._json({"ok": True, **system_ops.detect_environment(), **svc.list_system_actions(10)})
                return
            if path == "/api/system/actions" and method == "GET":
                self._json(svc.list_system_actions(int(query.get("limit") or 30)))
                return
            if path == "/api/system/install" and method == "POST":
                data = self._read_json()
                source = str(data.get("source") or "").strip()
                app_id = str(data.get("app_id") or "").strip()
                name = str(data.get("name") or "").strip()
                try:
                    res = system_ops.install_app(source, app_id, name=name)
                    svc.record_system_action("install", source, app_id, bool(res.get("ok")), res.get("output", ""), int(res.get("returncode") or 0))
                    self._json(res, 200 if res.get("ok") else 502)
                except system_ops.SystemOpError as exc:
                    svc.record_system_action("install", source, app_id, False, str(exc), -1)
                    self._error(400, str(exc))
                return
            if path == "/api/system/uninstall" and method == "POST":
                data = self._read_json()
                source = str(data.get("source") or "").strip()
                app_id = str(data.get("app_id") or "").strip()
                name = str(data.get("name") or "").strip()
                try:
                    res = system_ops.uninstall_app(source, app_id, name=name)
                    svc.record_system_action("uninstall", source, app_id, bool(res.get("ok")), res.get("output", ""), int(res.get("returncode") or 0))
                    self._json(res, 200 if res.get("ok") else 502)
                except system_ops.SystemOpError as exc:
                    svc.record_system_action("uninstall", source, app_id, False, str(exc), -1)
                    self._error(400, str(exc))
                return
            if path == "/api/home" and method == "GET":
                self._json(svc.get_home(query.get("token") or ""))
                return
            if path in ("/api/account/register", "/api/account"):
                if method == "POST":
                    self._json(svc.account_register(self._read_json()), 201)
                    return
            if path == "/api/account/login" and method == "POST":
                self._json(svc.account_login(self._read_json()))
                return
            if path == "/api/account/password" and method == "POST":
                self._json(svc.account_change_password(self._read_json()))
                return
            if path == "/api/account/email/send-code" and method == "POST":
                self._json(svc.account_send_email_code(self._read_json()))
                return
            if path == "/api/account/email/verify" and method == "POST":
                self._json(svc.account_verify_email(self._read_json()))
                return
            if path == "/api/account/phone/send-code" and method == "POST":
                self._json(svc.account_send_phone_code(self._read_json()))
                return
            if path == "/api/account/phone/verify" and method == "POST":
                self._json(svc.account_verify_phone(self._read_json()))
                return
            if path == "/api/account/2fa/send-code" and method == "POST":
                self._json(svc.account_2fa_send_code(self._read_json()))
                return
            if path == "/api/account/2fa/setup" and method == "POST":
                self._json(svc.account_2fa_setup(self._read_json()))
                return
            if path == "/api/account/2fa/enable" and method == "POST":
                self._json(svc.account_2fa_enable(self._read_json()))
                return
            if path == "/api/account/2fa/disable" and method == "POST":
                self._json(svc.account_2fa_disable(self._read_json()))
                return
            if path == "/api/account/2fa/verify" and method == "POST":
                self._json(svc.account_2fa_verify(self._read_json()))
                return
            if path == "/api/developer/activate" and method == "POST":
                self._json(svc.activate_developer(self._read_json()))
                return
            if path == "/api/developer/deactivate" and method == "POST":
                self._json(svc.deactivate_developer(self._read_json()))
                return
            if path == "/api/account/me" and method == "GET":
                self._json(svc.account_me(query.get("token") or ""))
                return
            if path == "/api/account/wishlist" and method == "POST":
                self._json(svc.library_action(self._read_json()))
                return
            if path == "/api/account/purchase" and method == "POST":
                self._json(svc.purchase_app(self._read_json()), 201)
                return
            if path == "/api/account/purchase-addon" and method == "POST":
                self._json(svc.purchase_addon(self._read_json()), 201)
                return
            m_dev_app = re.fullmatch(r"/api/developer/apps/([a-z0-9-]+)", path)
            if m_dev_app and method == "POST":
                self._json(svc.update_developer_app(m_dev_app.group(1), self._read_json()))
                return
            if path == "/api/developer" and method == "GET":
                if not query.get("token"):
                    self._error(400, "Inicia sesión con tu cuenta para ver el modo desarrollador.")
                    return
                self._json(svc.developer_dashboard_for_token(query.get("token") or ""))
                return
            m_rev = re.fullmatch(r"/api/apps/([a-z0-9-]+)/reviews", path)
            if m_rev:
                if method == "GET":
                    self._json(svc.list_reviews(m_rev.group(1), int(query.get("limit") or 50)))
                    return
                if method == "POST":
                    self._json(svc.add_review(m_rev.group(1), self._read_json()), 201)
                    return
            if path == "/api/submissions":
                if method == "GET":
                    self._json(svc.list_submissions(int(query.get("limit") or 30)))
                    return
                if method == "POST":
                    self._json(svc.submit_app(self._read_json()), 201)
                    return
            match = re.fullmatch(r"/api/apps/([a-z0-9-]+)", path)
            if match and method == "GET":
                self._json(svc.get_app(match.group(1)))
                return
            match = re.fullmatch(r"/api/submissions/(\d+)", path)
            if match and method == "GET":
                self._json(svc.get_submission(int(match.group(1))))
                return
            if path.startswith("/api/"):
                self._error(404, "Ruta de API no encontrada.")
                return
            if method != "GET":
                self._error(405, "Método no permitido.")
                return
            self._serve_static(path)
        except PaymentConfigError as exc:
            self._error(400, str(exc))
        except PaymentError as exc:
            self._error(502, str(exc))
        except ValidationError as exc:
            self._error(400, str(exc))
        except NotFoundError as exc:
            self._error(404, str(exc))
        except Exception as exc:
            self._error(500, f"Error interno: {type(exc).__name__}")


def create_server(host: str = "127.0.0.1", port: int = DEFAULT_PORT, data_dir: str | Path | None = None) -> ForjaServer:
    svc = ForjaService(Path(data_dir) if data_dir else default_data_dir())
    return ForjaServer((host, int(port)), svc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tienda local Forja")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args(argv)
    server = create_server(args.host, args.port, args.data_dir)
    print(f"{APP_NAME} {VERSION} en http://{args.host}:{server.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
