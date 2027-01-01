"""Operaciones seguras de instalación/desinstalación para Forja.

- Solo usa gestores confiables: Flatpak/Flathub (Linux), winget/Microsoft Store
  (Windows) y Homebrew Cask (macOS).
- Nunca usa shell=True ni concatena comandos; valida IDs y bloquea juegos,
  emuladores y plataformas de juego por la regla anti-ban.
- Solo se invoca desde peticiones locales de Forja.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
from typing import Any

LOCAL_EXEC = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{1,100}$")
BLOCKED_RE = re.compile(
    r"\b(steam|steam_app|lutris|heroic|bottles|wine|proton|retroarch|ppsspp|yuzu|ryujinx|"
    r"pcsx2|duckstation|flycast|brawlhalla|minecraft|prismlauncher|modrinth|osu|emudeck|"
    r"gamehub|playnite|battle\.net|riot|valorant|fortnite|leagueoflegends|lol)\b",
    re.I,
)
GAME_RE = re.compile(r"\b(game|juego|emulator|emulador|arcade)\b", re.I)


class SystemOpError(RuntimeError):
    pass


def detect_environment() -> dict[str, Any]:
    system = platform.system().lower()
    if system.startswith("linux"):
        os_name = "linux"
    elif system.startswith("win"):
        os_name = "windows"
    elif system == "darwin":
        os_name = "macos"
    else:
        os_name = system
    tools = {
        "flatpak": shutil.which("flatpak") is not None,
        "winget": shutil.which("winget") is not None,
        "brew": shutil.which("brew") is not None,
        "snap": shutil.which("snap") is not None,
    }
    return {
        "os": os_name,
        "platform": platform.platform(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "tools": tools,
        "install_backends": [
            {"id": "flathub", "name": "Flatpak / Flathub", "available": tools["flatpak"], "os": "linux"},
            {"id": "msstore", "name": "Microsoft Store (winget)", "available": tools["winget"], "os": "windows"},
            {"id": "homebrew", "name": "Homebrew Cask", "available": tools["brew"], "os": "macos"},
        ],
        "mobile_note": "En Android/iOS el navegador no puede instalar ni listar apps nativas; Forja funciona como PWA y abre enlaces de tienda.",
        "anti_ban": "Forja bloquea juegos, emuladores y plataformas de juego; nunca los instala ni desinstala.",
    }


def _validate_app_id(app_id: str, name: str = "") -> str:
    value = str(app_id or "").strip()
    if not value or not ID_RE.fullmatch(value):
        raise SystemOpError("ID de app inválido.")
    if BLOCKED_RE.search(value) or (name and BLOCKED_RE.search(str(name))) or GAME_RE.search(value):
        raise SystemOpError("Por la regla anti-ban, Forja no instala ni desinstala juegos, emuladores ni plataformas de juego.")
    return value


def _run(cmd: list[str], *, timeout: int = 240) -> dict[str, Any]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise SystemOpError(f"No se encontró el gestor: {cmd[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise SystemOpError("La operación tardó demasiado y se canceló.") from exc
    except Exception as exc:
        raise SystemOpError(f"No se pudo ejecutar la operación: {type(exc).__name__}") from exc
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return {"ok": proc.returncode == 0, "returncode": int(proc.returncode), "output": out[-1200:]}


def _flatpak_installed() -> set[str]:
    if not shutil.which("flatpak"):
        return set()
    try:
        proc = subprocess.run(["flatpak", "list", "--app", "--columns=application"], capture_output=True, text=True, timeout=8, check=False)
        return {line.strip() for line in (proc.stdout or "").splitlines() if line.strip()}
    except Exception:
        return set()


def _winget_installed(app_id: str) -> bool:
    if not shutil.which("winget"):
        return False
    try:
        proc = subprocess.run(
            ["winget", "list", "--id", app_id, "--exact", "--accept-source-agreements", "--disable-interactivity"],
            capture_output=True, text=True, timeout=25, check=False,
        )
        return proc.returncode == 0 and app_id.lower() in (proc.stdout or "").lower()
    except Exception:
        return False


def install_app(source: str, app_id: str, *, name: str = "", timeout: int = 240) -> dict[str, Any]:
    source = str(source or "").strip().lower()
    app_id = _validate_app_id(app_id, name)
    if sys.platform.startswith("linux"):
        os_name = "linux"
    elif os.name == "nt":
        os_name = "windows"
    else:
        os_name = "macos" if sys.platform == "darwin" else platform.system().lower()
    if source in ("flathub", "flatpak"):
        if os_name != "linux" or not shutil.which("flatpak"):
            raise SystemOpError("Flatpak no está disponible en este sistema.")
        if app_id in _flatpak_installed():
            return {"ok": True, "already": True, "source": "flathub", "app_id": app_id, "output": "Ya estaba instalada."}
        res = _run(["flatpak", "install", "--user", "--noninteractive", "-y", "flathub", app_id], timeout=timeout)
        return {"source": "flathub", "app_id": app_id, **res}
    if source in ("msstore", "microsoft", "winget"):
        if os_name != "windows" or not shutil.which("winget"):
            raise SystemOpError("Microsoft Store / winget no está disponible en este sistema.")
        if _winget_installed(app_id):
            return {"ok": True, "already": True, "source": "msstore", "app_id": app_id, "output": "Ya estaba instalada."}
        res = _run([
            "winget", "install", "--id", app_id, "--source", "msstore", "--exact",
            "--accept-package-agreements", "--accept-source-agreements", "--silent", "--disable-interactivity",
        ], timeout=timeout)
        return {"source": "msstore", "app_id": app_id, **res}
    if source in ("homebrew", "brew"):
        if os_name != "macos" or not shutil.which("brew"):
            raise SystemOpError("Homebrew no está disponible en este sistema.")
        res = _run(["brew", "install", "--cask", app_id], timeout=timeout)
        return {"source": "homebrew", "app_id": app_id, **res}
    raise SystemOpError("Origen no permitido. Solo Flathub, Microsoft Store (winget) o Homebrew Cask.")


def uninstall_app(source: str, app_id: str, *, name: str = "", timeout: int = 180) -> dict[str, Any]:
    source = str(source or "").strip().lower()
    app_id = _validate_app_id(app_id, name)
    if source in ("flathub", "flatpak"):
        if not shutil.which("flatpak"):
            raise SystemOpError("Flatpak no está disponible en este sistema.")
        if app_id not in _flatpak_installed():
            raise SystemOpError("La app no está instalada como Flatpak de usuario/sistema.")
        res = _run(["flatpak", "uninstall", "--noninteractive", "-y", app_id], timeout=timeout)
        return {"source": "flathub", "app_id": app_id, **res}
    if source in ("msstore", "microsoft", "winget"):
        if not shutil.which("winget"):
            raise SystemOpError("winget no está disponible en este sistema.")
        res = _run(["winget", "uninstall", "--id", app_id, "--exact", "--silent", "--disable-interactivity"], timeout=timeout)
        return {"source": "msstore", "app_id": app_id, **res}
    if source in ("homebrew", "brew"):
        if not shutil.which("brew"):
            raise SystemOpError("Homebrew no está disponible en este sistema.")
        res = _run(["brew", "uninstall", "--cask", app_id], timeout=timeout)
        return {"source": "homebrew", "app_id": app_id, **res}
    raise SystemOpError("Origen no permitido para desinstalar.")
