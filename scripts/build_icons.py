"""Run python scripts/build_icons.py after replacing the Theta SVG sources."""
from io import BytesIO
from pathlib import Path
import re
import shutil

from PIL import Image
from resvg_py import svg_to_bytes

STATIC = Path(__file__).resolve().parents[1] / "netcheck" / "static"
BRAND = STATIC / "brand"


def main():
    source = BRAND / "6-theta-app-icon.svg"
    shutil.copyfile(source, BRAND / "favicon.svg")
    # Render at 2x for smooth edges. Pillow packages all three Windows sizes.
    png = svg_to_bytes(svg_path=str(source), width=1024, height=1024)
    tile = Image.open(BytesIO(png)).convert("RGBA")
    for size, name in [(180, "apple-touch-icon"), (192, "icon-192"), (512, "icon-512")]:
        tile.resize((size, size), Image.Resampling.LANCZOS).save(BRAND / f"{name}.png")
    tile.save(BRAND / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])

    # FileResponse serves static pages without templates. Keep one editable source.
    mark = (BRAND / "7-theta-mark-currentcolor.svg").read_text(encoding="utf-8").strip()
    mark = mark.replace("<svg ", '<svg class="brand-mark" aria-hidden="true" ', 1)
    for name in ("index.html", "phone.html", "pin.html"):
        page = STATIC / name
        html = page.read_bytes().decode()
        newline = "\r\n" if "\r\n" in html else "\n"
        result, count = re.subn(r"(?<=<!-- theta-mark -->).*?(?=<!-- /theta-mark -->)",
                                lambda _: mark.replace("\n", newline), html, flags=re.S)
        if count != 1:
            raise ValueError(f"Expected one Theta mark in {name}")
        if result != html:
            page.write_bytes(result.encode())


if __name__ == "__main__":
    main()
