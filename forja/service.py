"""Lógica de negocio de Forja: catálogo, pack, envíos y comisión."""
from __future__ import annotations

import base64
import contextlib
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import struct
import time
import urllib.parse
import threading
import unicodedata
from pathlib import Path
from typing import Any

from . import APP_NAME, COMMISSION_BPS, OWNER, payments

OWNER_EMAIL = "cavazosluis033@gmail.com"
AI_ADDON_SECRET = "forja-brawlhalla-ia-v1-2027-local"
AI_ADDON_PRICE_CENTS = 3000  # cuenta dueña de Forja y de las apps oficiales
BASE_COMMISSION_BPS = 500   # 5 % base para apps de pago
MIN_COMMISSION_BPS = 50     # 0.5 % mínimo por fidelidad
from .db import connect, init_db
from .scanner import MAX_PACKAGE_BYTES, scan_package

PLATFORMS = {
    "linux": "Linux",
    "windows": "Windows",
    "macos": "macOS",
    "android": "Android",
    "ios": "iOS",
    "web": "Web",
}
CATEGORIES = {
    "finanzas": "Finanzas",
    "salud": "Salud y fitness",
    "productividad": "Productividad",
    "tiempo": "Tiempo y bienestar digital",
    "gaming": "Gaming",
    "imagen": "Imagen y diseño",
    "contenido": "Contenido y video",
    "utilidad": "Utilidad",
    "otro": "Otro",
}

PACK_ESSENTIAL_SLUGS = ["kineta", "cota", "cronos", "encargos", "finanzas-visuales", "kanban-ideas", "gestor-widgets"]
PACK_ESSENTIAL_PRICE_CENTS = 14900  # $149 MXN

OFFICIAL_APPS: list[dict[str, Any]] = [
    {
        "slug": "finanzas-visuales", "name": "Finanzas Visuales", "developer": OWNER,
        "summary": "Finanzas personales visuales, tarjetas, inversiones, reparto y Modo Empresa opcional.",
        "description": "Gastos, ingresos, presupuestos, tarjetas de crédito/débito/ahorro de cualquier banco, inversiones con precios de mercado, reparto personalizable y asesor orientativo. Extensión Modo Empresa disponible como DLC local ($79 MXN sugerido). Datos 100% locales y respaldos verificados.",
        "category": "finanzas", "platforms": ["linux", "windows", "macos", "android", "ios", "web"],
        "price_cents": 5900, "version": "2.3.0", "logo": "/logos/finanzas-visuales.svg",
    },
    {
        "slug": "kineta", "name": "KINETA", "developer": OWNER,
        "summary": "Nutrición, entrenamiento, rutinas, recuperación y bóveda de alimentos local-first.",
        "description": "App de rendimiento físico y salud: registro de comidas con bóveda de ~280 alimentos, macros, fases y retos, entrenamiento con fuerza por ejercicio, mapa muscular, recuperación, respaldo cifrado y overlay opcional. Sin smartwatch obligatorio ni nube.",
        "category": "salud", "platforms": ["linux", "windows", "macos", "android", "ios", "web"],
        "price_cents": 8900, "version": "2.0.0", "logo": "/logos/kineta.svg",
    },
    {
        "slug": "cota", "name": "Cota", "developer": OWNER,
        "summary": "Tareas diarias, hábitos con rangos por XP y ranking. Simple, bonita y enfocada.",
        "description": "App de escritorio en Rust para organizar tu día: tareas por secciones, hábitos con XP y rangos Semilla→Leyenda, tira de 7 días, ranking de hábitos y estadísticas de constancia. Diseño cálido espresso/terracota. Datos locales.",
        "category": "productividad", "platforms": ["linux"],
        "price_cents": 0, "version": "0.3.0", "logo": "/logos/cota.svg",
    },
    {
        "slug": "cronos", "name": "Cronos", "developer": OWNER,
        "summary": "Tiempos de pantalla, apps, límites diarios y bienestar digital local.",
        "description": "Mide la ventana enfocada en Niri/Wayland, clasifica apps, muestra top de apps, historial semanal, sesiones y límites diarios por app, categoría o total. Rastreador systemd ligero; nunca guarda teclas, contraseñas ni contenido. Importa el historial de Cota.",
        "category": "tiempo", "platforms": ["linux", "web"],
        "price_cents": 4900, "version": "0.1.0", "logo": "/logos/cronos.svg",
    },
    {
        "slug": "encargos", "name": "Encargos", "developer": OWNER,
        "summary": "Trabajos, clientes, checklist y plazos con tablero de vencidos y próximos.",
        "description": "Registra cada trabajo o tarea con cliente, categoría, estado, prioridad, fecha y hora límite, tiempo estimado, monto y notas. Checklist por pasos, vistas de hoy/vencidos/próximos, búsqueda y tablero. SQLite local, PWA y API.",
        "category": "productividad", "platforms": ["linux", "windows", "macos", "android", "ios", "web"],
        "price_cents": 4900, "version": "0.1.0", "logo": "/logos/encargos.svg",
    },
    {
        "slug": "brawlhalla-coach", "name": "Brawlhalla Coach", "developer": OWNER,
        "summary": "Coach local de replays y videos de Brawlhalla. Descarga gratis; Análisis con IA por $30 MXN.",
        "description": "Analiza archivos .replay y videos MP4/MKV/MOV/WebM con heurísticas locales, memoria de rivales, plan de mejora y checklist. La app es gratis; el módulo opcional «Análisis con IA» se activa con un pago único de $30 MXN. Solo lee tus archivos: no inyecta, no lee memoria ni modifica el juego.",
        "category": "gaming", "platforms": ["linux", "windows", "macos", "web"],
        "price_cents": 0, "version": "0.3.0", "logo": "/logos/brawlhalla-coach.svg",
        "addon_name": "Análisis con IA", "addon_price_cents": 3000,
    },
    {
        "slug": "kanban-ideas", "name": "KanBan", "developer": OWNER,
        "summary": "Tablero de ideas Kanban local: Pendientes, En progreso y Completadas, con revisión semanal.",
        "description": "Tablero Kanban local-first para seguir ideas y proyectos: columnas Pendientes, En progreso y Completadas, tarjetas con detalle, pasos y criterios, arrastrar y soltar, historial, revisión semanal automatizada con calendario local y respaldo SQLite. Sin CDN ni conexiones externas.",
        "category": "productividad", "platforms": ["linux", "web"],
        "price_cents": 3900, "version": "1.0.0", "logo": "/logos/kanban-ideas.svg",
    },
    {
        "slug": "gestor-widgets", "name": "Gestor de Widgets", "developer": OWNER,
        "summary": "W · Mueve, redimensiona, alterna y crea widgets de escritorio de forma visual y persistente. Gratis.",
        "description": "Gestor de widgets para Linux/Noctalia: mueve, redimensiona, oculta y crea widgets dinámicos, layouts por pantalla, perfiles y respaldo de configuración; integra Aura, VISION IA, Edith, KINETA y Cota. Respeta Detener, modo juego y rendimiento. Interfaz GTK4 local. App gratuita.",
        "category": "utilidad", "platforms": ["linux"],
        "price_cents": 0, "version": "1.2.0", "logo": "/logos/gestor-widgets.svg",
    },
    {
        "slug": "escalador-local", "name": "Escalador Local", "developer": OWNER,
        "summary": "Amplía o reduce imágenes al 100% en tu equipo, sin nube.",
        "description": "Escalado local de imágenes con motores Lanczos/Nearest y enfoque; versión web PWA y app de escritorio. Tus imágenes no se suben a internet.",
        "category": "imagen", "platforms": ["linux", "windows", "macos", "web"],
        "price_cents": 3900, "version": "0.2.0", "logo": "/logos/escalador-local.svg",
    },
    {
        "slug": "vozmedia", "name": "VozMedia", "developer": OWNER,
        "summary": "Noticias de tecnología y videojuegos → guion → voz clonada → video.",
        "description": "Rastrea noticias, genera guiones, produce voz con clonación local y organiza carpetas de video para publicar en TikTok y YouTube. Automatiza el flujo de contenido con datos locales.",
        "category": "contenido", "platforms": ["linux"],
        "price_cents": 9900, "version": "0.5.0", "logo": "/logos/vozmedia.svg",
    },
]


DEFAULT_ACCENTS: dict[str, str] = {
    "finanzas-visuales": "#0f766e",
    "kineta": "#16a34a",
    "cota": "#c2410c",
    "cronos": "#7c3aed",
    "encargos": "#b45309",
    "brawlhalla-coach": "#4f46e5",
    "kanban-ideas": "#0ea5e9",
    "gestor-widgets": "#db2777",
    "escalador-local": "#0d9488",
    "vozmedia": "#9333ea",
}

OFFICIAL_VERSION_FILES: dict[str, str] = {
    "finanzas-visuales": str(Path.home() / "Proyectos/finanzas-visuales/finanzas_visuales/__init__.py"),
    "kineta": str(Path.home() / "Proyectos/kineta/VERSION"),
    "cota": str(Path.home() / "dayflow/VERSION"),
    "cronos": str(Path.home() / "Proyectos/cronos/VERSION"),
    "encargos": str(Path.home() / "Proyectos/encargos/VERSION"),
    "brawlhalla-coach": str(Path.home() / "brawlhalla-coach/VERSION"),
    "escalador-local": str(Path.home() / "Proyectos/escalador-local/VERSION"),
    "vozmedia": str(Path.home() / "Proyectos/vozmedia/VERSION"),
    "kanban-ideas": str(Path.home() / "Proyectos/kanban-ideas/kanban.py"),
    "gestor-widgets": str(Path.home() / ".local/share/gestor-widgets/VERSION"),
}


def effective_commission_bps(app_count: int, *, monetized: bool = True) -> int:
    """5 % base; cada app publicada baja 1 % hasta un piso de 0.5 %."""
    if not monetized:
        return 0
    return max(MIN_COMMISSION_BPS, BASE_COMMISSION_BPS - max(0, int(app_count)) * 100)


class ValidationError(ValueError):
    pass


class NotFoundError(LookupError):
    pass


def _now() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def _slugify(text: str) -> str:
    raw = unicodedata.normalize("NFKD", str(text or "").lower())
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    raw = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    return raw[:64] or "app"


def _text(value: Any, field: str, *, max_len: int, required: bool = False) -> str:
    text = " ".join(str(value if value is not None else "").split())
    if required and not text:
        raise ValidationError(f"El campo {field} es obligatorio.")
    if len(text) > max_len:
        raise ValidationError(f"El campo {field} no puede superar {max_len} caracteres.")
    return text


def _int(value: Any, field: str, *, default: int = 0, minimum: int = 0, maximum: int = 10**12) -> int:
    if value in (None, ""):
        return default
    try:
        number = int(round(float(str(value).replace(",", ""))))
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field} inválido.") from exc
    if number < minimum or number > maximum:
        raise ValidationError(f"{field} fuera de rango.")
    return number


def _platforms(value: Any) -> list[str]:
    if isinstance(value, str):
        items = [x.strip().lower() for x in value.split(",") if x.strip()]
    elif isinstance(value, list):
        items = [str(x).strip().lower() for x in value if str(x).strip()]
    else:
        items = []
    out = []
    for item in items:
        if item in PLATFORMS and item not in out:
            out.append(item)
    if not out:
        raise ValidationError("Elige al menos una plataforma válida.")
    return out


_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
_ACCENT_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_URL_OK_RE = re.compile(r"^(https://[^\s]+|/[A-Za-z0-9._/-]+)$")


def _parse_iso(value: str) -> dt.datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = dt.datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.datetime.now().astimezone().tzinfo)
        return parsed
    except Exception:
        return None


PASSWORD_ITERATIONS = 200_000


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PASSWORD_ITERATIONS).hex()
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt}${digest}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, digest = str(stored or "").split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        calc = hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), bytes.fromhex(salt), int(iterations)).hex()
        return hmac.compare_digest(calc, digest)
    except Exception:
        return False


def _check_password(password: str, field: str = "contraseña") -> str:
    pwd = str(password or "")
    if len(pwd) < 6:
        raise ValidationError(f"La {field} debe tener al menos 6 caracteres.")
    if len(pwd) > 128:
        raise ValidationError(f"La {field} no puede superar 128 caracteres.")
    return pwd


def _totp_code(secret: str, *, step: int = 30, digits: int = 6) -> str:
    key = base64.b32decode(str(secret).upper() + "=" * ((8 - len(str(secret)) % 8) % 8), casefold=True)
    counter = int(time.time()) // step
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return f"{value:0{digits}d}"


def _verify_totp(secret: str, code: str) -> bool:
    clean = re.sub(r"\s+", "", str(code or ""))
    if not re.fullmatch(r"\d{6}", clean) or not secret:
        return False
    now = int(time.time())
    for delta in (-1, 0, 1):
        key = base64.b32decode(str(secret).upper() + "=" * ((8 - len(str(secret)) % 8) % 8), casefold=True)
        counter = now // 30 + delta
        digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
        offset = digest[-1] & 0x0F
        value = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1000000
        if hmac.compare_digest(f"{value:06d}", clean):
            return True
    return False


def _new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _recovery_hash(code: str) -> str:
    normalized = re.sub(r"[^A-Z0-9]", "", str(code or "").upper())
    return hashlib.sha256(("forja-recovery:" + normalized).encode("utf-8")).hexdigest()


def _verify_code_hash(code: str) -> str:
    return hashlib.sha256(("forja-verify:" + str(code or "").strip()).encode("utf-8")).hexdigest()


def _new_six_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _norm_phone(value: Any) -> str:
    raw = re.sub(r"[\s\-().]", "", str(value or "").strip())
    if raw.startswith("00"):
        raw = "+" + raw[2:]
    if not re.fullmatch(r"\+?\d{10,15}", raw):
        raise ValidationError("Escribe un número de teléfono válido (10 a 15 dígitos, con lada de país opcional).")
    return raw


def _mask_phone(phone: str) -> str:
    s = str(phone or "")
    if len(s) <= 4:
        return s
    return s[:3] + "•" * max(2, len(s) - 6) + s[-4:]


def _json_list(value: Any) -> list[Any]:
    try:
        data = json.loads(value) if isinstance(value, str) else value
        return data if isinstance(data, list) else []
    except Exception:
        return []


class ForjaService:
    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "forja.db"
        self.uploads_dir = self.data_dir / "uploads"
        init_db(self.db_path)
        self._lock = threading.RLock()
        self._seed()

    @contextlib.contextmanager
    def _conn(self):
        conn = connect(self.db_path)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------ seed
    def _seed(self) -> None:
        now = _now()
        with self._lock, self._conn() as conn:
            for app in OFFICIAL_APPS:
                conn.execute(
                    "INSERT OR IGNORE INTO apps(slug, name, developer, summary, description, category, platforms, "
                    "price_cents, version, logo, package_name, package_sha256, status, is_official, commission_bps, "
                    "addon_name, addon_price_cents, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', 'publicada', 1, ?, ?, ?, ?, ?)",
                    (app["slug"], app["name"], app["developer"], app["summary"], app["description"],
                     app["category"], json.dumps(app["platforms"], ensure_ascii=False), app["price_cents"],
                     app["version"], app["logo"], COMMISSION_BPS, app.get("addon_name", ""), int(app.get("addon_price_cents", 0)), now, now),
                )
            for slug, accent in DEFAULT_ACCENTS.items():
                conn.execute("UPDATE apps SET accent = ? WHERE slug = ? AND (accent IS NULL OR accent = '')", (accent, slug))
            owner = conn.execute("SELECT id FROM accounts WHERE lower(email) = lower(?)", (OWNER_EMAIL,)).fetchone()
            if owner is not None:
                conn.execute(
                    "UPDATE accounts SET role = 'owner', developer_mode = 1, developer_name = ?, updated_at = ? "
                    "WHERE id = ? AND (role <> 'owner' OR developer_mode <> 1 OR developer_name <> ?)",
                    (OWNER, _now(), owner["id"], OWNER),
                )
            self._ensure_pack(conn)
            self._sync_official_apps(conn)
            if not conn.execute("SELECT 1 FROM reviews LIMIT 1").fetchone():
                for app in OFFICIAL_APPS:
                    conn.execute(
                        "INSERT INTO reviews(app_id, author, rating, comment, created_at) VALUES (?, ?, 5, ?, ?)",
                        (app["slug"], OWNER, "App oficial de Forja, creada por LuisTheKing. Local-first y verificada.", now),
                    )

    def _sync_official_apps(self, conn: sqlite3.Connection) -> None:
        """Refleja en el catálogo las mejoras/versiones nuevas de las apps oficiales."""
        now = _now()
        for app in OFFICIAL_APPS:
            version = app["version"]
            path_raw = OFFICIAL_VERSION_FILES.get(app["slug"])
            if path_raw:
                try:
                    p = Path(path_raw)
                    if p.is_file():
                        content = p.read_text(encoding="utf-8")
                        if p.suffix == ".py":
                            m = re.search(r'VERSION\s*=\s*["\']([^"\']+)["\']', content)
                            v = m.group(1).strip() if m else ""
                        else:
                            v = content.strip().splitlines()[0].strip()
                        if v:
                            version = v[:30]
                except Exception:
                    pass
            row = conn.execute("SELECT * FROM apps WHERE slug = ?", (app["slug"],)).fetchone()
            if row is None:
                continue
            changes = {
                "name": app["name"], "developer": app["developer"], "summary": app["summary"],
                "description": app["description"], "category": app["category"],
                "platforms": json.dumps(app["platforms"], ensure_ascii=False),
                "price_cents": int(app["price_cents"]), "version": version, "logo": app["logo"],
                "is_official": 1, "status": "publicada",
                "addon_name": app.get("addon_name", ""), "addon_price_cents": int(app.get("addon_price_cents", 0)),
            }
            diffs = {k: v for k, v in changes.items() if row[k] != v}
            if diffs:
                diffs["updated_at"] = now
                sets = ", ".join(f"{k} = ?" for k in diffs)
                conn.execute(f"UPDATE apps SET {sets} WHERE slug = ?", (*diffs.values(), app["slug"]))

    def _ensure_pack(self, conn: sqlite3.Connection) -> None:
        now = _now()
        row = conn.execute("SELECT id FROM packs WHERE slug = 'pack-esencial'").fetchone()
        description = "KINETA, Cota, Cronos, Encargos, Finanzas Visuales, KanBan ($39) y Gestor de Widgets (gratis) en un solo pago único. Sin Brawlhalla Coach, VozMedia ni Escalador Local para que pagues solo por lo que de verdad usarás."
        if row is None:
            conn.execute(
                "INSERT INTO packs(slug, name, description, app_slugs, price_cents, created_at, updated_at) "
                "VALUES ('pack-esencial', 'Pack Esencial LuisTheKing', ?, ?, ?, ?, ?)",
                (description, json.dumps(PACK_ESSENTIAL_SLUGS, ensure_ascii=False), PACK_ESSENTIAL_PRICE_CENTS, now, now),
            )
        else:
            conn.execute(
                "UPDATE packs SET name = 'Pack Esencial LuisTheKing', description = ?, app_slugs = ?, price_cents = ?, updated_at = ? WHERE slug = 'pack-esencial'",
                (description, json.dumps(PACK_ESSENTIAL_SLUGS, ensure_ascii=False), PACK_ESSENTIAL_PRICE_CENTS, now),
            )

    # ------------------------------------------------------------ helpers
    def _rating_summary(self, conn: sqlite3.Connection, app_id: str) -> tuple[float, int]:
        row = conn.execute("SELECT AVG(rating) AS avg_rating, COUNT(*) AS cnt FROM reviews WHERE app_id = ?", (app_id,)).fetchone()
        cnt = int(row["cnt"] or 0) if row else 0
        avg = round(float(row["avg_rating"]), 1) if row and row["avg_rating"] is not None else 0.0
        return avg, cnt

    def _app_dict(self, row: sqlite3.Row, *, rating: float = 0.0, reviews_count: int = 0) -> dict[str, Any]:
        item = dict(row)
        item["rating"] = round(float(rating or 0.0), 1)
        item["reviews_count"] = int(reviews_count or 0)
        try:
            item["platforms"] = json.loads(item.get("platforms") or "[]")
        except Exception:
            item["platforms"] = []
        item["tags"] = _json_list(item.get("tags") or "[]")
        item["screenshots"] = _json_list(item.get("screenshots") or "[]")
        raw_price = int(item.get("price_cents") or 0)
        pct = max(0, min(90, int(item.get("discount_pct") or 0)))
        ends = str(item.get("discount_ends_at") or "").strip()
        now = dt.datetime.now().astimezone()
        ends_at = _parse_iso(ends) if ends else None
        discount_active = raw_price > 0 and pct > 0 and (ends_at is None or ends_at > now)
        final_price = max(0, int(round(raw_price * (100 - pct) / 100.0))) if discount_active else raw_price
        item["discount_pct"] = pct
        item["discount_active"] = discount_active
        item["discount_pct_effective"] = pct if discount_active else 0
        item["final_price_cents"] = final_price
        item["price"] = round(final_price / 100.0, 2)
        item["original_price_cents"] = raw_price
        item["original_price_label"] = "Gratis" if raw_price == 0 else f"${raw_price / 100:.0f} MXN"
        item["price_label"] = "Gratis" if final_price == 0 else f"${final_price / 100:.0f} MXN"
        item["is_official"] = bool(item.get("is_official"))
        item["platform_labels"] = [PLATFORMS.get(p, p) for p in item["platforms"]]
        item["category_label"] = CATEGORIES.get(item.get("category") or "", item.get("category") or "")
        item["banner"] = str(item.get("banner") or "")
        item["accent"] = str(item.get("accent") or "")
        item["trailer_url"] = str(item.get("trailer_url") or "")
        item["sales_count"] = int(item.get("sales_count") or 0)
        item["addon_name"] = str(item.get("addon_name") or "")
        addon_price = int(item.get("addon_price_cents") or 0)
        item["addon_price_cents"] = addon_price
        item["addon_price_label"] = f"${addon_price / 100:.0f} MXN" if addon_price > 0 else ""
        return item

    def _submission_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        try:
            item["platforms"] = json.loads(item.get("platforms") or "[]")
        except Exception:
            item["platforms"] = []
        try:
            item["scan"] = json.loads(item.get("scan_json") or "{}")
        except Exception:
            item["scan"] = {}
        item.pop("scan_json", None)
        item["fee_pct"] = round(int(item.get("fee_bps") or COMMISSION_BPS) / 100.0, 2)
        item["price"] = round(int(item.get("price_cents") or 0) / 100.0, 2)
        return item

    # ------------------------------------------------------------ catálogo
    def meta(self) -> dict[str, Any]:
        return {
            "owner": OWNER,
            "commission_bps": BASE_COMMISSION_BPS,
            "commission_pct": round(BASE_COMMISSION_BPS / 100.0, 2),
            "min_commission_pct": round(MIN_COMMISSION_BPS / 100.0, 2),
            "commission_schedule": [
                {"apps": 0, "pct": 5.0}, {"apps": 1, "pct": 4.0}, {"apps": 2, "pct": 3.0},
                {"apps": 3, "pct": 2.0}, {"apps": 4, "pct": 1.0}, {"apps": 5, "pct": 0.5},
            ],
            "free_apps_no_commission": True,
            "platforms": [{"id": k, "label": v} for k, v in PLATFORMS.items()],
            "categories": [{"id": k, "label": v} for k, v in CATEGORIES.items()],
            "pack_slugs": PACK_ESSENTIAL_SLUGS,
            "max_package_mb": MAX_PACKAGE_BYTES // (1024 * 1024),
            "note": "Forja es local-first; el catálogo puede publicarse en un hosting estático y las licencias/pagos conectarse por API sin servidores dedicados enormes.",
        }

    def list_apps(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        filters = filters or {}
        q = str(filters.get("q") or "").strip().lower()
        category = str(filters.get("category") or "").strip().lower()
        platform = str(filters.get("platform") or "").strip().lower()
        with self._lock, self._conn() as conn:
            self._sync_official_apps(conn)
            rows = conn.execute("SELECT * FROM apps WHERE status = 'publicada' ORDER BY is_official DESC, id ASC").fetchall()
            ratings = {r["app_id"]: (round(float(r["avg_rating"] or 0.0), 1), int(r["cnt"] or 0))
                       for r in conn.execute("SELECT app_id, AVG(rating) AS avg_rating, COUNT(*) AS cnt FROM reviews GROUP BY app_id").fetchall()}
        items = [self._app_dict(r, rating=ratings.get(r["slug"], (0.0, 0))[0], reviews_count=ratings.get(r["slug"], (0.0, 0))[1]) for r in rows]
        if category:
            items = [a for a in items if a["category"] == category]
        if platform:
            items = [a for a in items if platform in a["platforms"]]
        if q:
            def hit(a: dict[str, Any]) -> bool:
                blob = " ".join(str(a.get(k) or "") for k in ("name", "developer", "summary", "description", "category_label")).lower()
                return q in blob or all(tok in blob for tok in q.split())
            items = [a for a in items if hit(a)]
        return {"items": items, "total": len(items)}

    def get_app(self, slug: str) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM apps WHERE slug = ? AND status = 'publicada'", (str(slug),)).fetchone()
            if row is None:
                raise NotFoundError("La app no existe en Forja.")
            rating, rev_count = self._rating_summary(conn, row["slug"])
        return self._app_dict(row, rating=rating, reviews_count=rev_count)

    def get_pack(self, slug: str = "pack-esencial") -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM packs WHERE slug = ?", (str(slug),)).fetchone()
            if row is None:
                raise NotFoundError("El pack no existe.")
            try:
                slugs = json.loads(row["app_slugs"] or "[]")
            except Exception:
                slugs = []
            apps = []
            for item_slug in slugs:
                ar = conn.execute("SELECT * FROM apps WHERE slug = ? AND status = 'publicada'", (item_slug,)).fetchone()
                if ar is not None:
                    r, cnt = self._rating_summary(conn, ar["slug"])
                    apps.append(self._app_dict(ar, rating=r, reviews_count=cnt))
        individual_total = sum(int(a["price_cents"]) for a in apps)
        pack_price = int(row["price_cents"])
        savings = max(0, individual_total - pack_price)
        return {
            "slug": row["slug"], "name": row["name"], "description": row["description"],
            "apps": apps, "app_slugs": slugs,
            "price_cents": pack_price, "price_label": f"${pack_price / 100:.0f} MXN",
            "individual_total_cents": individual_total,
            "individual_total_label": f"${individual_total / 100:.0f} MXN",
            "savings_cents": savings, "savings_label": f"${savings / 100:.0f} MXN",
            "savings_pct": round(savings * 100.0 / individual_total, 1) if individual_total else 0.0,
            "includes_dlc": False,
            "note": "Pago único; incluye las 7 apps del pack con actualizaciones de por vida. Modo Empresa ($79) se compra aparte.",
        }

    def export_catalog(self) -> dict[str, Any]:
        """Instantánea estática del catálogo para publicar en un CDN sin servidor propio."""
        now = _now()
        apps = self.list_apps({})
        pack = self.get_pack("pack-esencial")
        return {
            "schema": 1,
            "generated_at": now,
            "meta": {**self.meta(), **self.stats()},
            "apps": apps.get("items", []),
            "apps_total": apps.get("total", 0),
            "pack": pack,
        }

    def stats(self) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM apps WHERE status='publicada'").fetchone()[0])
            official = int(conn.execute("SELECT COUNT(*) FROM apps WHERE status='publicada' AND is_official=1").fetchone()[0])
            third = total - official
            subs = int(conn.execute("SELECT COUNT(*) FROM submissions").fetchone()[0])
            public_subs = int(conn.execute("SELECT COUNT(*) FROM submissions WHERE status='publicada'").fetchone()[0])
        return {
            "apps_total": total, "official_apps": official, "community_apps": third,
            "submissions_total": subs, "submissions_published": public_subs,
            "commission_pct": round(BASE_COMMISSION_BPS / 100.0, 2),
            "min_commission_pct": round(MIN_COMMISSION_BPS / 100.0, 2),
            "pack_price_cents": PACK_ESSENTIAL_PRICE_CENTS,
        }

    # ------------------------------------------------------------ inicio / cuentas / biblioteca
    def get_home(self, token: str = "") -> dict[str, Any]:
        apps = self.list_apps({}).get("items", [])
        def score(a: dict[str, Any]) -> float:
            return (a["rating"] * 20 + min(a["reviews_count"], 20) * 2 + min(a["sales_count"], 50) * 0.5
                    + (6 if a["is_official"] else 0) + (4 if a["discount_active"] else 0))
        ranked = sorted(apps, key=score, reverse=True)
        featured = ranked[:3]
        top_rated = sorted([a for a in apps if a["rating"] > 0], key=lambda a: (a["rating"], a["reviews_count"], a["sales_count"]), reverse=True)[:6]
        if len(top_rated) < 4:
            extra = [a for a in ranked if a["slug"] not in {x["slug"] for x in top_rated}]
            top_rated.extend(extra[: 4 - len(top_rated)])
        on_sale = [a for a in ranked if a["discount_active"]][:4]
        owned_slugs: set[str] = set()
        personalized = False
        categories: dict[str, int] = {}
        account = None
        if token:
            with self._lock, self._conn() as conn:
                acc = conn.execute("SELECT * FROM accounts WHERE token = ?", (str(token),)).fetchone()
                if acc is not None:
                    account = acc
                    lib = conn.execute("SELECT app_slug, kind FROM library WHERE account_id = ?", (acc["id"],)).fetchall()
                    owned_slugs = {r["app_slug"] for r in lib if r["kind"] == "owned"}
                    for r in lib:
                        match = next((x for x in apps if x["slug"] == r["app_slug"]), None)
                        if match:
                            categories[match["category"]] = categories.get(match["category"], 0) + (2 if r["kind"] == "owned" else 1)
        pool = [a for a in ranked if a["slug"] not in owned_slugs and a["slug"] not in {x["slug"] for x in featured}]
        if categories and account is not None:
            personalized = True
            pool.sort(key=lambda a: (categories.get(a["category"], 0), score(a)), reverse=True)
        recommended = pool[:4]
        return {
            "ok": True, "featured": featured, "top_rated": top_rated,
            "on_sale": on_sale, "recommended": recommended, "personalized": personalized,
            "account_email": account["email"] if account is not None else "",
            "note": "Selección automática según estrellas, reseñas, ventas y ofertas. No llena la pantalla: solo lo mejor.",
        }

    def _account_payload(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        lib = conn.execute("SELECT * FROM library WHERE account_id = ? ORDER BY id DESC", (row["id"],)).fetchall()
        purchases = conn.execute("SELECT * FROM purchases WHERE account_id = ? ORDER BY id DESC LIMIT 50", (row["id"],)).fetchall()
        addon_rows = conn.execute("SELECT * FROM addons WHERE account_id = ? ORDER BY id DESC", (row["id"],)).fetchall()
        outbox = conn.execute("SELECT * FROM email_outbox WHERE lower(to_email) = lower(?) ORDER BY id DESC LIMIT 20", (row["email"],)).fetchall()
        def app_info(slug: str) -> dict[str, Any]:
            ar = conn.execute("SELECT * FROM apps WHERE slug = ?", (slug,)).fetchone()
            if ar is None:
                return {"slug": slug, "name": slug, "logo": "", "price_label": "—", "accent": ""}
            r, cnt = self._rating_summary(conn, slug)
            d = self._app_dict(ar, rating=r, reviews_count=cnt)
            return {"slug": d["slug"], "name": d["name"], "logo": d["logo"], "price_label": d["price_label"], "accent": d["accent"], "developer": d["developer"], "summary": d["summary"]}
        library = []
        for r in lib:
            item = dict(r)
            item["app"] = app_info(r["app_slug"])
            library.append(item)
        purchases_out = []
        for r in purchases:
            item = dict(r)
            item["app"] = app_info(r["app_slug"])
            try:
                item["receipt"] = json.loads(r["receipt_json"] or "{}")
            except Exception:
                item["receipt"] = {}
            item.pop("receipt_json", None)
            purchases_out.append(item)
        addons_out = []
        for r in addon_rows:
            item = dict(r)
            item["app"] = app_info(r["app_slug"])
            addons_out.append(item)
        return {
            "ok": True,
            "addons": addons_out,
            "account": {"id": row["id"], "email": row["email"], "name": row["name"], "token": row["token"], "created_at": row["created_at"],
                        "has_password": bool(row["password_hash"]),
                        "role": row["role"] or "user",
                        "is_owner": (row["role"] or "user") == "owner",
                        "developer_mode": bool(row["developer_mode"]),
                        "developer_name": row["developer_name"] or "",
                        "two_factor_enabled": bool(row["two_factor_enabled"]),
                        "two_factor_method": row["two_factor_method"] or "totp",
                        "email_verified": bool(row["email_verified"]),
                        "phone": row["phone"] or "",
                        "phone_verified": bool(row["phone_verified"])},
            "library": library,
            "owned": [x for x in library if x["kind"] == "owned"],
            "wishlist": [x for x in library if x["kind"] == "wishlist"],
            "purchases": purchases_out,
            "outbox": [dict(x) for x in outbox],
            "note": "Cuenta ligada por correo. En local es una simulación; en internet se usa magic link por Gmail/Resend + D1 para sincronizar entre dispositivos.",
        }

    def account_register(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos de cuenta inválidos.")
        email = _text(data.get("email") or "", "correo electrónico", max_len=120, required=True).lower()
        if not _EMAIL_RE.match(email):
            raise ValidationError("Escribe un correo electrónico válido (por ejemplo Gmail).")
        name = _text(data.get("name") or "", "nombre", max_len=60) or email.split("@")[0]
        password = _check_password(data.get("password") or "")
        confirm = data.get("password_confirm")
        if confirm is not None and str(confirm) != password:
            raise ValidationError("Las contraseñas no coinciden.")
        now = _now()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE lower(email) = lower(?)", (email,)).fetchone()
            if row is not None:
                if row["password_hash"]:
                    raise ValidationError("Ya existe una cuenta con ese correo. Inicia sesión con tu contraseña.")
                # Cuenta antigua creada solo con correo: permite reclamarla poniendo contraseña.
                conn.execute(
                    "UPDATE accounts SET name = ?, password_hash = ?, token = ?, updated_at = ? WHERE id = ?",
                    (name, _hash_password(password), secrets.token_urlsafe(24), now, row["id"]),
                )
                row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            else:
                cur = conn.execute(
                    "INSERT INTO accounts(email, name, password_hash, token, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (email, name, _hash_password(password), secrets.token_urlsafe(24), now, now),
                )
                row = conn.execute("SELECT * FROM accounts WHERE id = ?", (cur.lastrowid,)).fetchone()
            if email == OWNER_EMAIL.lower() and row["role"] != "owner":
                conn.execute(
                    "UPDATE accounts SET role = 'owner', developer_mode = 1, developer_name = ?, updated_at = ? WHERE id = ?",
                    (OWNER, now, row["id"]),
                )
                row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            payload = self._account_payload(conn, row)
            payload["created"] = True
            return payload

    def account_login(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos de inicio de sesión inválidos.")
        email = _text(data.get("email") or "", "correo electrónico", max_len=120, required=True).lower()
        password = str(data.get("password") or "")
        if not email or not password:
            raise ValidationError("Escribe tu correo y tu contraseña.")
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE lower(email) = lower(?)", (email,)).fetchone()
            if row is None:
                raise ValidationError("Correo o contraseña incorrectos.")
            if not row["password_hash"]:
                raise ValidationError("Esta cuenta aún no tiene contraseña. Crea una desde «Crear cuenta» con el mismo correo.")
            if not _verify_password(password, row["password_hash"]):
                raise ValidationError("Correo o contraseña incorrectos.")
            if row["two_factor_enabled"]:
                challenge = secrets.token_urlsafe(24)
                expires = (dt.datetime.now().astimezone() + dt.timedelta(minutes=10)).isoformat(timespec="seconds")
                conn.execute(
                    "INSERT INTO login_challenges(account_id, token, expires_at, created_at) VALUES (?, ?, ?, ?)",
                    (row["id"], challenge, expires, _now()),
                )
                if (row["two_factor_method"] or "totp") == "sms" and row["phone"] and row["phone_verified"]:
                    code = _new_six_code()
                    self._set_pending_code(conn, row["id"], "login_sms", code)
                    conn.execute(
                        "INSERT INTO sms_outbox(to_phone, body, provider, sent, created_at) VALUES (?, ?, 'local-demo', 0, ?)",
                        (row["phone"], f"Forja: tu código de inicio de sesión es {code}. Vence en 10 minutos.", _now()),
                    )
                    return {"ok": True, "two_factor_required": True, "challenge_token": challenge, "method": "sms",
                            "phone_hint": _mask_phone(row["phone"]), "local_code": code,
                            "message": "Te enviamos un código por SMS a tu teléfono. Escríbelo para entrar."}
                return {"ok": True, "two_factor_required": True, "challenge_token": challenge, "method": "totp",
                        "message": "Escribe el código de 6 dígitos de tu app de autenticación o un código de recuperación."}
            return self._account_payload(conn, row)

    def account_change_password(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        new_password = _check_password(data.get("new_password") or "", "nueva contraseña")
        if data.get("new_password_confirm") is not None and str(data.get("new_password_confirm")) != new_password:
            raise ValidationError("Las contraseñas nuevas no coinciden.")
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            if row["password_hash"] and not _verify_password(str(data.get("current_password") or ""), row["password_hash"]):
                raise ValidationError("La contraseña actual no es correcta.")
            new_token = secrets.token_urlsafe(24)
            conn.execute("UPDATE accounts SET password_hash = ?, token = ?, updated_at = ? WHERE id = ?",
                         (_hash_password(new_password), new_token, _now(), row["id"]))
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            return self._account_payload(conn, row)

    def _consume_challenge(self, conn: sqlite3.Connection, challenge_token: str) -> sqlite3.Row:
        challenge_token = str(challenge_token or "").strip()
        ch = conn.execute("SELECT * FROM login_challenges WHERE token = ?", (challenge_token,)).fetchone()
        if ch is None:
            raise ValidationError("El desafío de verificación no es válido. Vuelve a iniciar sesión.")
        expires = _parse_iso(ch["expires_at"])
        if expires is None or expires < dt.datetime.now().astimezone():
            conn.execute("DELETE FROM login_challenges WHERE id = ?", (ch["id"],))
            raise ValidationError("El código de verificación expiró. Vuelve a iniciar sesión.")
        account = conn.execute("SELECT * FROM accounts WHERE id = ?", (ch["account_id"],)).fetchone()
        if account is None:
            raise ValidationError("La cuenta no existe.")
        return account

    def _check_second_factor(self, conn: sqlite3.Connection, account: sqlite3.Row, code: str) -> sqlite3.Row:
        clean = str(code or "").strip()
        if _verify_totp(account["totp_secret"], clean):
            return account
        hashed = _recovery_hash(clean)
        codes = [str(x) for x in _json_list(account["recovery_codes"] or "[]")]
        if hashed in codes:
            codes.remove(hashed)
            conn.execute("UPDATE accounts SET recovery_codes = ?, updated_at = ? WHERE id = ?",
                         (json.dumps(codes), _now(), account["id"]))
            return conn.execute("SELECT * FROM accounts WHERE id = ?", (account["id"],)).fetchone()
        raise ValidationError("Código de verificación incorrecto o expirado.")

    def _set_pending_code(self, conn: sqlite3.Connection, account_id: int, channel: str, code: str) -> None:
        expires = (dt.datetime.now().astimezone() + dt.timedelta(minutes=10)).isoformat(timespec="seconds")
        conn.execute(
            "UPDATE accounts SET pending_code_hash = ?, pending_code_expires = ?, pending_code_channel = ?, updated_at = ? WHERE id = ?",
            (_verify_code_hash(code), expires, channel, _now(), account_id),
        )

    def _check_pending_code(self, conn: sqlite3.Connection, account: sqlite3.Row, channel: str, code: str) -> bool:
        if str(account["pending_code_channel"] or "") != channel:
            return False
        expires = _parse_iso(account["pending_code_expires"] or "")
        if expires is None or expires < dt.datetime.now().astimezone():
            return False
        return hmac.compare_digest(str(account["pending_code_hash"] or ""), _verify_code_hash(str(code or "").strip()))

    def _clear_pending_code(self, conn: sqlite3.Connection, account_id: int) -> None:
        conn.execute(
            "UPDATE accounts SET pending_code_hash = '', pending_code_expires = '', pending_code_channel = '', updated_at = ? WHERE id = ?",
            (_now(), account_id),
        )

    def account_send_email_code(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            code = _new_six_code()
            self._set_pending_code(conn, row["id"], "email", code)
            body = (f"Hola {row['name']},\n\nTu código para verificar tu correo en Forja es: {code}\n"
                    f"Vence en 10 minutos. Si no fuiste tú, ignora este mensaje.\n— Forja")
            conn.execute(
                "INSERT INTO email_outbox(to_email, subject, body, provider, sent, created_at) VALUES (?, ?, ?, 'local-demo', 0, ?)",
                (row["email"], "Verifica tu correo en Forja", body, _now()),
            )
            return {"ok": True, "channel": "email", "to": row["email"], "local_code": code,
                    "note": "En local el código se muestra aquí y queda en la bandeja simulada. En internet se envía a tu Gmail."}

    def account_verify_email(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        code = str(data.get("code") or "").strip()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            if not self._check_pending_code(conn, row, "email", code):
                raise ValidationError("Código de correo incorrecto o expirado.")
            conn.execute("UPDATE accounts SET email_verified = 1, updated_at = ? WHERE id = ?", (_now(), row["id"]))
            self._clear_pending_code(conn, row["id"])
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            payload = self._account_payload(conn, row)
            payload["message"] = "Correo verificado correctamente."
            return payload

    def account_send_phone_code(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        phone = _norm_phone(data.get("phone") or "")
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            if str(row["phone"] or "") != phone:
                conn.execute("UPDATE accounts SET phone = ?, phone_verified = 0, updated_at = ? WHERE id = ?", (phone, _now(), row["id"]))
                row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            code = _new_six_code()
            self._set_pending_code(conn, row["id"], "phone", code)
            body = f"Forja: tu código para vincular/verificar tu teléfono es {code}. Vence en 10 minutos."
            conn.execute(
                "INSERT INTO sms_outbox(to_phone, body, provider, sent, created_at) VALUES (?, ?, 'local-demo', 0, ?)",
                (phone, body, _now()),
            )
            return {"ok": True, "channel": "phone", "phone": phone, "phone_hint": _mask_phone(phone), "local_code": code,
                    "note": "En local el SMS se simula y el código se muestra aquí. En internet se envía por SMS/Twilio o WhatsApp."}

    def account_verify_phone(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        code = str(data.get("code") or "").strip()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            if not row["phone"]:
                raise ValidationError("Primero escribe tu número de teléfono y pide un código.")
            if not self._check_pending_code(conn, row, "phone", code):
                raise ValidationError("Código de teléfono incorrecto o expirado.")
            conn.execute("UPDATE accounts SET phone_verified = 1, updated_at = ? WHERE id = ?", (_now(), row["id"]))
            self._clear_pending_code(conn, row["id"])
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            payload = self._account_payload(conn, row)
            payload["message"] = "Teléfono verificado y vinculado a tu cuenta."
            return payload

    def account_2fa_send_code(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        purpose = str(data.get("purpose") or "enable").strip().lower()
        if purpose not in ("enable", "disable"):
            raise ValidationError("Propósito inválido.")
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            if not row["phone"] or not row["phone_verified"]:
                raise ValidationError("Primero vincula y verifica tu número de teléfono.")
            code = _new_six_code()
            channel = "enable_sms" if purpose == "enable" else "disable_sms"
            self._set_pending_code(conn, row["id"], channel, code)
            body = f"Forja: código para {'activar' if purpose == 'enable' else 'desactivar'} la verificación en 2 pasos por SMS: {code}. Vence en 10 minutos."
            conn.execute(
                "INSERT INTO sms_outbox(to_phone, body, provider, sent, created_at) VALUES (?, ?, 'local-demo', 0, ?)",
                (row["phone"], body, _now()),
            )
            return {"ok": True, "purpose": purpose, "phone_hint": _mask_phone(row["phone"]), "local_code": code,
                    "note": "SMS simulado en local: usa el código mostrado. En internet se envía a tu teléfono."}

    def account_2fa_verify(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos de verificación inválidos.")
        with self._lock, self._conn() as conn:
            account = self._consume_challenge(conn, data.get("challenge_token") or "")
            code = str(data.get("code") or "").strip()
            if (account["two_factor_method"] or "totp") == "sms":
                if not self._check_pending_code(conn, account, "login_sms", code):
                    raise ValidationError("Código SMS incorrecto o expirado.")
                self._clear_pending_code(conn, account["id"])
                account = conn.execute("SELECT * FROM accounts WHERE id = ?", (account["id"],)).fetchone()
            else:
                account = self._check_second_factor(conn, account, code)
            conn.execute("DELETE FROM login_challenges WHERE account_id = ?", (account["id"],))
            payload = self._account_payload(conn, account)
            payload["two_factor_verified"] = True
            return payload

    def account_2fa_setup(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            if row["two_factor_enabled"]:
                raise ValidationError("La verificación en 2 pasos ya está activada. Desactívala primero para generar una nueva clave.")
            secret = _new_totp_secret()
            conn.execute("UPDATE accounts SET totp_secret = ?, updated_at = ? WHERE id = ?", (secret, _now(), row["id"]))
            issuer = "Forja"
            label = urllib.parse.quote(f"{issuer}:{row['email']}")
            otpauth = f"otpauth://totp/{label}?secret={secret}&issuer={issuer}&digits=6&period=30"
            return {"ok": True, "secret": secret, "otpauth_url": otpauth, "digits": 6, "period": 30,
                    "note": "Añade esta clave en Google Authenticator, Aegis, 1Password o similar y luego escribe el código de 6 dígitos para activar."}

    def account_2fa_enable(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        code = str(data.get("code") or "").strip()
        method = str(data.get("method") or "totp").strip().lower()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            if row["two_factor_enabled"]:
                raise ValidationError("La verificación en 2 pasos ya está activada.")
            if method == "sms":
                if not row["phone"] or not row["phone_verified"]:
                    raise ValidationError("Verifica tu número de teléfono antes de activar 2FA por SMS.")
                if not self._check_pending_code(conn, row, "enable_sms", code):
                    raise ValidationError("Código SMS incorrecto o expirado. Pide uno nuevo.")
                conn.execute(
                    "UPDATE accounts SET two_factor_enabled = 1, two_factor_method = 'sms', totp_secret = '', recovery_codes = '[]', updated_at = ? WHERE id = ?",
                    (_now(), row["id"]),
                )
                self._clear_pending_code(conn, row["id"])
                row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
                payload = self._account_payload(conn, row)
                payload["message"] = "Verificación en 2 pasos por SMS activada. Al iniciar sesión te pedirá un código enviado a tu teléfono."
                return payload
            if method != "totp":
                raise ValidationError("Método de 2FA inválido.")
            if not row["totp_secret"]:
                raise ValidationError("Primero genera la clave de verificación.")
            if not _verify_totp(row["totp_secret"], code):
                raise ValidationError("Código incorrecto. Revisa la hora de tu dispositivo y vuelve a intentar.")
            recovery_plain = []
            for _ in range(8):
                raw = secrets.token_hex(4).upper()
                recovery_plain.append(f"{raw[:4]}-{raw[4:]}")
            hashed = json.dumps([_recovery_hash(c) for c in recovery_plain])
            conn.execute("UPDATE accounts SET two_factor_enabled = 1, two_factor_method = 'totp', recovery_codes = ?, updated_at = ? WHERE id = ?",
                         (hashed, _now(), row["id"]))
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            payload = self._account_payload(conn, row)
            payload["recovery_codes"] = recovery_plain
            payload["note"] = "Guarda estos códigos de recuperación en un lugar seguro. Cada uno sirve una sola vez."
            return payload

    def account_2fa_disable(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        password = str(data.get("password") or "")
        code = str(data.get("code") or "").strip()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            if not row["two_factor_enabled"]:
                return self._account_payload(conn, row)
            if not _verify_password(password, row["password_hash"]):
                raise ValidationError("Contraseña incorrecta.")
            if (row["two_factor_method"] or "totp") == "sms":
                if not self._check_pending_code(conn, row, "disable_sms", code):
                    raise ValidationError("Código SMS incorrecto o expirado.")
            else:
                self._check_second_factor(conn, row, code)
            conn.execute("UPDATE accounts SET two_factor_enabled = 0, two_factor_method = 'totp', totp_secret = '', recovery_codes = '[]', updated_at = ? WHERE id = ?",
                         (_now(), row["id"]))
            self._clear_pending_code(conn, row["id"])
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            payload = self._account_payload(conn, row)
            payload["note"] = "Verificación en 2 pasos desactivada."
            return payload

    def account_me(self, token: str) -> dict[str, Any]:
        token = str(token or "").strip()
        if not token:
            raise ValidationError("Falta el token de la cuenta.")
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida o expiró. Vuelve a entrar con tu correo.")
            return self._account_payload(conn, row)

    def library_action(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        slug = str(data.get("app_slug") or "").strip()
        action = str(data.get("action") or "add").strip().lower()
        if action not in ("add", "remove", "wishlist", "toggle"):
            raise ValidationError("Acción inválida.")
        with self._lock, self._conn() as conn:
            acc = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if acc is None:
                raise NotFoundError("La sesión no es válida.")
            if conn.execute("SELECT 1 FROM apps WHERE slug = ? AND status = 'publicada'", (slug,)).fetchone() is None:
                raise NotFoundError("La app no existe en Forja.")
            existing = conn.execute("SELECT id FROM library WHERE account_id = ? AND app_slug = ? AND kind = 'wishlist'", (acc["id"], slug)).fetchone()
            if action in ("remove",) or (action == "toggle" and existing is not None):
                conn.execute("DELETE FROM library WHERE account_id = ? AND app_slug = ? AND kind = 'wishlist'", (acc["id"], slug))
            elif action in ("add", "wishlist", "toggle") and existing is None:
                conn.execute(
                    "INSERT INTO library(account_id, app_slug, kind, created_at) VALUES (?, ?, 'wishlist', ?)",
                    (acc["id"], slug, _now()),
                )
            return self._account_payload(conn, acc)

    def _deliver_receipt(self, email_id: int) -> dict[str, Any]:
        """Envía el recibo por Gmail si está configurado; si falla, lo deja en la bandeja local."""
        adapter = payments.GmailAdapter()
        if not adapter.configured:
            return {"queued": True, "sent": False, "provider": "local-demo"}
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM email_outbox WHERE id = ?", (int(email_id),)).fetchone()
        if row is None:
            return {"queued": False, "sent": False, "provider": "local-demo", "error": "No se encontró el correo en la bandeja."}
        try:
            adapter.send_email(row["to_email"], row["subject"], row["body"], payments.text_to_html(row["body"]))
        except payments.PaymentError as exc:
            return {"queued": True, "sent": False, "provider": "local-demo", "error": str(exc)}
        with self._lock, self._conn() as conn:
            conn.execute("UPDATE email_outbox SET provider = 'gmail', sent = 1 WHERE id = ?", (int(email_id),))
        return {"queued": True, "sent": True, "provider": "gmail"}

    def payments_status(self) -> dict[str, Any]:
        """Estado de pagos reales y Gmail, sin exponer nunca claves."""
        status = payments.gateway_status()
        status["commission"] = {
            "base_pct": round(BASE_COMMISSION_BPS / 100.0, 2),
            "min_pct": round(MIN_COMMISSION_BPS / 100.0, 2),
            "free_apps_pct": 0.0,
            "schedule": [
                {"apps": 0, "pct": 5.0}, {"apps": 1, "pct": 4.0}, {"apps": 2, "pct": 3.0},
                {"apps": 3, "pct": 2.0}, {"apps": 4, "pct": 1.0}, {"apps": 5, "pct": 0.5},
            ],
            "note": "La comisión de Forja se calcula por desarrollador y app; la comisión de la pasarela la cobra Stripe o Mercado Pago aparte.",
        }
        status["flow"] = {
            "checkout": "POST /api/payments/checkout",
            "order": "GET /api/payments/order?token=...&reference=...",
            "webhooks": ["POST /api/payments/webhook/stripe", "POST /api/payments/webhook/mercadopago"],
            "status": "GET /api/payments/status",
        }
        return status

    @staticmethod
    def _order_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "reference": row["reference"], "app_slug": row["app_slug"], "kind": row["kind"],
            "addon_key": row["addon_key"], "provider": row["provider"], "status": row["status"],
            "amount_cents": int(row["amount_cents"] or 0), "currency": row["currency"],
            "commission_bps": int(row["commission_bps"] or 0),
            "commission_pct": round(int(row["commission_bps"] or 0) / 100.0, 2),
            "fee_cents": int(row["fee_cents"] or 0), "payout_cents": int(row["payout_cents"] or 0),
            "checkout_url": row["checkout_url"], "provider_payment_id": row["provider_payment_id"],
            "created_at": row["created_at"], "updated_at": row["updated_at"], "paid_at": row["paid_at"],
        }

    def create_payment_checkout(self, data: dict[str, Any]) -> dict[str, Any]:
        """Crea una orden local y una sesión/preferencia real en Stripe o Mercado Pago."""
        if not isinstance(data, dict):
            raise ValidationError("Datos de pago inválidos.")
        token = str(data.get("token") or "").strip()
        slug = str(data.get("app_slug") or "").strip()
        provider = str(data.get("provider") or "").strip().lower()
        if provider in ("mp", "mercado_pago", "mercado-pago"):
            provider = "mercadopago"
        if provider not in ("stripe", "mercadopago"):
            raise ValidationError("Elige un método de pago real: Stripe o Mercado Pago.")
        kind = str(data.get("kind") or ("addon" if data.get("addon_key") else "app")).strip().lower()
        if kind not in ("app", "addon"):
            raise ValidationError("Tipo de compra inválido.")
        addon_key = str(data.get("addon_key") or "ai").strip().lower()[:20] or "ai"
        now = _now()
        with self._lock, self._conn() as conn:
            acc = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if acc is None:
                raise NotFoundError("Inicia sesión con tu correo para pagar y guardar tus apps.")
            ar = conn.execute("SELECT * FROM apps WHERE slug = ? AND status = 'publicada'", (slug,)).fetchone()
            if ar is None:
                raise NotFoundError("La app no existe en Forja.")
            rating, cnt = self._rating_summary(conn, slug)
            app = self._app_dict(ar, rating=rating, reviews_count=cnt)
            is_own = (
                ((acc["role"] or "user") == "owner")
                or (bool(acc["developer_mode"]) and str(acc["developer_name"] or "").strip().lower() == str(ar["developer"] or "").strip().lower())
            )
            if kind == "app":
                if is_own:
                    raise ValidationError("Esta app es tuya: descárgala gratis sin pago.")
                if int(app["final_price_cents"]) <= 0:
                    raise ValidationError("Esta app es gratuita: añádela directo a tu biblioteca sin pago.")
                if conn.execute("SELECT 1 FROM library WHERE account_id = ? AND app_slug = ? AND kind = 'owned'", (acc["id"], slug)).fetchone() is not None:
                    raise ValidationError("Ya tienes esta app en tu biblioteca.")
                amount = int(app["final_price_cents"])
                title = app["name"]
                description = f"Compra de {app['name']} en Forja"
            else:
                addon_price = int(ar["addon_price_cents"] or 0)
                if addon_price <= 0 or not ar["addon_name"]:
                    raise ValidationError("Esta app no tiene un módulo de pago.")
                if conn.execute("SELECT 1 FROM addons WHERE account_id = ? AND app_slug = ? AND addon_key = ?",
                                (acc["id"], slug, addon_key)).fetchone() is not None:
                    raise ValidationError("Ya tienes este módulo activado.")
                amount = addon_price
                title = f"{app['name']} · {ar['addon_name']}"
                description = f"Módulo {ar['addon_name']} para {app['name']}"
            bps = int(ar["commission_bps"] or 0)
            fee = int(round(amount * bps / 10000.0)) if amount > 0 else 0
            payout = max(0, amount - fee)
            cursor = conn.execute(
                "INSERT INTO payment_orders(reference, account_id, app_slug, kind, addon_key, provider, amount_cents, currency, "
                "commission_bps, fee_cents, payout_cents, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'MXN', ?, ?, ?, 'pending', ?, ?)",
                (f"PEND-{secrets.token_hex(8)}", acc["id"], slug, kind, addon_key if kind == "addon" else "",
                 provider, amount, bps, fee, payout, now, now),
            )
            order_id = int(cursor.lastrowid)
            reference = f"FJ-{dt.datetime.now().strftime('%y%m%d')}-{secrets.token_hex(3).upper()}"
            while conn.execute("SELECT 1 FROM payment_orders WHERE reference = ?", (reference,)).fetchone() is not None:
                reference = f"FJ-{dt.datetime.now().strftime('%y%m%d')}-{secrets.token_hex(3).upper()}"
            conn.execute("UPDATE payment_orders SET reference = ? WHERE id = ?", (reference, order_id))
            buyer_email = acc["email"]
            app_name = app["name"]
        adapter = payments.StripeAdapter() if provider == "stripe" else payments.MercadoPagoAdapter()
        try:
            result = adapter.create_checkout(
                reference=reference, amount_cents=amount, title=title,
                customer_email=buyer_email, description=description, currency="MXN",
                metadata={"app_slug": slug, "kind": kind, "addon_key": addon_key if kind == "addon" else ""},
            )
        except Exception:
            with self._lock, self._conn() as conn:
                conn.execute("UPDATE payment_orders SET status = 'failed', updated_at = ? WHERE id = ?", (_now(), order_id))
            raise
        session_id = str(result.get("session_id") or result.get("preference_id") or "")
        checkout_url = str(result.get("checkout_url") or "")
        with self._lock, self._conn() as conn:
            conn.execute(
                "UPDATE payment_orders SET checkout_url = ?, provider_session_id = ?, updated_at = ? WHERE id = ?",
                (checkout_url, session_id, _now(), order_id),
            )
            order = conn.execute("SELECT * FROM payment_orders WHERE id = ?", (order_id,)).fetchone()
        return {
            "ok": True, "order": self._order_dict(order),
            "checkout_url": checkout_url, "reference": reference, "provider": provider,
            "app": {"slug": slug, "name": app_name}, "kind": kind,
            "note": "Completa el pago en la pasarela. Al confirmarse el webhook se genera tu licencia y se envía el recibo.",
        }

    def payment_order_status(self, token: str, reference: str) -> dict[str, Any]:
        token = str(token or "").strip()
        reference = str(reference or "").strip()
        if not reference:
            raise ValidationError("Indica la referencia de la orden.")
        with self._lock, self._conn() as conn:
            acc = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if acc is None:
                raise NotFoundError("La sesión no es válida.")
            row = conn.execute(
                "SELECT * FROM payment_orders WHERE reference = ? AND account_id = ?",
                (reference, acc["id"]),
            ).fetchone()
            if row is None:
                raise NotFoundError("La orden de pago no existe.")
            purchase_row = conn.execute("SELECT * FROM purchases WHERE reference = ? AND account_id = ? ORDER BY id DESC LIMIT 1",
                                        (reference, acc["id"])).fetchone()
            purchase = None
            if purchase_row is not None:
                purchase = dict(purchase_row)
                try:
                    purchase["receipt"] = json.loads(purchase_row["receipt_json"] or "{}")
                except Exception:
                    purchase["receipt"] = {}
                purchase.pop("receipt_json", None)
        return {"ok": True, "order": self._order_dict(row), "purchase": purchase}

    def _fulfill_paid_order(self, conn: sqlite3.Connection, order: sqlite3.Row, payment_id: str) -> dict[str, Any]:
        acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (order["account_id"],)).fetchone()
        ar = conn.execute("SELECT * FROM apps WHERE slug = ?", (order["app_slug"],)).fetchone()
        if acc is None or ar is None:
            raise NotFoundError("La cuenta o la app de la orden ya no existen.")
        slug = order["app_slug"]
        rating, cnt = self._rating_summary(conn, slug)
        app = self._app_dict(ar, rating=rating, reviews_count=cnt)
        now = _now()
        reference = order["reference"]
        provider = order["provider"]
        amount = int(order["amount_cents"] or 0)
        fee = int(order["fee_cents"] or 0)
        payout = int(order["payout_cents"] or 0)
        bps = int(order["commission_bps"] or 0)
        currency = order["currency"] or "MXN"
        provider_label = "Stripe" if provider == "stripe" else "Mercado Pago"
        addon_payload = None
        if order["kind"] == "addon":
            addon_key = order["addon_key"] or "ai"
            license_key = self._make_ai_addon_code()
            receipt = {
                "reference": reference, "app": f"{app['name']} · {ar['addon_name']}", "app_slug": slug,
                "developer": app["developer"], "buyer_email": acc["email"], "buyer_name": acc["name"],
                "amount_cents": amount, "fee_cents": fee, "payout_cents": payout, "commission_bps": bps,
                "currency": currency, "license_key": license_key, "provider": provider,
                "payment_id": str(payment_id or ""), "date": now, "addon_name": ar["addon_name"],
                "addon_key": addon_key,
                "note": f"Pago confirmado con {provider_label}. Recibo automático generado por Forja.",
            }
            cur = conn.execute(
                "INSERT INTO purchases(account_id, app_slug, amount_cents, fee_cents, payout_cents, commission_bps, provider, reference, license_key, receipt_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (acc["id"], slug, amount, fee, payout, bps, provider, reference, license_key,
                 json.dumps(receipt, ensure_ascii=False), now),
            )
            pid = int(cur.lastrowid)
            conn.execute(
                "INSERT OR IGNORE INTO addons(account_id, app_slug, addon_key, license_key, created_at) VALUES (?, ?, ?, ?, ?)",
                (acc["id"], slug, addon_key, license_key, now),
            )
            conn.execute(
                "INSERT OR IGNORE INTO library(account_id, app_slug, kind, license_key, created_at) VALUES (?, ?, 'owned', ?, ?)",
                (acc["id"], slug, f"FORJA-{slug[:8].upper()}-{secrets.token_hex(4).upper()}", now),
            )
            subject = f"Tu módulo {ar['addon_name']} para {app['name']} ({reference})"
            body = (
                f"Hola {acc['name']},\n\n"
                f"Pago confirmado con {provider_label}. Gracias por tu compra en Forja.\n\n"
                f"App: {app['name']}\n"
                f"Módulo: {ar['addon_name']}\n"
                f"Importe: ${amount / 100:.2f} {currency}\n"
                f"Referencia: {reference}\n"
                f"Código de activación: {license_key}\n"
                f"Fecha: {now}\n\n"
                f"Para activarlo: abre Brawlhalla Coach → Ajustes IA → «Activar Análisis con IA» y pega el código.\n"
                f"— Forja · Creado por LuisTheKing"
            )
            addon_payload = {"app_slug": slug, "addon_key": addon_key, "name": ar["addon_name"], "license_key": license_key}
        else:
            license_key = f"FORJA-{slug[:8].upper()}-{secrets.token_hex(4).upper()}"
            receipt = {
                "reference": reference, "app": app["name"], "app_slug": slug, "developer": app["developer"],
                "buyer_email": acc["email"], "buyer_name": acc["name"], "amount_cents": amount,
                "fee_cents": fee, "payout_cents": payout, "commission_bps": bps, "currency": currency,
                "license_key": license_key, "provider": provider, "payment_id": str(payment_id or ""),
                "discount_pct": app["discount_pct_effective"], "date": now, "is_developer_copy": False,
                "note": f"Pago confirmado con {provider_label}. Recibo automático generado por Forja.",
            }
            cur = conn.execute(
                "INSERT INTO purchases(account_id, app_slug, amount_cents, fee_cents, payout_cents, commission_bps, provider, reference, license_key, receipt_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (acc["id"], slug, amount, fee, payout, bps, provider, reference, license_key,
                 json.dumps(receipt, ensure_ascii=False), now),
            )
            pid = int(cur.lastrowid)
            conn.execute(
                "INSERT OR IGNORE INTO library(account_id, app_slug, kind, license_key, created_at) VALUES (?, ?, 'owned', ?, ?)",
                (acc["id"], slug, license_key, now),
            )
            conn.execute("DELETE FROM library WHERE account_id = ? AND app_slug = ? AND kind = 'wishlist'", (acc["id"], slug))
            conn.execute("UPDATE apps SET sales_count = sales_count + 1 WHERE slug = ?", (slug,))
            subject = f"Tu compra en Forja: {app['name']} ({reference})"
            body = (
                f"Hola {acc['name']},\n\n"
                f"Pago confirmado con {provider_label}. Gracias por tu compra en Forja.\n\n"
                f"App: {app['name']} ({app['developer']})\n"
                f"Importe: ${amount / 100:.2f} {currency}\n"
                f"Referencia: {reference}\n"
                f"Licencia: {license_key}\n"
                f"Fecha: {now}\n\n"
                f"Guarda este correo como comprobante. Puedes restaurar tus apps iniciando sesión con {acc['email']}.\n"
                f"— Forja · Creado por LuisTheKing"
            )
        email_cur = conn.execute(
            "INSERT INTO email_outbox(to_email, subject, body, provider, sent, created_at) VALUES (?, ?, ?, 'local-demo', 0, ?)",
            (acc["email"], subject, body, now),
        )
        email_id = int(email_cur.lastrowid)
        return {
            "purchase": {
                "id": pid, "reference": reference, "license_key": license_key,
                "amount_cents": amount, "fee_cents": fee, "payout_cents": payout,
                "provider": provider, "receipt": receipt,
            },
            "addon": addon_payload,
            "email_id": email_id,
            "email_queued": {"to": acc["email"], "subject": subject, "body": body},
        }

    def handle_payment_webhook(self, provider: str, payload: bytes | str, headers: dict[str, Any] | None = None,
                               query: dict[str, Any] | None = None) -> dict[str, Any]:
        """Procesa webhooks de Stripe/Mercado Pago de forma idempotente y entrega el recibo."""
        provider = str(provider or "").strip().lower()
        if provider not in ("stripe", "mercadopago"):
            raise ValidationError("Pasarela de pago desconocida.")
        adapter = payments.StripeAdapter() if provider == "stripe" else payments.MercadoPagoAdapter()
        event = adapter.verify_webhook(payload, headers or {}, query or {})
        status = str(event.get("status") or "ignored")
        if status == "ignored":
            return {"ok": True, "ignored": True, "provider": provider, "event_type": event.get("type") or "",
                    "status": "ignored"}
        reference = str(event.get("reference") or "").strip()
        if not reference:
            raise ValidationError("El webhook no incluye la referencia de la compra.")
        event_id = str(event.get("event_id") or "")[:240]
        now = _now()
        fulfillment = None
        result: dict[str, Any] = {"ok": True, "provider": provider, "reference": reference,
                                  "event_id": event_id, "event_type": event.get("type") or ""}
        with self._lock, self._conn() as conn:
            order = conn.execute("SELECT * FROM payment_orders WHERE reference = ?", (reference,)).fetchone()
            if order is None:
                raise NotFoundError("La orden de pago no existe.")
            if order["provider"] != provider:
                raise ValidationError("La pasarela del webhook no coincide con la orden.")
            order_status = str(order["status"] or "")
            event_status = status
            if event_status == "paid":
                amount = event.get("amount_cents")
                if amount is not None and int(amount) != int(order["amount_cents"] or 0):
                    raise ValidationError("El monto confirmado por la pasarela no coincide con la orden.")
                currency = str(event.get("currency") or "").upper()
                if currency and str(order["currency"] or "").upper() and currency != str(order["currency"]).upper():
                    raise ValidationError("La moneda confirmada por la pasarela no coincide con la orden.")
            cur_event = conn.execute(
                "INSERT OR IGNORE INTO payment_events(provider, event_id, reference, status, created_at) VALUES (?, ?, ?, ?, ?)",
                (provider, event_id, reference, event_status, now),
            )
            if int(cur_event.rowcount or 0) == 0:
                return {"ok": True, "duplicate": True, "status": order_status, "reference": reference,
                        "provider": provider, "message": "Evento ya procesado."}
            if order_status == "paid":
                result.update({"duplicate": True, "status": "paid", "message": "La orden ya estaba pagada."})
                return result
            if event_status == "paid":
                conn.execute(
                    "UPDATE payment_orders SET status = 'paid', provider_payment_id = ?, paid_at = ?, updated_at = ? WHERE id = ?",
                    (str(event.get("payment_id") or ""), now, now, order["id"]),
                )
                order_paid = conn.execute("SELECT * FROM payment_orders WHERE id = ?", (order["id"],)).fetchone()
                fulfillment = self._fulfill_paid_order(conn, order_paid, str(event.get("payment_id") or ""))
                result.update({"status": "paid"})
            elif event_status in ("failed", "cancelled"):
                if order_status == "pending":
                    conn.execute("UPDATE payment_orders SET status = 'failed', updated_at = ? WHERE id = ?", (now, order["id"]))
                result.update({"status": "failed" if order_status == "pending" else order_status})
            elif event_status == "refunded":
                conn.execute("UPDATE payment_orders SET status = 'refunded', updated_at = ? WHERE id = ?", (now, order["id"]))
                result.update({"status": "refunded"})
            else:
                result.update({"status": order_status})
        if fulfillment is not None:
            delivery = self._deliver_receipt(fulfillment["email_id"])
            email_queued = dict(fulfillment["email_queued"])
            email_queued.update(delivery)
            result["purchase"] = fulfillment["purchase"]
            result["email_queued"] = email_queued
            if fulfillment.get("addon"):
                result["addon"] = fulfillment["addon"]
        return result

    def purchase_app(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos de compra inválidos.")
        token = str(data.get("token") or "").strip()
        slug = str(data.get("app_slug") or "").strip()
        provider = _text(data.get("provider") or "local-demo", "método de pago", max_len=30)
        with self._lock, self._conn() as conn:
            acc = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if acc is None:
                raise NotFoundError("Inicia sesión con tu correo para comprar y guardar tus apps.")
            ar = conn.execute("SELECT * FROM apps WHERE slug = ? AND status = 'publicada'", (slug,)).fetchone()
            if ar is None:
                raise NotFoundError("La app no existe en Forja.")
            if conn.execute("SELECT 1 FROM library WHERE account_id = ? AND app_slug = ? AND kind = 'owned'", (acc["id"], slug)).fetchone() is not None:
                raise ValidationError("Ya tienes esta app en tu biblioteca.")
            rating, cnt = self._rating_summary(conn, slug)
            app = self._app_dict(ar, rating=rating, reviews_count=cnt)
            is_own = (
                ((acc["role"] or "user") == "owner")
                or (bool(acc["developer_mode"]) and str(acc["developer_name"] or "").strip().lower() == str(ar["developer"] or "").strip().lower())
            )
            if is_own:
                amount = 0
                bps = 0
                fee = 0
                payout = 0
            else:
                amount = int(app["final_price_cents"])
                bps = int(ar["commission_bps"] or 0)
                fee = int(round(amount * bps / 10000.0)) if amount > 0 else 0
                payout = max(0, amount - fee)
            now = _now()
            license_key = (f"FORJA-DEV-{slug[:8].upper()}-{secrets.token_hex(4).upper()}" if is_own
                           else f"FORJA-{slug[:8].upper()}-{secrets.token_hex(4).upper()}")
            reference = f"FJ-{dt.datetime.now().strftime('%y%m%d')}-{secrets.token_hex(3).upper()}"
            receipt = {
                "reference": reference, "app": app["name"], "app_slug": slug, "developer": app["developer"],
                "buyer_email": acc["email"], "buyer_name": acc["name"], "amount_cents": amount,
                "fee_cents": fee, "payout_cents": payout, "commission_bps": bps,
                "currency": "MXN", "license_key": license_key, "provider": provider,
                "discount_pct": app["discount_pct_effective"], "date": now,
                "is_developer_copy": is_own,
                "note": ("Descarga de desarrollador: sin costo, acceso directo a tu propia app." if is_own else
                         "Comprobante local de demostración. El cobro real se hace con Mercado Pago/Clip/Stripe y el recibo se envía por Gmail."),
            }
            cur = conn.execute(
                "INSERT INTO purchases(account_id, app_slug, amount_cents, fee_cents, payout_cents, commission_bps, provider, reference, license_key, receipt_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (acc["id"], slug, amount, fee, payout, bps, provider, reference, license_key, json.dumps(receipt, ensure_ascii=False), now),
            )
            pid = int(cur.lastrowid)
            conn.execute(
                "INSERT INTO library(account_id, app_slug, kind, license_key, created_at) VALUES (?, ?, 'owned', ?, ?)",
                (acc["id"], slug, license_key, now),
            )
            conn.execute("DELETE FROM library WHERE account_id = ? AND app_slug = ? AND kind = 'wishlist'", (acc["id"], slug))
            if not is_own:
                conn.execute("UPDATE apps SET sales_count = sales_count + 1 WHERE slug = ?", (slug,))
            subject = (f"Acceso de desarrollador: {app['name']} ({reference})" if is_own else f"Tu compra en Forja: {app['name']} ({reference})")
            body = (
                f"Hola {acc['name']},\n\n"
                f"{'Acceso de desarrollador (sin costo) a tu app en Forja.' if is_own else 'Gracias por tu compra en Forja.'}\n\n"
                f"App: {app['name']} ({app['developer']})\n"
                f"Importe: ${amount / 100:.2f} MXN\n"
                f"Referencia: {reference}\n"
                f"Licencia: {license_key}\n"
                f"Fecha: {now}\n\n"
                f"Guarda este correo como comprobante. Puedes restaurar tus apps iniciando sesión con {acc['email']}.\n"
                f"— Forja · Creado por LuisTheKing"
            )
            email_cur = conn.execute(
                "INSERT INTO email_outbox(to_email, subject, body, provider, sent, created_at) VALUES (?, ?, ?, 'local-demo', 0, ?)",
                (acc["email"], subject, body, now),
            )
            email_id = int(email_cur.lastrowid)
            payload = self._account_payload(conn, conn.execute("SELECT * FROM accounts WHERE id = ?", (acc["id"],)).fetchone())
            payload["purchase"] = {
                "id": pid, "reference": reference, "license_key": license_key,
                "amount_cents": amount, "fee_cents": fee, "payout_cents": payout, "receipt": receipt,
            }
            payload["email_queued"] = {"to": acc["email"], "subject": subject, "body": body}
        delivery = self._deliver_receipt(email_id)
        payload["email_queued"].update(delivery)
        for item in payload.get("outbox") or []:
            if item.get("id") == email_id:
                item["provider"] = delivery.get("provider", item.get("provider"))
                item["sent"] = 1 if delivery.get("sent") else item.get("sent", 0)
        return payload

    @staticmethod
    def _make_ai_addon_code() -> str:
        nonce = secrets.token_hex(4).upper()
        sig = hmac.new(AI_ADDON_SECRET.encode("utf-8"), f"brawlhalla-ai-v1:{nonce}".encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        return f"BHIA-{nonce}-{sig}"

    def purchase_addon(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos de compra inválidos.")
        token = str(data.get("token") or "").strip()
        slug = str(data.get("app_slug") or "").strip()
        addon_key = str(data.get("addon_key") or "ai").strip().lower()[:20] or "ai"
        with self._lock, self._conn() as conn:
            acc = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if acc is None:
                raise NotFoundError("Inicia sesión con tu correo para comprar el módulo.")
            ar = conn.execute("SELECT * FROM apps WHERE slug = ? AND status = 'publicada'", (slug,)).fetchone()
            if ar is None:
                raise NotFoundError("La app no existe en Forja.")
            addon_price = int(ar["addon_price_cents"] or 0)
            if addon_price <= 0 or not ar["addon_name"]:
                raise ValidationError("Esta app no tiene un módulo de pago.")
            existing = conn.execute("SELECT 1 FROM addons WHERE account_id = ? AND app_slug = ? AND addon_key = ?",
                                    (acc["id"], slug, addon_key)).fetchone()
            if existing is not None:
                raise ValidationError("Ya tienes este módulo activado.")
            rating, cnt = self._rating_summary(conn, slug)
            app = self._app_dict(ar, rating=rating, reviews_count=cnt)
            amount = addon_price
            bps = int(ar["commission_bps"] or 0)
            fee = int(round(amount * bps / 10000.0)) if amount > 0 else 0
            payout = max(0, amount - fee)
            now = _now()
            license_key = self._make_ai_addon_code()
            reference = f"FJ-{dt.datetime.now().strftime('%y%m%d')}-{secrets.token_hex(3).upper()}"
            receipt = {
                "reference": reference, "app": f"{app['name']} · {ar['addon_name']}", "app_slug": slug,
                "developer": app["developer"], "buyer_email": acc["email"], "buyer_name": acc["name"],
                "amount_cents": amount, "fee_cents": fee, "payout_cents": payout, "commission_bps": bps,
                "currency": "MXN", "license_key": license_key, "provider": "local-demo", "date": now,
                "addon_name": ar["addon_name"], "addon_key": addon_key,
                "note": "Código de activación para el módulo de pago. En Brawlhalla Coach ve a Ajustes IA → Activar Análisis con IA.",
            }
            cur = conn.execute(
                "INSERT INTO purchases(account_id, app_slug, amount_cents, fee_cents, payout_cents, commission_bps, provider, reference, license_key, receipt_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (acc["id"], slug, amount, fee, payout, bps, "local-demo", reference, license_key, json.dumps(receipt, ensure_ascii=False), now),
            )
            pid = int(cur.lastrowid)
            conn.execute(
                "INSERT INTO addons(account_id, app_slug, addon_key, license_key, created_at) VALUES (?, ?, ?, ?, ?)",
                (acc["id"], slug, addon_key, license_key, now),
            )
            conn.execute(
                "INSERT OR IGNORE INTO library(account_id, app_slug, kind, license_key, created_at) VALUES (?, ?, 'owned', ?, ?)",
                (acc["id"], slug, f"FORJA-{slug[:8].upper()}-{secrets.token_hex(4).upper()}", now),
            )
            subject = f"Tu módulo {ar['addon_name']} para {app['name']} ({reference})"
            body = (
                f"Hola {acc['name']},\n\n"
                f"Gracias por tu compra en Forja.\n\n"
                f"App: {app['name']}\n"
                f"Módulo: {ar['addon_name']}\n"
                f"Importe: ${amount / 100:.2f} MXN\n"
                f"Referencia: {reference}\n"
                f"Código de activación: {license_key}\n"
                f"Fecha: {now}\n\n"
                f"Para activarlo: abre Brawlhalla Coach → Ajustes IA → «Activar Análisis con IA» y pega el código.\n"
                f"— Forja · Creado por LuisTheKing"
            )
            email_cur = conn.execute(
                "INSERT INTO email_outbox(to_email, subject, body, provider, sent, created_at) VALUES (?, ?, ?, 'local-demo', 0, ?)",
                (acc["email"], subject, body, now),
            )
            email_id = int(email_cur.lastrowid)
            payload = self._account_payload(conn, conn.execute("SELECT * FROM accounts WHERE id = ?", (acc["id"],)).fetchone())
            payload["purchase"] = {
                "id": pid, "reference": reference, "license_key": license_key,
                "amount_cents": amount, "fee_cents": fee, "payout_cents": payout, "receipt": receipt,
            }
            payload["addon"] = {"app_slug": slug, "addon_key": addon_key, "name": ar["addon_name"], "license_key": license_key}
            payload["email_queued"] = {"to": acc["email"], "subject": subject, "body": body}
        delivery = self._deliver_receipt(email_id)
        payload["email_queued"].update(delivery)
        for item in payload.get("outbox") or []:
            if item.get("id") == email_id:
                item["provider"] = delivery.get("provider", item.get("provider"))
                item["sent"] = 1 if delivery.get("sent") else item.get("sent", 0)
        return payload

    def update_developer_app(self, slug: str, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM apps WHERE slug = ?", (slug,)).fetchone()
            if row is None:
                raise NotFoundError("La app no existe en Forja.")
            if token:
                acc = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
                if acc is None:
                    raise ValidationError("La sesión no es válida. Vuelve a iniciar sesión.")
                if not acc["developer_mode"] or not acc["developer_name"]:
                    raise ValidationError("Activa el modo desarrollador para editar apps.")
                developer = str(acc["developer_name"])
            else:
                developer = _text(data.get("developer") or "", "desarrollador", max_len=80, required=True)
            if str(row["developer"]).strip().lower() != developer.strip().lower():
                raise ValidationError("Solo el desarrollador de la app puede editarla.")
            changes: dict[str, Any] = {}
            if "summary" in data:
                changes["summary"] = _text(data.get("summary"), "resumen", max_len=200)
            if "description" in data:
                changes["description"] = _text(data.get("description"), "descripción", max_len=1500)
            if "category" in data:
                cat = str(data.get("category") or "").strip().lower()
                if cat not in CATEGORIES:
                    raise ValidationError("Categoría inválida.")
                changes["category"] = cat
            if "platforms" in data:
                changes["platforms"] = json.dumps(_platforms(data.get("platforms")), ensure_ascii=False)
            if "price_cents" in data:
                changes["price_cents"] = _int(data.get("price_cents"), "precio", minimum=0, maximum=99_999_900)
            if "banner" in data:
                banner = str(data.get("banner") or "").strip()
                if banner and not _URL_OK_RE.match(banner):
                    raise ValidationError("El banner debe ser una URL https:// o una ruta local /...")
                changes["banner"] = banner[:500]
            if "accent" in data:
                accent = str(data.get("accent") or "").strip()
                if accent and not _ACCENT_RE.match(accent):
                    raise ValidationError("El color debe ser hexadecimal, por ejemplo #ea580c.")
                changes["accent"] = accent
            if "discount_pct" in data:
                changes["discount_pct"] = _int(data.get("discount_pct") or 0, "descuento", minimum=0, maximum=90)
            if "discount_ends_at" in data:
                ends = str(data.get("discount_ends_at") or "").strip()
                if ends and _parse_iso(ends) is None:
                    raise ValidationError("Fecha de fin de descuento inválida (usa fecha y hora ISO o déjala vacía).")
                changes["discount_ends_at"] = ends[:40]
            if "tags" in data:
                raw = data.get("tags")
                tags = [str(x).strip()[:24] for x in (raw.split(",") if isinstance(raw, str) else (raw or [])) if str(x).strip()]
                if len(tags) > 8:
                    raise ValidationError("Máximo 8 etiquetas.")
                changes["tags"] = json.dumps(tags, ensure_ascii=False)
            if "screenshots" in data:
                shots = [str(x).strip() for x in (data.get("screenshots") or []) if str(x).strip()]
                if len(shots) > 6:
                    raise ValidationError("Máximo 6 capturas.")
                for shot in shots:
                    if not _URL_OK_RE.match(shot):
                        raise ValidationError("Cada captura debe ser una URL https:// o ruta local /...")
                changes["screenshots"] = json.dumps([x[:500] for x in shots], ensure_ascii=False)
            if "trailer_url" in data:
                trailer = str(data.get("trailer_url") or "").strip()
                if trailer and not trailer.startswith("https://"):
                    raise ValidationError("El video debe ser una URL https://.")
                changes["trailer_url"] = trailer[:500]
            if changes:
                changes["updated_at"] = _now()
                sets = ", ".join(f"{k} = ?" for k in changes)
                conn.execute(f"UPDATE apps SET {sets} WHERE slug = ?", (*changes.values(), slug))
                if int(row["is_official"] or 0):
                    for official in OFFICIAL_APPS:
                        if official["slug"] == slug:
                            if "price_cents" in changes:
                                official["price_cents"] = changes["price_cents"]
                            if "summary" in changes:
                                official["summary"] = changes["summary"]
                            if "description" in changes:
                                official["description"] = changes["description"]
                            if "category" in changes:
                                official["category"] = changes["category"]
                            if "platforms" in changes:
                                official["platforms"] = json.loads(changes["platforms"])
        result = self.get_app(slug)
        result["ok"] = True
        result["updated_fields"] = sorted(k for k in changes if k != "updated_at")
        return result

    # ------------------------------------------------------------ submissions
    def list_submissions(self, limit: int = 30) -> dict[str, Any]:
        limit = max(1, min(100, int(limit)))
        with self._lock, self._conn() as conn:
            rows = conn.execute("SELECT * FROM submissions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return {"items": [self._submission_dict(r) for r in rows]}

    def submit_app(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos de envío inválidos.")
        name = _text(data.get("name"), "nombre de la app", max_len=80, required=True)
        token = str(data.get("token") or "").strip()
        if token:
            with self._lock, self._conn() as conn:
                acc = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if acc is None:
                raise ValidationError("La sesión no es válida. Vuelve a iniciar sesión.")
            if not acc["developer_mode"] or not acc["developer_name"]:
                raise ValidationError("Activa el modo desarrollador en Mi cuenta antes de publicar una app.")
            developer = str(acc["developer_name"])
        else:
            developer = _text(data.get("developer"), "desarrollador", max_len=80, required=True)
        summary = _text(data.get("summary") or "", "resumen", max_len=200)
        description = _text(data.get("description") or "", "descripción", max_len=1500)
        category = str(data.get("category") or "utilidad").strip().lower()
        if category not in CATEGORIES:
            raise ValidationError("Categoría inválida.")
        platforms = _platforms(data.get("platforms"))
        price_cents = _int(data.get("price_cents") or 0, "precio", minimum=0, maximum=99_999_900)
        monetize = bool(data.get("monetize", True))
        if not monetize:
            price_cents = 0
        version = _text(data.get("version") or "0.1.0", "versión", max_len=30) or "0.1.0"
        filename = os.path.basename(str(data.get("package_name") or "").strip())[:120]
        b64 = str(data.get("package_base64") or "").strip()
        if not b64:
            raise ValidationError("Adjunta el archivo de tu app (paquete).")
        if b64.startswith("data:"):
            b64 = b64.split(",", 1)[-1]
        try:
            raw = base64.b64decode(b64, validate=True)
        except Exception as exc:
            raise ValidationError("El archivo del paquete no es base64 válido.") from exc
        if not filename:
            filename = "paquete.zip" if raw[:2] == b"PK" else "paquete.bin"
        if len(raw) > MAX_PACKAGE_BYTES:
            raise ValidationError(f"El paquete supera el máximo de {MAX_PACKAGE_BYTES // (1024 * 1024)} MB.")
        scan = scan_package(filename, raw)
        status = {"limpio": "publicada", "revisar": "en_revision", "bloqueado": "rechazada"}[scan["status"]]
        now = _now()
        slug = _slugify(name)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        with self._lock, self._conn() as conn:
            existing_dev_apps = int(conn.execute(
                "SELECT COUNT(DISTINCT slug) FROM apps WHERE lower(trim(developer)) = lower(trim(?)) AND is_official = 0",
                (developer,),
            ).fetchone()[0])
            new_app_count = existing_dev_apps + 1
            effective_bps = effective_commission_bps(new_app_count, monetized=price_cents > 0)
            fee_cents = int(round(price_cents * effective_bps / 10000.0)) if price_cents > 0 else 0
            payout_cents = max(0, price_cents - fee_cents)
            base_slug = slug
            n = 2
            while conn.execute("SELECT 1 FROM apps WHERE slug = ?", (slug,)).fetchone() is not None:
                slug = f"{base_slug}-{n}"
                n += 1
            cur = conn.execute(
                "INSERT INTO submissions(name, slug, developer, summary, description, category, platforms, price_cents, "
                "version, package_name, package_size, package_sha256, scan_status, scan_json, fee_bps, gross_cents, "
                "fee_cents, payout_cents, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, slug, developer, summary, description, category, json.dumps(platforms, ensure_ascii=False),
                 price_cents, version, filename, len(raw), scan["sha256"], scan["status"],
                 json.dumps(scan, ensure_ascii=False), effective_bps, price_cents, fee_cents, payout_cents, status, now),
            )
            sub_id = int(cur.lastrowid)
            if status == "publicada":
                conn.execute(
                    "INSERT INTO apps(slug, name, developer, summary, description, category, platforms, price_cents, version, "
                    "logo, package_name, package_sha256, status, is_official, commission_bps, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, 'publicada', 0, ?, ?, ?)",
                    (slug, name, developer, summary, description, category, json.dumps(platforms, ensure_ascii=False),
                     price_cents, version, filename, scan["sha256"], effective_bps, now, now),
                )
                conn.execute(
                    "UPDATE apps SET commission_bps = ? WHERE lower(trim(developer)) = lower(trim(?)) AND is_official = 0",
                    (effective_bps, developer),
                )
            row = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()
        if scan["status"] == "limpio":
            (self.uploads_dir / f"{sub_id}-{slug}.bin").write_bytes(raw)
        result = self._submission_dict(row)
        result["ok"] = True
        result["published"] = status == "publicada"
        result["monetize"] = monetize
        result["developer_apps_after"] = new_app_count
        result["commission_pct"] = round(effective_bps / 100.0, 2)
        if result["published"]:
            result["app"] = self.get_app(slug)
        return result

    # ------------------------------------------------------------ reseñas / desarrollador / sistema
    def list_reviews(self, app_id: str, limit: int = 50) -> dict[str, Any]:
        app_id = str(app_id or "").strip()
        if not app_id:
            raise ValidationError("Indica la app.")
        limit = max(1, min(100, int(limit or 50)))
        with self._lock, self._conn() as conn:
            rows = conn.execute("SELECT * FROM reviews WHERE app_id = ? ORDER BY id DESC LIMIT ?", (app_id, limit)).fetchall()
            avg, cnt = self._rating_summary(conn, app_id)
        return {"app_id": app_id, "items": [dict(r) for r in rows], "rating": avg, "reviews_count": cnt}

    def add_review(self, app_id: str, data: dict[str, Any]) -> dict[str, Any]:
        app_id = str(app_id or "").strip()
        if not app_id:
            raise ValidationError("Indica la app.")
        if not isinstance(data, dict):
            raise ValidationError("Reseña inválida.")
        with self._lock, self._conn() as conn:
            if app_id not in [a["slug"] for a in conn.execute("SELECT slug FROM apps WHERE status = 'publicada'").fetchall()]:
                raise NotFoundError("La app no existe en Forja.")
            author = _text(data.get("author") or "Anónimo", "autor", max_len=60) or "Anónimo"
            rating = _int(data.get("rating"), "estrellas", minimum=1, maximum=5)
            comment = _text(data.get("comment") or "", "reseña", max_len=500)
            now = _now()
            cur = conn.execute(
                "INSERT INTO reviews(app_id, author, rating, comment, created_at) VALUES (?, ?, ?, ?, ?)",
                (app_id, author, rating, comment, now),
            )
            rid = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM reviews WHERE id = ?", (rid,)).fetchone()
            avg, cnt = self._rating_summary(conn, app_id)
        return {"ok": True, "review": dict(row), "rating": avg, "reviews_count": cnt}

    @staticmethod
    def _discount_suggestion(item: dict[str, Any]) -> dict[str, Any] | None:
        if int(item.get("price_cents") or 0) <= 0:
            return None
        if item.get("discount_active"):
            return {"pct": int(item["discount_pct"]), "active": True,
                    "text": f"Descuento activo del {int(item['discount_pct'])} % (hasta {item.get('discount_ends_at') or 'nuevo aviso'})."}
        sales = int(item.get("sales_count") or 0)
        rating = float(item.get("rating") or 0)
        reviews = int(item.get("reviews_count") or 0)
        if sales == 0 and reviews == 0:
            pct, reason = 30, "Aún no tiene ventas ni reseñas: un 30 % de descuento por 7 días ayuda a que los primeros usuarios la prueben."
        elif sales == 0:
            pct, reason = 20, "Tiene buenas reseñas pero pocas ventas: prueba 20 % por tiempo limitado para atraer compradores."
        elif rating >= 4.5:
            pct, reason = 15, "Está bien valorada: un 15 % en temporada de ofertas puede aumentar ventas sin devaluarla."
        else:
            pct, reason = 25, "Ventas iniciales: un 25 % de descuento temporal puede mejorar la conversión."
        return {"pct": pct, "active": False, "text": reason}

    def activate_developer(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        requested = _text(data.get("developer_name") or "", "nombre de desarrollador", max_len=80)
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("Inicia sesión con tu cuenta para activar el modo desarrollador.")
            if row["role"] == "owner":
                name = OWNER
            else:
                name = requested or (row["developer_name"] or "").strip() or (row["name"] or "").strip()
                if not name:
                    raise ValidationError("Escribe el nombre de desarrollador que quieres mostrar.")
                if name.strip().lower() == OWNER.lower():
                    raise ValidationError("Ese nombre de desarrollador está reservado para el dueño de Forja.")
                taken = conn.execute(
                    "SELECT 1 FROM accounts WHERE lower(trim(developer_name)) = lower(trim(?)) AND id <> ? AND developer_mode = 1",
                    (name, row["id"]),
                ).fetchone()
                if taken is not None:
                    raise ValidationError("Ese nombre de desarrollador ya está vinculado a otra cuenta.")
            conn.execute(
                "UPDATE accounts SET developer_mode = 1, developer_name = ?, updated_at = ? WHERE id = ?",
                (name, _now(), row["id"]),
            )
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            payload = self._account_payload(conn, row)
            payload["developer_activated"] = True
            return payload

    def deactivate_developer(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValidationError("Datos inválidos.")
        token = str(data.get("token") or "").strip()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida.")
            if row["role"] == "owner":
                raise ValidationError("La cuenta dueña de Forja siempre tiene el modo desarrollador activo.")
            conn.execute("UPDATE accounts SET developer_mode = 0, developer_name = '', updated_at = ? WHERE id = ?", (_now(), row["id"]))
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["id"],)).fetchone()
            return self._account_payload(conn, row)

    def developer_dashboard_for_token(self, token: str) -> dict[str, Any]:
        token = str(token or "").strip()
        if not token:
            raise ValidationError("Inicia sesión con tu cuenta para ver el modo desarrollador.")
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE token = ?", (token,)).fetchone()
            if row is None:
                raise NotFoundError("La sesión no es válida o expiró.")
            if not row["developer_mode"] or not row["developer_name"]:
                raise ValidationError("Tu cuenta aún no tiene el modo desarrollador activado. Actívalo desde Mi cuenta.")
            name = row["developer_name"]
            role = row["role"] or "user"
            email = row["email"]
        payload = self.developer_dashboard(name)
        payload["owner"] = role == "owner"
        payload["account"] = {"email": email, "name": name, "is_owner": role == "owner"}
        return payload

    def developer_dashboard(self, developer: str) -> dict[str, Any]:
        name = _text(developer or "", "desarrollador", max_len=80, required=True)
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM apps WHERE lower(trim(developer)) = lower(trim(?)) ORDER BY is_official DESC, id DESC",
                (name,),
            ).fetchall()
            subs = conn.execute(
                "SELECT * FROM submissions WHERE lower(trim(developer)) = lower(trim(?)) ORDER BY id DESC LIMIT 50",
                (name,),
            ).fetchall()
            apps = []
            total_reviews = 0
            weighted_rating = 0.0
            for row in rows:
                r, cnt = self._rating_summary(conn, row["slug"])
                total_reviews += cnt
                weighted_rating += r * cnt
                item = self._app_dict(row, rating=r, reviews_count=cnt)
                suggestion = self._discount_suggestion(item)
                item["discount_suggestion"] = suggestion
                apps.append(item)
            app_count = len(apps)
            paid_apps = [a for a in apps if int(a["price_cents"]) > 0]
            effective_bps = effective_commission_bps(app_count, monetized=True)
            next_step = None
            if app_count < 4:
                next_step = f"Con {4} apps publicadas bajas a 1 % de comisión (te faltan {4 - app_count})."
            elif app_count == 4:
                next_step = "Con 5 apps publicadas bajas al mínimo de 0.5 % (te falta 1)."
            elif app_count >= 5:
                next_step = "Ya tienes la comisión mínima de 0.5 %."
            avg_rating = round(weighted_rating / total_reviews, 1) if total_reviews else 0.0
            revenue = conn.execute(
                "SELECT COUNT(*) AS sales, COALESCE(SUM(p.amount_cents),0) AS gross, COALESCE(SUM(p.fee_cents),0) AS fees, COALESCE(SUM(p.payout_cents),0) AS payout "
                "FROM purchases p JOIN apps a ON a.slug = p.app_slug WHERE lower(trim(a.developer)) = lower(trim(?))",
                (name,),
            ).fetchone()
            published_subs = [self._submission_dict(s) for s in subs]
            unlocked = {
                "first_app": app_count >= 1,
                "three_apps": app_count >= 3,
                "four_apps": app_count >= 4,
                "five_apps": app_count >= 5,
                "clean_publish": any(a["status"] == "publicada" for a in published_subs),
                "liked": total_reviews >= 1 and avg_rating >= 4.5,
                "popular": total_reviews >= 3,
            }
        achievements = [
            {"id": "first_app", "name": "Primera chispa", "desc": "Publica tu primera app en Forja.", "unlocked": unlocked["first_app"], "progress": min(app_count, 1), "goal": 1},
            {"id": "three_apps", "name": "Forjador", "desc": "Ten 3 apps publicadas.", "unlocked": unlocked["three_apps"], "progress": min(app_count, 3), "goal": 3},
            {"id": "four_apps", "name": "Comisión 1 %", "desc": "Llega a 4 apps y baja tu comisión a 1 %.", "unlocked": unlocked["four_apps"], "progress": min(app_count, 4), "goal": 4},
            {"id": "five_apps", "name": "Leyenda de Forja", "desc": "Llega a 5 apps y desbloquea 0.5 % de comisión.", "unlocked": unlocked["five_apps"], "progress": min(app_count, 5), "goal": 5},
            {"id": "clean_publish", "name": "Análisis limpio", "desc": "Publica una app que pase el análisis automático.", "unlocked": unlocked["clean_publish"], "progress": 1 if unlocked["clean_publish"] else 0, "goal": 1},
            {"id": "liked", "name": "Bien valorada", "desc": "Consigue una valoración media de 4.5★ o más.", "unlocked": unlocked["liked"], "progress": min(total_reviews, 1), "goal": 1},
            {"id": "popular", "name": "Con comunidad", "desc": "Recibe al menos 3 reseñas en tus apps.", "unlocked": unlocked["popular"], "progress": min(total_reviews, 3), "goal": 3},
        ]
        return {
            "developer": name, "apps": apps, "submissions": published_subs,
            "stats": {
                "apps_count": app_count, "paid_apps": len(paid_apps), "submissions": len(published_subs),
                "reviews_count": total_reviews, "rating": avg_rating,
                "effective_commission_pct": round(effective_bps / 100.0, 2),
                "free_apps_commission_pct": 0.0,
                "next_step": next_step,
                "sales_count": int(revenue["sales"] or 0),
                "gross_cents": int(revenue["gross"] or 0),
                "fee_cents": int(revenue["fees"] or 0),
                "payout_cents": int(revenue["payout"] or 0),
            },
            "achievements": achievements,
        }

    def record_system_action(self, action: str, source: str, app_id: str, ok: bool, detail: str = "", returncode: int = 0) -> None:
        try:
            with self._lock, self._conn() as conn:
                conn.execute(
                    "INSERT INTO system_actions(action, source, app_id, ok, returncode, detail, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (str(action)[:30], str(source)[:30], str(app_id)[:120], 1 if ok else 0, int(returncode or 0),
                     str(detail or "")[:1000], _now()),
                )
        except Exception:
            pass

    def list_system_actions(self, limit: int = 30) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            rows = conn.execute("SELECT * FROM system_actions ORDER BY id DESC LIMIT ?", (max(1, min(100, int(limit or 30))),)).fetchall()
        return {"items": [dict(r) for r in rows]}

    def get_submission(self, sub_id: int) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM submissions WHERE id = ?", (int(sub_id),)).fetchone()
        if row is None:
            raise NotFoundError("El envío no existe.")
        return self._submission_dict(row)
