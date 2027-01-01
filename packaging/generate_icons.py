#!/usr/bin/env python3
"""Genera los iconos PNG/ICO del PWA y de tiendas a partir de forja/static/icon.svg."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "forja" / "static"
SVG = STATIC / "icon.svg"
PACKAGING = ROOT / "packaging"

# Fondo completo (full-bleed) para icono maskable y apple-touch-icon: el arte
# queda dentro de la zona segura y el sistema puede recortar en cualquier forma.
FULL_BLEED_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#f59e0b"/>
      <stop offset="0.55" stop-color="#ea580c"/>
      <stop offset="1" stop-color="#7c2d12"/>
    </linearGradient>
  </defs>
  <rect width="512" height="512" fill="url(#bg)"/>
  <g transform="translate(96 108) scale(1.25)">
    <path d="M70 170h116l22-34H48z" fill="#1c1917"/>
    <path d="M92 136V92h72v44" fill="none" stroke="#fff7ed" stroke-width="18" stroke-linejoin="round"/>
    <path d="M128 58l58 34H70z" fill="#fff7ed"/>
    <rect x="56" y="184" width="144" height="18" rx="9" fill="#fff7ed"/>
    <circle cx="192" cy="72" r="20" fill="#fde68a"/>
  </g>
</svg>
"""


def _render(svg: Path, out: Path, size: int) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    if shutil.which("rsvg-convert"):
        subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size), str(svg), "-o", str(out)], check=True)
        return
    try:
        from PIL import Image  # type: ignore
    except Exception as exc:  # pragma: no cover
        raise SystemExit(f"Falta rsvg-convert o Pillow para generar {out}: {exc}") from exc
    img = Image.new("RGBA", (size, size), (234, 88, 12, 255))
    img.save(out)


def _build_ico(png: Path, out: Path) -> None:
    try:
        from PIL import Image  # type: ignore
    except Exception as exc:  # pragma: no cover
        raise SystemExit(f"Falta Pillow para generar {out}: {exc}") from exc
    with Image.open(png) as img:
        img.convert("RGBA").save(out, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def main() -> int:
    STATIC.mkdir(parents=True, exist_ok=True)
    PACKAGING.mkdir(parents=True, exist_ok=True)
    # Iconos normales del PWA (esquinas redondeadas).
    _render(SVG, STATIC / "icon-192.png", 192)
    _render(SVG, STATIC / "icon-512.png", 512)
    # Iconos full-bleed (maskable de Android y apple-touch-icon de iOS).
    tmp_svg = STATIC / ".full-bleed.svg"
    tmp_svg.write_text(FULL_BLEED_SVG, encoding="utf-8")
    try:
        _render(tmp_svg, STATIC / "icon-maskable-512.png", 512)
        _render(tmp_svg, STATIC / "apple-touch-icon.png", 180)
    finally:
        tmp_svg.unlink(missing_ok=True)
    # Iconos de tienda/escritorio/Windows.
    store_png = PACKAGING / "org.edith.Forja.png"
    _render(SVG, store_png, 256)
    _build_ico(store_png, PACKAGING / "org.edith.Forja.ico")
    print(f"Iconos generados en {STATIC} y {PACKAGING}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
