"""Export clean JSON for your app: the input configs without "prompt", plus the
generated image files with their size and a BlurHash (https://blurha.sh) each.

Usage:
    uv run export.py                       # -> export/stickers.json + export/backgrounds.json
    uv run export.py --only stickers       # just one of them
    uv run export.py --bg "#000000"        # colour behind transparent stickers for the hash
    uv run export.py --include-empty       # keep nodes that have no images yet

Output item (stickers):
    {
      "node": "red_yellow_dragon",
      "category": ["Dragon", "Fire", "Light", "Legendary"],
      "images": [
        {"file": "output/noborder/red_yellow_dragon/red_yellow_dragon_1.png",
         "original": "output/original/red_yellow_dragon/red_yellow_dragon_1.png",
         "width": 911, "height": 965, "blurhash": "LVC%j1Ip4V-o_1IpIV%Ki_NHkWxs"}
      ]
    }
For stickers, "file" is the best transparent version that exists:
output/noborder (outline removed by unborder.py) > output/cutout > the original.
--with-border uses output/cutout even when a noborder version exists.
Backgrounds are the same without "original". Every field from the input except
"prompt" is kept (e.g. "aspect"). Paths are relative to this project folder.

BlurHash can't store transparency, so transparent stickers are hashed on top of
--bg (default white). Hashes are cached in export/.blurhash_cache.json, so
re-running is fast; only new or changed images are hashed again.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import blurhash
from PIL import Image

from generate import read_nodes

HERE = Path(__file__).resolve().parent
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
EXPORTS = {
    # name: (input json, output folder, layout)
    "stickers": ("prompts.json", "output", "split"),          # output/original + output/cutout
    "backgrounds": ("backgrounds.json", "output_backgrounds", "flat"),  # output_backgrounds/<node>
}


def numbered_images(folder: Path, base: str) -> list[Path]:
    """<base>_1.png, <base>_2.png ... sorted by number (cutouts excluded)."""
    pat = re.compile(rf"^{re.escape(base)}_(\d+)$")
    found = []
    if folder.is_dir():
        for f in folder.iterdir():
            m = pat.match(f.stem)
            if m and f.suffix.lower() in IMAGE_EXTS:
                found.append((int(m.group(1)), f))
    return [f for _, f in sorted(found)]


def components_for(w: int, h: int, long_side: int) -> tuple[int, int]:
    """More components along the longer side, as BlurHash recommends (1-9 each)."""
    if w >= h:
        return long_side, max(1, min(9, round(long_side * h / w)))
    return max(1, min(9, round(long_side * w / h))), long_side


class Hasher:
    def __init__(self, cache_file: Path, long_side: int, bg: str):
        self.cache_file = cache_file
        self.long_side = long_side
        self.bg = bg
        try:
            self.cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.cache = {}
        self.new = 0

    def info(self, path: Path) -> dict:
        st = path.stat()
        key = f"{path.resolve()}|{st.st_size}|{int(st.st_mtime)}|{self.long_side}|{self.bg}"
        if key not in self.cache:
            with Image.open(path) as im:
                w, h = im.size
                img = im.convert("RGBA")
            if img.getchannel("A").getextrema()[0] < 255:  # has transparency
                base = Image.new("RGBA", img.size, self.bg)
                base.alpha_composite(img)
                img = base
            small = img.convert("RGB")
            small.thumbnail((100, 100))  # hashing a small copy is fast and looks the same
            cx, cy = components_for(w, h, self.long_side)
            self.cache[key] = {"width": w, "height": h,
                               "blurhash": blurhash.encode(small, x_components=cx, y_components=cy)}
            self.new += 1
        return self.cache[key]

    def save(self) -> None:
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.cache_file.write_text(json.dumps(self.cache, indent=0), encoding="utf-8")


def rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(HERE).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def export_one(name: str, hasher: Hasher, out_dir: Path, include_empty: bool,
               with_border: bool = False) -> None:
    input_name, out_folder, layout = EXPORTS[name]
    input_path = HERE / input_name
    if not input_path.exists():
        print(f"{name}: {input_name} not found, skipped")
        return
    raw = json.loads(input_path.read_text(encoding="utf-8"))
    nodes = read_nodes(input_path)  # validates the file the same way generate.py does
    root = HERE / out_folder

    items, total_images, empty = [], 0, 0
    for item_raw, node in zip(raw, nodes):
        folder = node["folder"]
        images = []
        if layout == "split":
            for orig in numbered_images(root / "original" / folder, folder):
                nob = root / "noborder" / folder / f"{orig.stem}.png"
                cut = root / "cutout" / folder / f"{orig.stem}_cutout.png"
                shown = next((f for f in ([cut] if with_border else [nob, cut]) if f.exists()), orig)
                images.append({"file": rel(shown), "original": rel(orig), **hasher.info(shown)})
        else:
            for img in numbered_images(root / folder, folder):
                images.append({"file": rel(img), **hasher.info(img)})

        if not images:
            empty += 1
            if not include_empty:
                continue
        total_images += len(images)
        clean = {k: v for k, v in item_raw.items() if k != "prompt"}
        clean.setdefault("category", [])
        clean["images"] = images
        items.append(clean)

    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{name}.json"
    out_file.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    skipped = f", {empty} without images skipped" if empty and not include_empty else ""
    print(f"{name}: {len(items)} nodes, {total_images} images -> {rel(out_file)}{skipped}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Export app JSON with BlurHash, without prompts")
    ap.add_argument("--only", choices=list(EXPORTS), help="export just one config")
    ap.add_argument("--out", default=str(HERE / "export"), help="folder for the exported JSON")
    ap.add_argument("--components", type=int, default=4,
                    help="BlurHash detail on the longer side (1-9, default 4)")
    ap.add_argument("--bg", default="#ffffff",
                    help="colour behind transparent stickers when hashing (default white)")
    ap.add_argument("--with-border", action="store_true",
                    help="stickers: use output/cutout (with outline) instead of output/noborder")
    ap.add_argument("--include-empty", action="store_true",
                    help="also export nodes that have no images yet (images: [])")
    args = ap.parse_args()
    if not 1 <= args.components <= 9:
        sys.exit("--components must be 1-9")

    out_dir = Path(args.out)
    hasher = Hasher(out_dir / ".blurhash_cache.json", args.components, args.bg)
    for name in ([args.only] if args.only else EXPORTS):
        export_one(name, hasher, out_dir, args.include_empty, args.with_border)
    hasher.save()
    print(f"({hasher.new} new hash{'es' if hasher.new != 1 else ''} computed)")


if __name__ == "__main__":
    main()
