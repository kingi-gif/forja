"""Análisis automático de paquetes subidos a Forja.

Nunca ejecuta el archivo: calcula hashes, revisa nombres internos de archivos
comprimidos, busca patrones de riesgo y, si está instalado, pasa ClamAV
(`clamscan`) en local. "bloqueado" rechaza la publicación; "revisar" la deja
pendiente de revisión humana.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from typing import Any

ALLOWED_EXTS = (".zip", ".tar.gz", ".tgz", ".appimage", ".deb", ".exe", ".msi", ".apk", ".ipa", ".dmg", ".pkg", ".whl", ".py", ".sh", ".js")
MAX_PACKAGE_BYTES = 25 * 1024 * 1024

HIGH_PATTERNS: list[tuple[str, str]] = [
    (r"xmrig|stratum\+tcp|cryptonight|minerd|cpuminer", "Posible minero de criptomonedas"),
    (r"rm\s+-rf\s+/(?:\s|$|\*)", "Comando destructivo rm -rf /"),
    (r"format\s+[a-z]:|del\s+/f\s+/s\s+/q", "Comando destructivo de Windows"),
    (r"curl[^\n|]{0,200}\|\s*(?:ba)?sh|wget[^\n|]{0,200}\|\s*(?:ba)?sh", "Descarga y ejecución directa de script remoto"),
    (r"powershell(?:\.exe)?\s+[^\n]{0,80}-enc(?:odedcommand)?", "PowerShell con comando codificado"),
    (r"invoke-expression|iex\s*\(", "Ejecución dinámica de PowerShell"),
    (r"mimikatz|lsass\.dll|sam\.hive|sekurlsa", "Posible robo de credenciales"),
    (r"keylog|getasynckeystate|setwindowshookex", "Posible keylogger"),
    (r"authorized_keys|/etc/shadow|crontab\s+-[er]", "Posible persistencia o acceso no autorizado"),
    (r"schtasks\s+/create|reg\s+add[^\n]*\\run\b", "Posible persistencia automática"),
    (r"base64\s+-d[^\n|]{0,120}\|\s*(?:ba)?sh", "Carga dañina ofuscada en base64"),
]
MEDIUM_PATTERNS: list[tuple[str, str]] = [
    (r"eval\s*\(\s*(?:atob|base64|decode)", "Código ofuscado con eval/base64"),
    (r"os\.system\s*\(|subprocess\.(?:call|Popen|run)\s*\(", "Ejecución de comandos del sistema"),
    (r"socket\.(?:socket|connect)\s*\(|urllib\.request|requests\.(?:get|post)", "Uso de red desde la app"),
    (r"chmod\s+777|chmod\s+\+x\s+/tmp", "Permisos peligrosos"),
    (r"nc\s+-e|ncat\s+-e|/dev/tcp/", "Posible shell remota"),
]
TEXT_EXTS = {".py", ".sh", ".js", ".json", ".txt", ".md", ".yml", ".yaml", ".xml", ".plist", ".bat", ".ps1", ".cmd", ".service", ".desktop"}


def _match_patterns(text: str, patterns: list[tuple[str, str]]) -> list[dict[str, str]]:
    findings = []
    severity = "alta" if patterns is HIGH_PATTERNS else "media"
    for pattern, message in patterns:
        if re.search(pattern, text, flags=re.I):
            findings.append({"severity": severity, "message": message})
    return findings


def _inspect_zip(raw: bytes, findings: list[dict[str, str]]) -> None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except Exception:
        findings.append({"severity": "alta", "message": "Archivo ZIP dañado o inválido"})
        return
    with zf:
        infos = zf.infolist()
        if len(infos) > 2000:
            findings.append({"severity": "alta", "message": f"Demasiados archivos dentro del paquete ({len(infos)}; máximo 2000)"})
        total_declared = sum(max(0, int(i.file_size or 0)) for i in infos[:5000])
        if total_declared > 300 * 1024 * 1024:
            findings.append({"severity": "alta", "message": "Posible bomba zip: el contenido descomprimido supera 300 MB"})
        for info in infos[:2000]:
            name = info.filename
            norm = name.replace("\\", "/")
            if norm.startswith("/") or ".." in norm.split("/"):
                findings.append({"severity": "alta", "message": f"Ruta insegura dentro del paquete: {name[:80]}"})
            if info.file_size > 50 * 1024 * 1024:
                findings.append({"severity": "media", "message": f"Archivo interno muy grande: {name[:80]}"})
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext in TEXT_EXTS and info.file_size <= 512 * 1024:
                try:
                    text = zf.read(name).decode("utf-8", "ignore")
                except Exception:
                    continue
                findings.extend(_match_patterns(text, HIGH_PATTERNS))
                findings.extend(_match_patterns(text, MEDIUM_PATTERNS))


def _inspect_tar(raw: bytes, findings: list[dict[str, str]]) -> None:
    try:
        tf = tarfile.open(fileobj=io.BytesIO(raw), mode="r:*")
    except Exception:
        return
    with tf:
        members = tf.getmembers()
        if len(members) > 2000:
            findings.append({"severity": "alta", "message": f"Demasiados archivos dentro del paquete ({len(members)}; máximo 2000)"})
        if sum(max(0, int(m.size or 0)) for m in members[:5000]) > 300 * 1024 * 1024:
            findings.append({"severity": "alta", "message": "Posible bomba tar: el contenido descomprimido supera 300 MB"})
        for member in members[:2000]:
            name = member.name.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/"):
                findings.append({"severity": "alta", "message": f"Ruta insegura dentro del paquete: {name[:80]}"})
            if member.issym() or member.islnk():
                findings.append({"severity": "media", "message": f"Enlace simbólico dentro del paquete: {name[:80]}"})
            if member.isfile() and member.size <= 512 * 1024:
                ext = os.path.splitext(name)[1].lower()
                if ext in TEXT_EXTS:
                    fh = tf.extractfile(member)
                    if fh is None:
                        continue
                    try:
                        text = fh.read().decode("utf-8", "ignore")
                    except Exception:
                        continue
                    findings.extend(_match_patterns(text, HIGH_PATTERNS))
                    findings.extend(_match_patterns(text, MEDIUM_PATTERNS))


def _clamav_scan(raw: bytes) -> dict[str, Any]:
    clam = shutil.which("clamscan")
    if not clam:
        return {"available": False, "infected": False}
    tmp = ""
    try:
        with tempfile.NamedTemporaryFile(prefix="forja-scan-", delete=False) as fh:
            fh.write(raw)
            tmp = fh.name
        proc = subprocess.run([clam, "--no-summary", "--stdout", tmp], capture_output=True, text=True, timeout=25, check=False)
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        infected = proc.returncode == 1 or "FOUND" in out
        return {"available": True, "infected": infected, "detail": out[:300]}
    except Exception as exc:
        return {"available": True, "infected": False, "error": type(exc).__name__}
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def scan_package(filename: str, raw: bytes) -> dict[str, Any]:
    name = os.path.basename(str(filename or "paquete.bin"))
    low = name.lower()
    ext = ""
    for candidate in sorted(ALLOWED_EXTS, key=len, reverse=True):
        if low.endswith(candidate):
            ext = candidate
            break
    findings: list[dict[str, str]] = []
    if not raw:
        findings.append({"severity": "alta", "message": "Paquete vacío"})
    if len(raw) > MAX_PACKAGE_BYTES:
        findings.append({"severity": "alta", "message": f"Paquete demasiado grande (máximo {MAX_PACKAGE_BYTES // (1024*1024)} MB)"})
    if not ext:
        findings.append({"severity": "media", "message": "Extensión de paquete no reconocida; requiere revisión manual"})
    if ext in (".zip", ".whl", ".apk", ".ipa"):
        _inspect_zip(raw, findings)
    elif ext in (".tar.gz", ".tgz"):
        _inspect_tar(raw, findings)
    elif raw:
        if len(raw) <= 2 * 1024 * 1024 and b"\x00" not in raw[:4096]:
            text = raw.decode("utf-8", "ignore")
            findings.extend(_match_patterns(text, HIGH_PATTERNS))
            findings.extend(_match_patterns(text, MEDIUM_PATTERNS))
        else:
            findings.append({"severity": "media", "message": "Binario ejecutable: revisión estática limitada; se recomienda firma y revisión humana"})
    clam = _clamav_scan(raw) if raw else {"available": False, "infected": False}
    if clam.get("infected"):
        findings.append({"severity": "alta", "message": "ClamAV detectó malware"})
    uniq = []
    seen = set()
    for finding in findings:
        key = (finding.get("severity"), finding.get("message"))
        if key not in seen:
            seen.add(key)
            uniq.append(finding)
    high = [f for f in uniq if f.get("severity") == "alta"]
    medium = [f for f in uniq if f.get("severity") == "media"]
    status = "bloqueado" if high else ("revisar" if medium else "limpio")
    return {
        "filename": name,
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "ext": ext,
        "status": status,
        "findings": uniq[:40],
        "high_count": len(high),
        "medium_count": len(medium),
        "engine": "forja-static+clamav" if clam.get("available") else "forja-static",
        "clamav": clam,
        "note": "Análisis automático sin ejecutar el archivo. No garantiza ausencia total de riesgos; se recomienda revisión humana y firma en producción.",
    }
