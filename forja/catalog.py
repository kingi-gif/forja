"""Catálogo local del sistema y Flatpak/Flathub para Forja.

- Linux: lee archivos .desktop del usuario y del sistema + `flatpak list`.
- Windows: lee accesos directos .lnk/.url del menú Inicio.
- macOS: lee aplicaciones en /Applications y ~/Applications.
- Flatpak remoto: `flatpak remote-ls` de Flathub con caché local de 24 h.

No instala ni ejecuta nada del catálogo; solo lee nombres/descripciones.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

MAX_REMOTE_ITEMS = 140
CACHE_TTL_SEC = 24 * 3600


def _desktop_paths() -> list[Path]:
    env = os.environ.get("FORJA_DESKTOP_DIRS", "").strip()
    if env:
        return [Path(p).expanduser() for p in env.split(os.pathsep) if p.strip()]
    home = Path.home()
    return [
        home / ".local/share/applications",
        home / ".local/share/flatpak/exports/share/applications",
        Path("/var/lib/flatpak/exports/share/applications"),
        Path("/usr/local/share/applications"),
        Path("/usr/share/applications"),
    ]


def _parse_desktop_file(path: Path) -> dict[str, str] | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")[:65536]
    except OSError:
        return None
    in_entry = False
    data: dict[str, str] = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key in data:
            continue
        data[key.strip()] = value.strip()
    if data.get("Type", "Application") != "Application":
        return None
    if data.get("NoDisplay", "").lower() == "true" or data.get("Hidden", "").lower() == "true":
        return None
    name = data.get("Name[es]") or data.get("Name") or path.stem
    if not name:
        return None
    return {
        "id": path.name[:-8] if path.name.endswith(".desktop") else path.name,
        "name": name,
        "summary": data.get("Comment[es]") or data.get("Comment") or "",
        "version": data.get("Version") or "",
        "exec": data.get("Exec") or "",
        "icon": data.get("Icon") or "",
        "categories": data.get("Categories") or "",
        "terminal": data.get("Terminal") or "false",
        "path": str(path),
    }


def scan_linux_desktop_apps(paths: list[Path] | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for base in (paths if paths is not None else _desktop_paths()):
        if not base.is_dir():
            continue
        try:
            entries = sorted(base.glob("*.desktop"), key=lambda p: p.name.lower())
        except OSError:
            continue
        for path in entries:
            parsed = _parse_desktop_file(path)
            if not parsed:
                continue
            key = f"{parsed['id']}|{parsed['exec']}"
            if key in seen:
                continue
            seen.add(key)
            is_flatpak = ".flatpak" in parsed["id"] or parsed["id"].startswith("com.") or parsed["id"].startswith("org.") or parsed["id"].startswith("io.") or parsed["id"].startswith("md.")
            out.append({
                "id": parsed["id"],
                "name": parsed["name"],
                "summary": parsed["summary"] or "Aplicación instalada en tu sistema",
                "version": parsed["version"],
                "source": "flatpak" if is_flatpak else "sistema",
                "source_label": "Flatpak instalada" if is_flatpak else "App local del sistema",
                "platforms": ["linux"],
                "installed": True,
                "category": "sistema",
                "icon": parsed["icon"],
                "exec": parsed["exec"],
                "terminal": parsed["terminal"].lower() == "true",
            })
    return out


def scan_flatpak_installed() -> list[dict[str, Any]]:
    if not shutil.which("flatpak"):
        return []
    try:
        proc = subprocess.run(
            ["flatpak", "list", "--app", "--columns=application,name,version,origin"],
            capture_output=True, text=True, timeout=8, check=False,
        )
    except Exception:
        return []
    out = []
    seen = set()
    for line in (proc.stdout or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        app_id, name, version, origin = [p.strip() for p in parts[:4]]
        if not app_id or app_id in seen:
            continue
        seen.add(app_id)
        out.append({
            "id": app_id, "name": name or app_id, "summary": f"Flatpak instalada · origen {origin}",
            "version": version, "source": "flatpak", "source_label": "Flatpak instalada",
            "platforms": ["linux"], "installed": True, "category": "flatpak",
        })
    return out


def _cache_path() -> Path:
    root = Path(os.environ.get("FORJA_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data"))).expanduser()
    return root / "catalog" / "flathub.json"


def _load_cache() -> dict[str, Any] | None:
    path = _cache_path()
    try:
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        if time.time() - float(data.get("fetched_at") or 0) > CACHE_TTL_SEC:
            return None
        if not isinstance(data.get("items"), list):
            return None
        return data
    except Exception:
        return None


def _save_cache(items: list[dict[str, Any]]) -> None:
    try:
        path = _cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"fetched_at": time.time(), "items": items}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


def fetch_flathub_catalog(*, refresh: bool = False) -> list[dict[str, Any]]:
    """Lista remota de Flathub usando el CLI de Flatpak (sin API keys)."""
    if not refresh:
        cached = _load_cache()
        if cached is not None:
            return cached["items"]
    if not shutil.which("flatpak"):
        return []
    items: list[dict[str, Any]] = []
    for scope in ("--system", "--user"):
        try:
            proc = subprocess.run(
                ["flatpak", "remote-ls", scope, "--app", "--columns=name,application,version,description", "flathub"],
                capture_output=True, text=True, timeout=30, check=False,
            )
        except Exception:
            continue
        lines = (proc.stdout or "").splitlines()
        if not lines:
            continue
        for line in lines:
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            name, app_id, version, description = [p.strip() for p in parts[:4]]
            if not app_id or not name:
                continue
            items.append({
                "id": app_id, "name": name, "summary": description,
                "version": version, "source": "flathub", "source_label": "Flatpak · Flathub",
                "platforms": ["linux"], "installed": False, "category": "flatpak",
                "url": f"https://flathub.org/apps/{app_id}",
            })
        if items:
            break
    if items:
        # Orden alfabético y sin duplicados.
        uniq: dict[str, dict[str, Any]] = {}
        for it in items:
            uniq.setdefault(it["id"], it)
        items = sorted(uniq.values(), key=lambda x: x["name"].lower())
        _save_cache(items)
    return items


def scan_other_platform_apps() -> list[dict[str, Any]]:
    """Windows/macOS: apps del menú Inicio o Aplicaciones (si corre en ese SO)."""
    out: list[dict[str, Any]] = []
    if os.name == "nt":
        roots = []
        for env in ("ProgramData", "APPDATA"):
            base = os.environ.get(env)
            if base:
                roots.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
        for root in roots:
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                if path.suffix.lower() in (".lnk", ".url"):
                    out.append({
                        "id": path.stem.lower().replace(" ", "-"), "name": path.stem,
                        "summary": "Aplicación del menú Inicio de Windows", "version": "",
                        "source": "sistema", "source_label": "App local de Windows",
                        "platforms": ["windows"], "installed": True, "category": "sistema",
                    })
    elif os.uname().sysname == "Darwin" if hasattr(os, "uname") else False:
        for root in (Path("/Applications"), Path.home() / "Applications"):
            if not root.is_dir():
                continue
            for path in root.glob("*.app"):
                out.append({
                    "id": path.stem.lower().replace(" ", "-"), "name": path.stem,
                    "summary": "Aplicación instalada en macOS", "version": "",
                    "source": "sistema", "source_label": "App local de macOS",
                    "platforms": ["macos"], "installed": True, "category": "sistema",
                })
    return out


def _winget_msstore_search(query: str) -> tuple[list[dict[str, Any]], str]:
    if os.name != "nt" or not shutil.which("winget"):
        return [], "Microsoft Store (winget) no está disponible en este sistema."
    q = str(query or "").strip()
    if not q:
        return [], "Escribe arriba para buscar apps en Microsoft Store."
    try:
        proc = subprocess.run(
            ["winget", "search", "--source", "msstore", "--accept-source-agreements", "--disable-interactivity", q],
            capture_output=True, text=True, timeout=25, check=False,
        )
    except Exception:
        return [], "No se pudo consultar Microsoft Store."
    items: list[dict[str, Any]] = []
    for line in (proc.stdout or "").splitlines():
        if not line.strip() or line.strip().startswith("-") or line.lower().startswith("name "):
            continue
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) >= 2 and "." in parts[1] and " " not in parts[1]:
            name, app_id = parts[0].strip(), parts[1].strip()
            if not name or not app_id:
                continue
            items.append({
                "id": app_id, "name": name, "summary": "Microsoft Store · verificado por winget",
                "version": parts[2].strip() if len(parts) > 2 else "",
                "source": "msstore", "source_label": "Microsoft Store",
                "platforms": ["windows"], "installed": False, "category": "tienda",
                "install_source": "msstore",
            })
    return items[:MAX_REMOTE_ITEMS], "Resultados de Microsoft Store (winget)."


def system_catalog(*, source: str = "local", q: str = "", refresh: bool = False) -> dict[str, Any]:
    source = str(source or "local").strip().lower()
    query = str(q or "").strip().lower()
    if source == "flatpak":
        if os.name == "nt":
            all_items, remote_note = _winget_msstore_search(query)
            source_label = "Microsoft Store / winget"
        else:
            all_items = fetch_flathub_catalog(refresh=refresh)
            remote_note = ""
            installed_ids = {i["id"] for i in scan_flatpak_installed()}
            for item in all_items:
                item["installed"] = item["id"] in installed_ids
                item["install_source"] = "flathub"
            source_label = "Flatpak / Flathub"
    else:
        local = scan_linux_desktop_apps() + scan_other_platform_apps()
        installed = scan_flatpak_installed()
        # Combinar por id sin duplicar flatpaks instaladas.
        merged: dict[str, dict[str, Any]] = {}
        for item in installed + local:
            key = item["id"]
            if key in merged:
                # Preferir la ficha de flatpak instalada si existe.
                if item.get("source") == "flatpak":
                    merged[key] = item
            else:
                merged[key] = item
        all_items = sorted(merged.values(), key=lambda x: x["name"].lower())
        source_label = "Sistema local"
    total_available = len(all_items)
    if query:
        tokens = query.split()
        def hit(item: dict[str, Any]) -> bool:
            blob = " ".join(str(item.get(k) or "") for k in ("name", "summary", "id", "source_label")).lower()
            return all(tok in blob for tok in tokens)
        filtered = [it for it in all_items if hit(it)]
    else:
        filtered = all_items
    returned = filtered[:MAX_REMOTE_ITEMS] if source == "flatpak" else filtered[:300]
    note = ""
    if source == "flatpak" and os.name == "nt":
        note = remote_note
    elif source == "flatpak" and not shutil.which("flatpak"):
        note = "Flatpak no está instalado en este equipo; se muestra solo el catálogo local."
    elif source == "flatpak" and not all_items:
        note = "No se pudo leer el catálogo de Flathub (revisa tu conexión o el remoto flathub)."
    elif source == "flatpak" and not query and os.name != "nt":
        note = "Catálogo de Flathub cargado en caché local. Escribe arriba para buscar entre todas las apps."
    elif source == "local":
        note = "Apps instaladas en este equipo (escritorio y Flatpak). En Android/iOS el navegador no permite listar las apps instaladas por seguridad; el catálogo web sí funciona."
    return {
        "source": source, "source_label": source_label, "q": q,
        "total_available": total_available, "returned": len(returned),
        "items": returned, "note": note,
        "counts": {
            "local_installed": len([x for x in all_items if x.get("installed")]),
            "flatpak_catalog": len(all_items) if source == "flatpak" else None,
        },
    }
