#!/usr/bin/env python3
"""Crea Forja-<versión>-windows-x64.exe (autoextraíble con Python embebido).

Requiere:
- Zig (para compilar el lanzador PE Windows x64): --zig o variable ZIG.
- El ZIP portable ya construido en dist/ por `python3 -m forja.packaging`.
- python-3.12.10-embed-amd64.zip (se descarga y cachea si no se indica --python-embed).

El .exe resultante extrae la app en %LOCALAPPDATA%\\Forja\\app la primera vez
(y al cambiar de versión), guarda datos en %LOCALAPPDATA%\\Forja\\data y abre
Forja en una ventana propia usando Edge/Chrome en modo app.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WIN_DIR = Path(__file__).resolve().parent
PY_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Construye Forja-<version>-windows-x64.exe")
    parser.add_argument("--zig", default=shutil.which("zig") or "")
    parser.add_argument("--python-embed", default="")
    parser.add_argument("--out", default=str(ROOT / "dist"))
    args = parser.parse_args(argv)
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    out_dir = Path(args.out).expanduser().resolve()
    portable = out_dir / f"forja-{version}-windows-portable.zip"
    if not portable.is_file():
        print(f"Falta {portable}. Ejecuta antes: python3 -m forja.packaging --output dist", file=sys.stderr)
        return 2
    zig = str(Path(args.zig).expanduser()) if args.zig else ""
    if not zig or not Path(zig).is_file():
        found = shutil.which("zig")
        if found:
            zig = found
    if not zig:
        print("Falta Zig. Pasa --zig /ruta/a/zig o exporta ZIG=/ruta/a/zig", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="forja-winexe-") as tmp_s:
        tmp = Path(tmp_s)
        embed = Path(args.python_embed).expanduser() if args.python_embed else tmp / "python-embed.zip"
        if not embed.is_file():
            cache = Path.home() / ".cache" / "forja" / "python-3.12.10-embed-amd64.zip"
            if not cache.is_file():
                cache.parent.mkdir(parents=True, exist_ok=True)
                print("Descargando Python embeddable…")
                urllib.request.urlretrieve(PY_URL, cache)
            embed = cache
        app = tmp / "app"
        with zipfile.ZipFile(portable) as z:
            z.extractall(tmp / "zip")
        inner = next((p for p in (tmp / "zip").iterdir() if p.is_dir()), tmp / "zip")
        shutil.copytree(inner, app)
        py_dir = app / "python"
        with zipfile.ZipFile(embed) as z:
            z.extractall(py_dir)
        (py_dir / "python312._pth").write_text("python312.zip\n.\n..\n#import site\n", encoding="utf-8")
        c_src = (WIN_DIR / "forja_launcher.c").read_text(encoding="utf-8").replace("__FORJA_VERSION__", version)
        c_file = tmp / "forja_launcher.c"
        c_file.write_text(c_src, encoding="utf-8")
        stub = tmp / "Forja.exe"
        cmd = [zig, "cc", "-target", "x86_64-windows-gnu", "-O2", "-Wall", "-Wl,--subsystem,windows", str(c_file), "-o", str(stub)]
        print("Compilando lanzador Windows…")
        subprocess.run(cmd, check=True)
        payload = tmp / "payload.zip"
        with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for path in sorted(app.rglob("*")):
                if path.is_file():
                    zf.write(path, path.relative_to(app).as_posix())
        data = payload.read_bytes()
        footer = b"FJPAYLD1" + struct.pack("<Q", len(data))
        out_exe = out_dir / f"Forja-{version}-windows-x64.exe"
        out_exe.write_bytes(stub.read_bytes() + data + footer)
        digest = sha256_file(out_exe)
        print(f"{out_exe} ({out_exe.stat().st_size} bytes) sha256={digest}")
        # Actualizar SHA256SUMS y manifiesto si existen.
        sums = out_dir / "SHA256SUMS"
        if sums.is_file():
            lines = [ln for ln in sums.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().endswith(out_exe.name)]
            lines.append(f"{digest}  {out_exe.name}")
            sums.write_text("\n".join(lines) + "\n", encoding="utf-8")
        manifest_path = out_dir / "forja-package.json"
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            artifacts = [a for a in manifest.get("artifacts", []) if a.get("file") != out_exe.name]
            artifacts.append({"file": out_exe.name, "sha256": digest, "size_bytes": out_exe.stat().st_size})
            manifest["artifacts"] = artifacts
            win_targets = manifest.setdefault("targets", {}).setdefault("windows", [])
            if out_exe.name not in win_targets:
                win_targets.append(out_exe.name)
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
