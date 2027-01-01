"""Empaquetado verificable de Forja para tiendas.

Genera:
- tarball portable de Linux con lanzador, escritorio, AppStream y Flatpak;
- ZIP portable de Windows con ``Forja.cmd`` e icono ``.ico``;
- AppImage (si está ``appimagetool``);
- valida los assets PWA (Android/iPhone/escritorio) y las plantillas de tienda.

Todo se puede comprobar con ``bin/forja package --verify <dir>``.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Iterable

from . import APP_ID, APP_NAME, VERSION

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / "forja" / "static"
PACKAGING_DIR = ROOT / "packaging"
APPSTREAM_ID = "org.edith.Forja"
PACKAGE_SCHEMA = "forja.package.v1"
MANIFEST_NAME = "forja-package.json"
CHECKSUMS_NAME = "SHA256SUMS"
SKIP_DIRS = {"__pycache__", ".git", "dist", "build", ".venv", "data", "tests"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".db", ".db-wal", ".db-shm"}


class PackagingError(RuntimeError):
    """Error controlado del empaquetado."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _png_size(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()[:24]
    if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        raise PackagingError(f"PNG inválido: {path}")
    return int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")


def _ico_sizes(path: Path) -> list[tuple[int, int]]:
    raw = path.read_bytes()
    if len(raw) < 6 or raw[:4] != b"\x00\x00\x01\x00":
        raise PackagingError(f"ICO inválido: {path}")
    count = int.from_bytes(raw[4:6], "little")
    sizes: list[tuple[int, int]] = []
    for idx in range(count):
        off = 6 + idx * 16
        if off + 16 > len(raw):
            break
        w = raw[off] or 256
        h = raw[off + 1] or 256
        sizes.append((w, h))
    return sizes


def _run(cmd: list[str], *, env: dict[str, str] | None = None, timeout: float = 120.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, errors="replace")


def _check(checks: list[dict[str, Any]], name: str, ok: bool, detail: str = "") -> None:
    checks.append({"name": name, "ok": bool(ok), "detail": detail})


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def verify_store_assets(root: Path | None = None) -> dict[str, Any]:
    """Comprueba PWA, iconos, metadatos de tiendas y plantillas Android/Windows/iOS."""
    root = Path(root or ROOT)
    static = root / "forja" / "static"
    packaging = root / "packaging"
    checks: list[dict[str, Any]] = []

    manifest_path = static / "manifest.json"
    manifest: dict[str, Any] = {}
    err = ""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        err = str(exc)
    _check(checks, "pwa_manifest", bool(manifest) and not err, err or str(manifest_path))
    required = ("id", "name", "short_name", "description", "start_url", "scope", "display", "theme_color", "background_color", "icons")
    missing = [key for key in required if not manifest.get(key)]
    _check(checks, "pwa_manifest_fields", not missing, "faltan: " + ", ".join(missing) if missing else "ok")
    _check(checks, "pwa_display", manifest.get("display") in ("standalone", "fullscreen", "minimal-ui"),
           str(manifest.get("display") or ""))
    _check(checks, "pwa_start_scope", manifest.get("start_url") == "/" and manifest.get("scope") == "/",
           f"start_url={manifest.get('start_url')} scope={manifest.get('scope')}")

    icons = manifest.get("icons") if isinstance(manifest.get("icons"), list) else []
    sizes_ok: list[str] = []
    for icon in icons:
        if not isinstance(icon, dict):
            continue
        src = str(icon.get("src") or "")
        purpose = str(icon.get("purpose") or "any")
        if not src.startswith("/static/"):
            continue
        file_path = static / src[len("/static/"):]
        if not file_path.is_file():
            continue
        if icon.get("type") == "image/png":
            try:
                w, h = _png_size(file_path)
            except PackagingError:
                continue
            declared = str(icon.get("sizes") or "")
            if declared == f"{w}x{h}":
                for token in purpose.split():
                    sizes_ok.append(f"{w}x{h}:{token}")
    _check(checks, "pwa_icons_png",
           "192x192:any" in sizes_ok and "512x512:any" in sizes_ok and "512x512:maskable" in sizes_ok,
           ", ".join(sorted(sizes_ok)))
    apple_icon = static / "apple-touch-icon.png"
    try:
        apple_ok = apple_icon.is_file() and _png_size(apple_icon) == (180, 180)
    except PackagingError:
        apple_ok = False
    _check(checks, "pwa_apple_icon", apple_ok, str(apple_icon))

    index_text = _read_text(static / "index.html")
    _check(checks, "index_manifest_link", 'rel="manifest"' in index_text and "/manifest.json" in index_text, "")
    _check(checks, "index_apple_icon", 'rel="apple-touch-icon"' in index_text and "apple-touch-icon.png" in index_text, "")
    _check(checks, "index_apple_meta",
           'name="apple-mobile-web-app-capable"' in index_text
           and 'name="apple-mobile-web-app-title"' in index_text
           and 'name="theme-color"' in index_text, "")

    sw_text = _read_text(static / "sw.js")
    sw_tokens = ("install", "activate", "fetch", "caches", "/api/", "/manifest.json", "/static/icon-192.png", "/static/icon-512.png")
    sw_missing = [tok for tok in sw_tokens if tok not in sw_text]
    _check(checks, "service_worker", not sw_missing, "faltan: " + ", ".join(sw_missing) if sw_missing else f"{len(sw_text)} bytes")
    app_text = _read_text(static / "app.js")
    _check(checks, "sw_registration", "serviceWorker.register('/sw.js'" in app_text, "")

    metainfo_path = packaging / f"{APPSTREAM_ID}.metainfo.xml"
    meta_ok = False
    meta_detail = str(metainfo_path)
    try:
        component = ET.parse(metainfo_path).getroot()
        launch = component.findtext("launchable")
        release = component.find("releases/release")
        release_ok = release is not None and release.get("version") == VERSION
        meta_ok = (
            component.tag == "component"
            and component.findtext("id") == APPSTREAM_ID
            and launch == f"{APPSTREAM_ID}.desktop"
            and component.find("developer") is not None
            and release_ok
        )
        meta_detail = f"id={component.findtext('id')} launchable={launch} release={release.get('version') if release is not None else None}"
    except (OSError, ET.ParseError) as exc:
        meta_detail = str(exc)
    _check(checks, "appstream_metainfo", meta_ok, meta_detail)

    desktop_path = packaging / f"{APPSTREAM_ID}.desktop"
    desktop_text = _read_text(desktop_path)
    _check(checks, "desktop_entry",
           "Exec=forja start" in desktop_text and f"Icon={APPSTREAM_ID}" in desktop_text and desktop_path.is_file(),
           str(desktop_path))
    store_icon_path = packaging / f"{APPSTREAM_ID}.png"
    try:
        store_icon_ok = store_icon_path.is_file() and _png_size(store_icon_path) == (256, 256)
    except PackagingError:
        store_icon_ok = False
    _check(checks, "desktop_icon", store_icon_ok, str(store_icon_path))
    try:
        ico_sizes = _ico_sizes(packaging / f"{APPSTREAM_ID}.ico")
        ico_ok = (256, 256) in ico_sizes and (48, 48) in ico_sizes and (32, 32) in ico_sizes
        ico_detail = ", ".join(f"{w}x{h}" for w, h in ico_sizes)
    except PackagingError as exc:
        ico_ok, ico_detail = False, str(exc)
    _check(checks, "windows_icon_ico", ico_ok, ico_detail)

    for tool, args, label in (
        ("desktop-file-validate", [str(desktop_path)], "desktop_file_validate"),
        ("appstreamcli", ["validate", "--no-net", str(metainfo_path)], "appstream_validate"),
    ):
        exe = shutil.which(tool)
        if not exe:
            _check(checks, label, True, "omitido: herramienta no instalada")
            continue
        proc = _run([exe, *args], timeout=30)
        output = (proc.stdout + proc.stderr).strip()
        _check(checks, label, proc.returncode == 0, output.splitlines()[-1] if output else f"rc={proc.returncode}")

    flatpak_manifest = packaging / "flatpak" / f"{APPSTREAM_ID}.yml"
    flatpak_text = _read_text(flatpak_manifest)
    flatpak_tokens = (f"app-id: {APPSTREAM_ID}", "runtime: org.freedesktop.Platform", "command: forja",
                      "build-commands:", "--share=network", "--persist=.local/share/forja",
                      f"/app/share/applications/{APPSTREAM_ID}.desktop", f"/app/share/metainfo/{APPSTREAM_ID}.metainfo.xml")
    flatpak_ok = all(token in flatpak_text for token in flatpak_tokens)
    flatpak_detail = str(flatpak_manifest)
    if flatpak_ok:
        try:
            import yaml  # type: ignore
            parsed = yaml.safe_load(flatpak_text)
            flatpak_ok = isinstance(parsed, dict) and parsed.get("app-id") == APPSTREAM_ID and bool(parsed.get("modules"))
        except ImportError:
            pass
        except Exception as exc:
            flatpak_ok = False
            flatpak_detail = f"YAML inválido: {exc}"
    launcher = packaging / "flatpak" / "forja-launcher.sh"
    launcher_text = _read_text(launcher)
    launcher_ok = (launcher.is_file() and "FORJA_DATA_DIR" in launcher_text
                   and "python3 -m forja.launch" in launcher_text)
    _check(checks, "flatpak_manifest", flatpak_ok, flatpak_detail)
    _check(checks, "flatpak_launcher", launcher_ok, str(launcher))

    # Android: plantilla TWA coherente con la PWA + Digital Asset Links + script de build.
    twa_path = packaging / "android" / "twa-manifest.template.json"
    assetlinks_path = packaging / "android" / "assetlinks.template.json"
    twa: dict[str, Any] = {}
    try:
        twa = json.loads(twa_path.read_text(encoding="utf-8"))
        assetlinks = json.loads(assetlinks_path.read_text(encoding="utf-8"))
        target = assetlinks[0]["target"] if isinstance(assetlinks, list) and assetlinks else {}
        android_ok = (
            twa.get("packageId") == "org.edith.forja"
            and twa.get("display") == "standalone"
            and twa.get("startUrl") == "/"
            and twa.get("themeColor") == manifest.get("theme_color")
            and "${FORJA_TWA_HOST}" in str(twa.get("host") or "")
            and str(twa.get("iconUrl") or "").endswith("/static/icon-512.png")
            and str(twa.get("maskableIconUrl") or "").endswith("/static/icon-maskable-512.png")
            and str(twa.get("webManifestUrl") or "").endswith("/manifest.json")
            and target.get("package_name") == twa.get("packageId")
            and bool(target.get("sha256_cert_fingerprints"))
        )
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        android_ok = False
        twa = {"error": str(exc)}
    _check(checks, "android_twa_config", android_ok, json.dumps(twa, ensure_ascii=False)[:160])
    android_script = packaging / "android" / "build-twa.sh"
    script_text = _read_text(android_script)
    script_ok = "FORJA_TWA_HOST" in script_text and "FORJA_ANDROID_SHA256" in script_text and "bubblewrap" in script_text
    if script_ok and shutil.which("sh"):
        script_ok = _run(["sh", "-n", str(android_script)], timeout=15).returncode == 0
    _check(checks, "android_twa_script", android_script.is_file() and script_ok, str(android_script))

    # Windows: lanzador portable.
    win_cmd = packaging / "windows" / "Forja.cmd"
    win_cmd_text = _read_text(win_cmd)
    win_cmd_ok = win_cmd.is_file() and "forja.launch" in win_cmd_text and "%*" in win_cmd_text and "setlocal" in win_cmd_text
    _check(checks, "windows_launcher", win_cmd_ok, str(win_cmd))
    win_readme = packaging / "windows" / "README.txt"
    _check(checks, "windows_readme", win_readme.is_file() and "Python 3.10" in _read_text(win_readme), str(win_readme))

    # iOS: guía de instalación PWA.
    ios_readme = packaging / "ios" / "README.md"
    ios_text = _read_text(ios_readme)
    _check(checks, "ios_pwa_guide", ios_readme.is_file() and "Añadir a pantalla de inicio" in ios_text, str(ios_readme))

    return {"ok": all(c["ok"] for c in checks), "checks": checks}


def _iter_files(src: Path, dest_prefix: str, *, skip_dirs: set[str] | None = None) -> list[tuple[Path, str]]:
    skip = SKIP_DIRS if skip_dirs is None else skip_dirs
    out: list[tuple[Path, str]] = []
    for base, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        for name in sorted(files):
            path = Path(base) / name
            if path.suffix in SKIP_SUFFIXES or path.name.endswith((".db", ".db-wal", ".db-shm")):
                continue
            rel = path.relative_to(src).as_posix()
            out.append((path, f"{dest_prefix}/{rel}"))
    return out


def _distribution_files() -> list[tuple[Path, str]]:
    entries: list[tuple[Path, str]] = []
    for src in (ROOT / "bin" / "forja", ROOT / "README.md", ROOT / "VERSION", ROOT / "pyproject.toml",
                ROOT / "TERMINOS_Y_CONDICIONES.md"):
        if src.is_file():
            entries.append((src, src.relative_to(ROOT).as_posix()))
    for src, rel in _iter_files(ROOT / "forja", "forja", skip_dirs={"__pycache__"}):
        entries.append((src, rel))
    for src, rel in _iter_files(PACKAGING_DIR, "packaging", skip_dirs={"__pycache__"}):
        entries.append((src, rel))
    return entries


def build_tarball(dist_dir: Path) -> Path:
    dist_dir = Path(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)
    out = dist_dir / f"forja-{VERSION}-linux-x86_64.tar.gz"
    prefix = f"forja-{VERSION}"
    with out.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
                for src, rel in sorted(_distribution_files(), key=lambda item: item[1]):
                    st = src.stat()
                    info = tarfile.TarInfo(name=f"{prefix}/{rel}")
                    info.size = st.st_size
                    info.mtime = 0
                    info.uid = info.gid = 0
                    info.uname = info.gname = "root"
                    info.mode = 0o755 if os.access(src, os.X_OK) else 0o644
                    with src.open("rb") as fh:
                        tar.addfile(info, fh)
    return out


def _windows_files() -> list[tuple[Path, str]]:
    entries: list[tuple[Path, str]] = []
    for name in ("Forja.cmd", "README.txt"):
        src = PACKAGING_DIR / "windows" / name
        if src.is_file():
            entries.append((src, name))
    for src in (ROOT / "README.md", ROOT / "VERSION", ROOT / "pyproject.toml"):
        if src.is_file():
            entries.append((src, src.relative_to(ROOT).as_posix()))
    for src, rel in _iter_files(ROOT / "forja", "forja", skip_dirs={"__pycache__"}):
        entries.append((src, rel))
    for name in (f"{APPSTREAM_ID}.ico", f"{APPSTREAM_ID}.png"):
        src = PACKAGING_DIR / name
        if src.is_file():
            entries.append((src, f"packaging/{name}"))
    return entries


def build_windows_zip(dist_dir: Path) -> Path:
    dist_dir = Path(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)
    out = dist_dir / f"forja-{VERSION}-windows-portable.zip"
    root_name = f"forja-{VERSION}"
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(zipfile.ZipInfo(f"{root_name}/", date_time=(2026, 1, 1, 0, 0, 0)), b"")
        for src, rel in sorted(_windows_files(), key=lambda item: item[1]):
            info = zipfile.ZipInfo(f"{root_name}/{rel}", date_time=(2026, 1, 1, 0, 0, 0))
            mode = 0o755 if rel.endswith(".cmd") or os.access(src, os.X_OK) else 0o644
            info.external_attr = (mode & 0xFFFF) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, src.read_bytes())
    return out


def build_appdir(appdir: Path) -> Path:
    """Crea el AppDir de AppImage con la app, iconos y metadatos de tienda."""
    appdir = Path(appdir)
    if appdir.exists():
        shutil.rmtree(appdir)
    appdir.mkdir(parents=True)
    share = appdir / "usr" / "share" / "forja"
    for src, rel in _iter_files(ROOT / "forja", "forja", skip_dirs={"__pycache__"}):
        target = share / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    shutil.copy2(ROOT / "VERSION", share / "VERSION")
    app_run = appdir / "AppRun"
    app_run.write_text(
        '#!/bin/sh\n'
        'HERE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\n'
        'export PYTHONPATH="$HERE/usr/share/forja${PYTHONPATH:+:$PYTHONPATH}"\n'
        'exec /usr/bin/python3 -m forja.launch "$@"\n',
        encoding="utf-8",
    )
    app_run.chmod(0o755)
    desktop_text = _read_text(PACKAGING_DIR / f"{APPSTREAM_ID}.desktop")
    root_desktop = desktop_text.replace("Exec=forja start", "Exec=forja")
    (appdir / f"{APPSTREAM_ID}.desktop").write_text(root_desktop, encoding="utf-8")
    icon_src = PACKAGING_DIR / f"{APPSTREAM_ID}.png"
    shutil.copy2(icon_src, appdir / f"{APPSTREAM_ID}.png")
    shutil.copy2(icon_src, appdir / ".DirIcon")
    for rel, src in (
        (Path("usr/share/applications") / f"{APPSTREAM_ID}.desktop", appdir / f"{APPSTREAM_ID}.desktop"),
        (Path("usr/share/metainfo") / f"{APPSTREAM_ID}.metainfo.xml", PACKAGING_DIR / f"{APPSTREAM_ID}.metainfo.xml"),
        (Path("usr/share/icons/hicolor/256x256/apps") / f"{APPSTREAM_ID}.png", icon_src),
        (Path("usr/share/icons/hicolor/512x512/apps") / f"{APPSTREAM_ID}.png", STATIC_DIR / "icon-512.png"),
        (Path("usr/share/icons/hicolor/scalable/apps") / f"{APPSTREAM_ID}.svg", STATIC_DIR / "icon.svg"),
    ):
        target = appdir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    return appdir


def _find_appimagetool() -> str | None:
    found = shutil.which("appimagetool")
    if found:
        return found
    local = Path.home() / ".local" / "bin" / "appimagetool"
    return str(local) if local.is_file() and os.access(local, os.X_OK) else None


def build_appimage(dist_dir: Path) -> Path:
    tool = _find_appimagetool()
    if not tool:
        raise PackagingError("appimagetool no está instalado.")
    dist_dir = Path(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)
    out = dist_dir / f"Forja-{VERSION}-x86_64.AppImage"
    if out.exists():
        out.unlink()
    with tempfile.TemporaryDirectory(prefix="forja-appdir-") as tmp:
        appdir = build_appdir(Path(tmp) / "AppDir")
        env = dict(os.environ)
        env["ARCH"] = "x86_64"
        proc = _run([tool, "--no-appstream", str(appdir), str(out)], env=env, timeout=180)
    if proc.returncode != 0 or not out.is_file():
        raise PackagingError(f"appimagetool falló: {(proc.stderr or proc.stdout).strip()[-400:]}")
    out.chmod(0o755)
    return out


def write_package_manifest(dist_dir: Path, artifacts: Iterable[Path], skipped: list[str] | None = None) -> dict[str, Any]:
    dist_dir = Path(dist_dir)
    items = []
    for path in artifacts:
        path = Path(path)
        items.append({"file": path.name, "sha256": sha256_file(path), "size_bytes": path.stat().st_size})
    manifest = {
        "schema": PACKAGE_SCHEMA,
        "app_id": APP_ID,
        "app": APP_NAME,
        "version": VERSION,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "artifacts": items,
        "targets": {
            "pwa": ["manifest.json", "sw.js", "icon-192.png", "icon-512.png",
                    "icon-maskable-512.png", "apple-touch-icon.png"],
            "linux": ["tarball", "AppImage", f"packaging/flatpak/{APPSTREAM_ID}.yml"],
            "windows": [f"forja-{VERSION}-windows-portable.zip"],
            "android": ["packaging/android/twa-manifest.template.json", "packaging/android/assetlinks.template.json",
                        "packaging/android/build-twa.sh"],
            "ios": ["packaging/ios/README.md", "apple-touch-icon.png"],
            "flatpak_manifest": f"packaging/flatpak/{APPSTREAM_ID}.yml",
            "appstream": f"packaging/{APPSTREAM_ID}.metainfo.xml",
            "desktop": f"packaging/{APPSTREAM_ID}.desktop",
        },
        "skipped": list(skipped or []),
    }
    (dist_dir / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [f"{item['sha256']}  {item['file']}" for item in items]
    (dist_dir / CHECKSUMS_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest


def build_dist(output_dir: str | Path = "dist", *, with_appimage: bool = True, with_windows: bool = True) -> dict[str, Any]:
    assets = verify_store_assets()
    if not assets["ok"]:
        failed = [c["name"] for c in assets["checks"] if not c["ok"]]
        raise PackagingError("Assets de tienda incompletos: " + ", ".join(failed))
    dist_dir = Path(output_dir).expanduser().resolve()
    dist_dir.mkdir(parents=True, exist_ok=True)
    artifacts: list[Path] = []
    skipped: list[str] = []
    artifacts.append(build_tarball(dist_dir))
    if with_windows:
        artifacts.append(build_windows_zip(dist_dir))
    else:
        skipped.append("Windows ZIP: omitido por --no-windows")
    if with_appimage:
        if _find_appimagetool():
            artifacts.append(build_appimage(dist_dir))
        else:
            skipped.append("AppImage: appimagetool no instalado")
    else:
        skipped.append("AppImage: omitido por --no-appimage")
    skipped.append("Android APK/AAB: PWA instalable verificada; el TWA de tienda requiere JDK, Android SDK y host HTTPS (packaging/android/build-twa.sh)")
    skipped.append("iOS IPA: PWA con apple-touch-icon verificada; una IPA nativa requiere macOS y Xcode")
    return write_package_manifest(dist_dir, artifacts, skipped)


def _smoke_version(cmd: list[str], *, env: dict[str, str] | None = None, timeout: float = 60.0) -> tuple[bool, str]:
    try:
        proc = _run(cmd, env=env, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    out = (proc.stdout + proc.stderr).strip()
    ok = proc.returncode == 0 and APP_NAME in out and VERSION in out
    return ok, out[-300:]


def _verify_tarball(path: Path, checks: list[dict[str, Any]], smoke: bool) -> None:
    prefix = f"forja-{VERSION}"
    with tarfile.open(path, "r:gz") as tar:
        names = tar.getnames()
    required = (
        f"{prefix}/bin/forja",
        f"{prefix}/forja/static/manifest.json",
        f"{prefix}/forja/static/sw.js",
        f"{prefix}/forja/static/icon-512.png",
        f"{prefix}/forja/static/apple-touch-icon.png",
        f"{prefix}/packaging/{APPSTREAM_ID}.metainfo.xml",
        f"{prefix}/packaging/{APPSTREAM_ID}.desktop",
        f"{prefix}/packaging/flatpak/{APPSTREAM_ID}.yml",
        f"{prefix}/VERSION",
    )
    missing = [name for name in required if name not in names]
    _check(checks, f"tarball_contents:{path.name}", not missing, "faltan: " + ", ".join(missing) if missing else "ok")
    unwanted = [name for name in names if "/data/" in name or name.endswith((".pyc", ".db")) or "__pycache__" in name]
    _check(checks, f"tarball_clean:{path.name}", not unwanted, "sobran: " + ", ".join(unwanted[:5]) if unwanted else "ok")
    if smoke and not missing:
        with tempfile.TemporaryDirectory(prefix="forja-tar-") as tmp:
            with tarfile.open(path, "r:gz") as tar:
                tar.extractall(tmp, filter="data")
            launcher = Path(tmp) / prefix / "bin" / "forja"
            launcher.chmod(0o755)
            ok, detail = _smoke_version([str(launcher), "--version"])
        _check(checks, f"smoke_tarball:{path.name}", ok, detail)


def _verify_windows_zip(path: Path, checks: list[dict[str, Any]]) -> None:
    prefix = f"forja-{VERSION}"
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            bad = zf.testzip()
            cmd = zf.read(f"{prefix}/Forja.cmd").decode("utf-8", errors="replace") if f"{prefix}/Forja.cmd" in names else ""
    except (OSError, zipfile.BadZipFile, KeyError) as exc:
        _check(checks, f"zip_valid:{path.name}", False, str(exc))
        return
    _check(checks, f"zip_valid:{path.name}", bad is None, f"corrupto: {bad}" if bad else "ok")
    required = (
        f"{prefix}/Forja.cmd",
        f"{prefix}/README.txt",
        f"{prefix}/VERSION",
        f"{prefix}/forja/launch.py",
        f"{prefix}/forja/server.py",
        f"{prefix}/forja/static/manifest.json",
        f"{prefix}/forja/static/sw.js",
        f"{prefix}/forja/static/icon-maskable-512.png",
        f"{prefix}/packaging/{APPSTREAM_ID}.ico",
    )
    missing = [name for name in required if name not in names]
    _check(checks, f"zip_contents:{path.name}", not missing, "faltan: " + ", ".join(missing) if missing else "ok")
    unwanted = [name for name in names if "/data/" in name or name.endswith((".pyc", ".db")) or "__pycache__" in name]
    _check(checks, f"zip_clean:{path.name}", not unwanted, "sobran: " + ", ".join(unwanted[:5]) if unwanted else "ok")
    launcher_ok = "forja.launch" in cmd and "%*" in cmd
    _check(checks, f"zip_launcher:{path.name}", launcher_ok, f"{len(cmd)} bytes")


def verify_dist(dist_dir: str | Path = "dist", *, smoke: bool = True) -> dict[str, Any]:
    dist_dir = Path(dist_dir).expanduser().resolve()
    checks: list[dict[str, Any]] = []
    assets = verify_store_assets()
    _check(checks, "store_assets", assets["ok"], "; ".join(c["name"] for c in assets["checks"] if not c["ok"]))
    manifest_path = dist_dir / MANIFEST_NAME
    manifest: dict[str, Any] = {}
    err = ""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        err = str(exc)
    _check(checks, "manifest",
           bool(manifest) and not err and manifest.get("schema") == PACKAGE_SCHEMA
           and manifest.get("app_id") == APP_ID and manifest.get("version") == VERSION,
           err or str(manifest_path))
    artifacts = manifest.get("artifacts") if isinstance(manifest.get("artifacts"), list) else []
    _check(checks, "artifacts_present", bool(artifacts), f"{len(artifacts)} artefactos")
    if artifacts:
        has_linux = any(str(a.get("file", "")).endswith(".tar.gz") for a in artifacts)
        has_win = any(str(a.get("file", "")).endswith("-windows-portable.zip") for a in artifacts)
        _check(checks, "targets_windows", has_win, "ZIP portable de Windows")
        _check(checks, "targets_linux", has_linux, "tarball Linux")
    for item in artifacts:
        rel = str(item.get("file") or "")
        path = dist_dir / rel
        exists = path.is_file() and "/" not in rel and "\\" not in rel
        digest_ok = exists and sha256_file(path) == item.get("sha256")
        size_ok = exists and path.stat().st_size == item.get("size_bytes")
        _check(checks, f"artifact:{rel}", exists and digest_ok and size_ok,
               f"sha256={item.get('sha256')}" if exists else "no existe")
        if not exists:
            continue
        if path.name.endswith(".tar.gz"):
            _verify_tarball(path, checks, smoke)
        elif path.name.endswith("-windows-portable.zip"):
            _verify_windows_zip(path, checks)
        elif path.name.endswith(".AppImage"):
            _check(checks, f"appimage_exec:{path.name}", os.access(path, os.X_OK), oct(path.stat().st_mode & 0o777))
            if smoke:
                env = dict(os.environ)
                env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
                ok, detail = _smoke_version([str(path), "--version"], env=env, timeout=90)
                _check(checks, f"smoke_appimage:{path.name}", ok, detail)
    sums_path = dist_dir / CHECKSUMS_NAME
    sums_ok = False
    sums_detail = str(sums_path)
    try:
        lines = [ln for ln in sums_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        sums_ok = bool(lines)
        for line in lines:
            expected, name = line.split("  ", 1)
            target = dist_dir / name
            if not target.is_file() or sha256_file(target) != expected:
                sums_ok = False
                sums_detail = f"no coincide: {name}"
                break
    except (OSError, ValueError) as exc:
        sums_detail = str(exc)
    _check(checks, "sha256sums", sums_ok, sums_detail)
    return {"ok": all(c["ok"] for c in checks), "dir": str(dist_dir), "checks": checks, "artifacts": artifacts}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="forja package", description="Empaqueta Forja para tiendas y verifica los artefactos")
    parser.add_argument("--output", default="dist", help="directorio de salida (por defecto dist)")
    parser.add_argument("--no-appimage", action="store_true", help="omite el AppImage")
    parser.add_argument("--no-windows", action="store_true", help="omite el ZIP de Windows")
    parser.add_argument("--verify", nargs="?", const="__OUTPUT__", default=None, metavar="DIR",
                        help="verifica un directorio ya empaquetado (por defecto el de --output)")
    parser.add_argument("--json", action="store_true", help="salida JSON")
    args = parser.parse_args(argv)
    try:
        if args.verify is not None:
            target = args.output if args.verify == "__OUTPUT__" else args.verify
            result = verify_dist(target)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"Forja package verify · {result['dir']} · {'OK' if result['ok'] else 'FALLO'}")
                for check in result["checks"]:
                    mark = "✓" if check["ok"] else "✗"
                    print(f"  {mark} {check['name']} {check['detail']}".rstrip())
            return 0 if result["ok"] else 1
        manifest = build_dist(args.output, with_appimage=not args.no_appimage, with_windows=not args.no_windows)
        result = verify_dist(args.output)
        if args.json:
            print(json.dumps({"manifest": manifest, "verify": result}, ensure_ascii=False, indent=2))
        else:
            print(f"Forja {VERSION} empaquetado en {Path(args.output).resolve()}")
            for item in manifest["artifacts"]:
                print(f"  {item['file']}  {item['size_bytes']} bytes  sha256={item['sha256']}")
            for note in manifest.get("skipped") or []:
                print(f"  (omitido) {note}")
            print(f"Verificación: {'OK' if result['ok'] else 'FALLO'}")
        return 0 if result["ok"] else 1
    except PackagingError as exc:
        print(f"Error de empaquetado: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
