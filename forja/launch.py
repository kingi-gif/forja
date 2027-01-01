"""Lanzador local de Forja."""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from . import APP_ID, APP_NAME, VERSION
from .server import DEFAULT_PORT, ROOT, default_data_dir

PORT_RANGE = 12



def _open_native_window(url: str) -> bool:
    """Abre Forja en una ventana propia: GTK+WebKit2 en Linux, Edge/Chrome app-mode en Windows/macOS."""
    import shutil as _shutil
    if sys.platform.startswith("win"):
        roots = [os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""), os.environ.get("LOCALAPPDATA", "")]
        for base in roots:
            if not base:
                continue
            for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
                exe = os.path.join(base, rel)
                if os.path.exists(exe):
                    try:
                        subprocess.Popen([exe, f"--app={url}", "--window-size=1280,840", "--no-first-run"],
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        return True
                    except Exception:
                        pass
        return False
    _bin = _shutil.which("edith-app-window") or os.path.expanduser("~/.local/bin/edith-app-window")
    if not os.path.exists(_bin):
        return False
    try:
        subprocess.Popen(
            [_bin, str(url), 'Forja', '/home/luistheking/Proyectos/forja/assets/forja-256.png'],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:
        return False

def _health(port: int, timeout: float = 0.4) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("app_id") == APP_ID and data.get("ok"):
                return data
    except Exception:
        return None
    return None


def _find_running(start: int) -> int | None:
    for port in range(start, start + PORT_RANGE):
        if _health(port):
            return port
    return None


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def cmd_start(args: argparse.Namespace) -> int:
    running = _find_running(int(args.port))
    if running:
        url = f"http://127.0.0.1:{running}/"
        print(f"{APP_NAME} ya está en ejecución: {url}")
        if not args.no_browser:
            if not _open_native_window(url):
                webbrowser.open(url, new=2)
        return 0
    port = next((p for p in range(int(args.port), int(args.port) + PORT_RANGE) if _port_free(p)), None)
    if port is None:
        print("No hay puertos libres para Forja.", file=sys.stderr)
        return 1
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else default_data_dir()
    (data_dir / "logs").mkdir(parents=True, exist_ok=True)
    (data_dir / "run").mkdir(parents=True, exist_ok=True)
    host = "127.0.0.1" if args.local_only else "0.0.0.0"
    log = data_dir / "logs" / "server.log"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env.get("PYTHONPATH", "") if env.get("PYTHONPATH") else "")
    cmd = [sys.executable, "-m", "forja.server", "--host", host, "--port", str(port), "--data-dir", str(data_dir)]
    with open(log, "ab", buffering=0) as logf:
        proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT,
                                start_new_session=True, close_fds=True)
    (data_dir / "run" / "server.json").write_text(json.dumps({"pid": proc.pid, "port": port, "host": host, "version": VERSION}, indent=2), encoding="utf-8")
    deadline = time.time() + 10
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        if _health(port):
            ready = True
            break
        time.sleep(0.15)
    if not ready:
        try:
            if proc.poll() is None:
                proc.terminate()
        except OSError:
            pass
        print(f"{APP_NAME} no respondió al iniciar. Revisa {log}", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{port}/"
    print(f"{APP_NAME} {VERSION} iniciado en {url}")
    if not args.no_browser:
        webbrowser.open(url, new=2)
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else default_data_dir()
    run_file = data_dir / "run" / "server.json"
    if not run_file.is_file():
        print(f"{APP_NAME} no está en ejecución.")
        return 0
    try:
        pid = int(json.loads(run_file.read_text(encoding="utf-8")).get("pid"))
    except Exception:
        run_file.unlink(missing_ok=True)
        return 0

    def ours(p: int) -> bool:
        try:
            return "forja.server" in Path(f"/proc/{p}/cmdline").read_bytes().decode("utf-8", "ignore")
        except OSError:
            return False

    if pid > 1 and ours(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as exc:
            print(f"No se pudo detener {pid}: {exc}")
            return 1
        for _ in range(40):
            if not ours(pid):
                break
            time.sleep(0.1)
    run_file.unlink(missing_ok=True)
    print(f"{APP_NAME} detenido.")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    running = _find_running(int(args.port))
    if running:
        print(f"{APP_NAME} en ejecución: http://127.0.0.1:{running}/")
        return 0
    print(f"{APP_NAME} no está en ejecución.")
    return 1


def cmd_export(args: argparse.Namespace) -> int:
    """Genera el catálogo estático (apps.json, pack.json, meta.json) para subirlo a un CDN."""
    from .service import ForjaService
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else default_data_dir()
    out_dir = Path(args.out).expanduser() if args.out else data_dir / "export"
    out_dir.mkdir(parents=True, exist_ok=True)
    bundle = ForjaService(data_dir).export_catalog()
    files = {
        "apps.json": {"generated_at": bundle["generated_at"], "total": bundle["apps_total"], "items": bundle["apps"]},
        "pack.json": bundle["pack"],
        "meta.json": {"generated_at": bundle["generated_at"], **bundle["meta"]},
        "catalog.json": bundle,
    }
    for name, payload in files.items():
        (out_dir / name).write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Catálogo estático exportado en {out_dir} ({len(bundle['apps'])} apps)")
    print("Súbelo junto con forja/static a Cloudflare Pages / GitHub Pages; no requiere servidor.")
    return 0


def cmd_package(args: argparse.Namespace) -> int:
    from . import packaging

    pkg_argv: list[str] = []
    if args.output:
        pkg_argv += ["--output", args.output]
    if args.no_appimage:
        pkg_argv.append("--no-appimage")
    if args.no_windows:
        pkg_argv.append("--no-windows")
    if args.verify is not None:
        pkg_argv += ["--verify"]
        if args.verify != "__OUTPUT__":
            pkg_argv.append(args.verify)
    if args.package_json:
        pkg_argv.append("--json")
    return packaging.main(pkg_argv)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="forja", description="Forja: tienda de apps")
    parser.add_argument("action", nargs="?", choices=("start", "stop", "status", "export", "package"), default="start")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--out", default=None, help="Carpeta de salida para `forja export`")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--local-only", action="store_true")
    # Opciones de `forja package`.
    parser.add_argument("--output", default=None, help="directorio de salida para package (por defecto dist)")
    parser.add_argument("--no-appimage", action="store_true", help="package: omite el AppImage")
    parser.add_argument("--no-windows", action="store_true", help="package: omite el ZIP de Windows")
    parser.add_argument("--verify", nargs="?", const="__OUTPUT__", default=None, metavar="DIR",
                        help="package: verifica un directorio ya empaquetado")
    parser.add_argument("--json", dest="package_json", action="store_true", help="package: salida JSON")
    args = parser.parse_args(argv)
    if args.action == "start":
        return cmd_start(args)
    if args.action == "stop":
        return cmd_stop(args)
    if args.action == "export":
        return cmd_export(args)
    if args.action == "package":
        return cmd_package(args)
    return cmd_status(args)


if __name__ == "__main__":
    raise SystemExit(main())
