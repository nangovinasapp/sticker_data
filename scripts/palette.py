"""Palette swapping for the stickers (like old indexed-colour sprites).

1) extract: turn cutouts into an indexed image (a small colour table + a map of
   which table entry each pixel uses), and group the table into colour families.

    uv run scripts/palette.py extract output/character/                 # every image in output/character/cutout
    uv run scripts/palette.py extract some_cutout.png --colors 64 --groups 5

   For each image this writes, in output/character/palette/<node>/:
     <name>_indexed.png   the indexed image (real 8-bit palette PNG)
     <name>_palette.json  the colour table and the colour families - edit this
     <name>_swatch.png    picture of the families so you can see which is which

2) apply: recolour from the (edited) palette file.

    uv run scripts/palette.py apply output/character/palette/x/x_1_palette.json --name gold
    uv run scripts/palette.py apply x_1_palette.json --set 1:hue=45 --set 2:sat=1.3 --name gold

   Result: output/character/recolor/<node>/<name>_<variant>.png (transparent, same size as the cutout)

3) variants: quick colour variants by rotating every colour family's hue.

    uv run scripts/palette.py variants x_1_palette.json --shifts 60,120,180,240,300

How to edit (in the JSON "groups", or with --set GROUP:key=value):
    hue    = 210    move the family so its average hue becomes 210 degrees
                    (0 red, 30 orange, 60 yellow, 120 green, 180 cyan,
                     210 sky blue, 240 blue, 280 purple, 320 pink)
    shift  = 40     rotate the family's hue by +40 degrees
    sat    = 1.3    saturation x1.3 (0 = grey, 1 = unchanged)
    light  = -0.1   lighter/darker (-1 .. 1, small steps like 0.05-0.15)
Group 0 is always the neutrals (whites, greys, blacks, incl. the white sticker
outline): only "light" applies to it, or give it "hue" + "tint" (0-1) to colour it.
A single table entry can be replaced with --set c17=#ff8800 (or "new_hex" in JSON).
Shading is kept because every shade in a family moves together.
"""

from __future__ import annotations

import argparse
import colorsys
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent.parent  # project root (scripts live in scripts/)
IMAGE_EXTS = {".png", ".webp"}
HUE_NAMES = [(15, "red"), (45, "orange"), (70, "yellow"), (160, "green"), (195, "cyan"),
             (255, "blue"), (290, "purple"), (335, "magenta"), (361, "red")]


# ---------------------------------------------------------------- helpers
def hex_of(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*[int(round(c)) for c in rgb])


def rgb_of(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    if len(h) != 6:
        raise ValueError(f"bad colour {hex_str!r}, use #rrggbb")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def hue_name(deg: float) -> str:
    return next(name for limit, name in HUE_NAMES if deg < limit)


def is_neutral(h: float, l: float, s: float) -> bool:
    return s < 0.18 or l < 0.08 or l > 0.93


def out_dirs(src: Path) -> tuple[Path, str]:
    """output/character/cutout/<node>/<file> -> (output/character/palette/<node>, stem without _cutout)."""
    stem = src.stem[:-7] if src.stem.endswith("_cutout") else src.stem
    parts = src.resolve().parts
    if "cutout" in parts:
        i = len(parts) - 1 - parts[::-1].index("cutout")
        root = Path(*parts[:i])
        node = Path(*parts[i + 1:-1]) if i + 1 < len(parts) - 1 else Path(stem)
        return root / "palette" / node, stem
    return src.parent / "palette", stem


def weighted_hue_kmeans(hues: np.ndarray, weights: np.ndarray, k: int, iters: int = 40):
    """k-means on the colour wheel (hues in degrees), weighted by pixel count."""
    k = max(1, min(k, len(hues)))
    vec = np.stack([np.cos(np.radians(hues)), np.sin(np.radians(hues))], axis=1)
    centers = [vec[np.argmax(weights)]]
    while len(centers) < k:  # farthest-point start, biased by weight
        d = np.min([1 - vec @ c for c in centers], axis=0) * np.sqrt(weights)
        centers.append(vec[np.argmax(d)])
    centers = np.array(centers)
    for _ in range(iters):
        labels = np.argmax(vec @ centers.T, axis=1)
        new = np.array([(vec[labels == j] * weights[labels == j, None]).sum(0)
                        if np.any(labels == j) else centers[j] for j in range(k)])
        new /= np.linalg.norm(new, axis=1, keepdims=True) + 1e-9
        if np.allclose(new, centers):
            break
        centers = new
    return np.argmax(vec @ centers.T, axis=1)


def merge_close(hues: np.ndarray, w: np.ndarray, labels: np.ndarray, merge_deg: float,
                min_share: float) -> np.ndarray:
    """Merge families whose average hues are close, and fold tiny families (<1%) in."""
    labels = labels.copy()

    def avg(j):
        m = labels == j
        a = np.radians(hues[m])
        return math.degrees(math.atan2((np.sin(a) * w[m]).sum(), (np.cos(a) * w[m]).sum())) % 360

    def dist(a, b):
        d = abs(a - b) % 360
        return min(d, 360 - d)

    total = w.sum()
    while True:
        ids = sorted(set(labels))
        if len(ids) < 2:
            return labels
        avgs = {j: avg(j) for j in ids}
        pairs = sorted((dist(avgs[a], avgs[b]), a, b) for i, a in enumerate(ids) for b in ids[i + 1:])
        d, a, b = pairs[0]
        tiny = [j for j in ids if w[labels == j].sum() / total < min_share]
        if d < merge_deg:
            labels[labels == b] = a
        elif tiny:
            t = tiny[0]
            nearest = min((j for j in ids if j != t), key=lambda j: dist(avgs[t], avgs[j]))
            labels[labels == t] = nearest
        else:
            return labels


# ---------------------------------------------------------------- extract
def extract(src: Path, colors: int, groups: int, dither: bool, redo: bool,
            merge_deg: float = 30) -> Path | None:
    folder, stem = out_dirs(src)
    pal_file = folder / f"{stem}_palette.json"
    if pal_file.exists() and not redo:
        print(f"  skip {src.name} (palette exists, --redo to rebuild)")
        return None
    folder.mkdir(parents=True, exist_ok=True)

    img = Image.open(src).convert("RGBA")
    arr = np.asarray(img)
    alpha = arr[..., 3]
    visible = arr[alpha > 0][:, :3]
    if len(visible) == 0:
        print(f"  skip {src.name} (fully transparent)")
        return None

    # build the colour table from visible pixels only (transparent area ignored)
    sample = visible[np.random.default_rng(0).choice(len(visible), min(len(visible), 250_000),
                                                     replace=False)]
    strip = Image.fromarray(sample.reshape(1, -1, 3), "RGB")
    pal_img = strip.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, kmeans=3)
    n = len(pal_img.getpalette()) // 3
    n = min(n, colors)

    rgb = Image.fromarray(arr[..., :3], "RGB")
    idx_img = rgb.quantize(palette=pal_img,
                           dither=Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE)
    idx = np.asarray(idx_img).copy()
    palette = np.array(pal_img.getpalette()[: n * 3]).reshape(-1, 3)
    idx[idx >= n] = n - 1

    counts = np.bincount(idx[alpha > 0], minlength=n)
    used = counts > 0

    # colour families
    hls = [colorsys.rgb_to_hls(*(palette[i] / 255.0)) for i in range(n)]
    group_of = np.zeros(n, dtype=int)
    chroma = [i for i in range(n) if used[i] and not is_neutral(*hls[i])]
    if chroma:
        hues = np.array([hls[i][0] * 360 for i in chroma])
        w = counts[chroma].astype(float)
        labels = merge_close(hues, w, weighted_hue_kmeans(hues, w, groups), merge_deg,
                             min_share=0.01 * counts.sum() / max(w.sum(), 1))
        order = sorted(set(labels), key=lambda j: -w[labels == j].sum())
        remap = {j: r + 1 for r, j in enumerate(order)}
        for i, lab in zip(chroma, labels):
            group_of[i] = remap[lab]

    group_list = []
    for g in range(group_of.max() + 1):
        members = [i for i in range(n) if used[i] and group_of[i] == g]
        if not members and g != 0:
            continue
        w = counts[members].astype(float) if members else np.array([0.0])
        avg = (palette[members] * w[:, None]).sum(0) / max(w.sum(), 1) if members else [128] * 3
        if g == 0:
            name, avg_hue = "neutral (whites / greys / blacks)", None
        else:
            ang = [hls[i][0] * 2 * math.pi for i in members]
            avg_hue = round(math.degrees(math.atan2((np.sin(ang) * w).sum(),
                                                    (np.cos(ang) * w).sum())) % 360, 1)
            name = hue_name(avg_hue)
        group_list.append({"group": g, "name": name, "avg_hex": hex_of(avg), "avg_hue": avg_hue,
                           "share": round(float(w.sum()) / max(counts.sum(), 1), 3),
                           "hue": None, "shift": 0, "sat": 1.0, "light": 0.0, "tint": 0.0})

    # indexed PNG: reserve one extra entry for fully transparent pixels
    t_index = n
    idx_out = idx.copy()
    idx_out[alpha == 0] = t_index
    p_img = Image.fromarray(idx_out.astype(np.uint8), "P")
    flat = palette.flatten().tolist() + [0, 0, 0]
    p_img.putpalette(flat)
    p_img.save(folder / f"{stem}_indexed.png", transparency=t_index, optimize=True)

    data = {
        "source": str(src.resolve()),
        "indexed": f"{stem}_indexed.png",
        "transparent_index": t_index,
        "how_to": "Edit 'groups' (hue, shift, sat, light; tint for group 0) or a colour's "
                  "'new_hex', then: uv run scripts/palette.py apply <this file> --name <variant>",
        "groups": group_list,
        "colors": [{"index": i, "hex": hex_of(palette[i]), "group": int(group_of[i]),
                    "pixels": int(counts[i]), "new_hex": None} for i in range(n) if used[i]],
    }
    pal_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    draw_swatch(data, folder / f"{stem}_swatch.png")
    print(f"  ok   {pal_file}  ({int(used.sum())} colours, {len(group_list)} families)")
    return pal_file


def draw_swatch(data: dict, path: Path) -> None:
    by_group: dict[int, list] = {}
    for c in sorted(data["colors"], key=lambda c: colorsys.rgb_to_hls(
            *[v / 255 for v in rgb_of(c["hex"])])[1]):
        by_group.setdefault(c["group"], []).append(c["hex"])
    cell, label_w = 18, 260
    width = label_w + cell * max(len(v) for v in by_group.values())
    height = cell * 2 * len(data["groups"])
    im = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(im)
    for row, g in enumerate(data["groups"]):
        y = row * cell * 2
        d.text((6, y + 10), f"group {g['group']}: {g['name']} {int(g['share'] * 100)}%", fill="black")
        for j, hx in enumerate(by_group.get(g["group"], [])):
            d.rectangle((label_w + j * cell, y + 4, label_w + (j + 1) * cell - 1, y + cell * 2 - 4),
                        fill=hx)
    im.save(path)


# ---------------------------------------------------------------- apply
def parse_sets(sets: list[str] | None) -> tuple[dict, dict]:
    group_edits: dict[int, dict] = {}
    color_edits: dict[int, str] = {}
    for item in sets or []:
        if item.startswith("c") and "=" in item:  # c17=#ff8800
            k, v = item[1:].split("=", 1)
            color_edits[int(k)] = v
            continue
        try:
            g, kv = item.split(":", 1)
            key, val = kv.split("=", 1)
            group_edits.setdefault(int(g), {})[key.strip()] = float(val)
        except ValueError:
            sys.exit(f"bad --set {item!r}; use GROUP:key=value (e.g. 1:hue=210) or c17=#ff8800")
    return group_edits, color_edits


def recolor_table(data: dict, group_edits: dict, color_edits: dict, extra_shift: float = 0):
    groups = {g["group"]: dict(g) for g in data["groups"]}
    for g, edits in group_edits.items():
        if g not in groups:
            sys.exit(f"group {g} does not exist (have {sorted(groups)})")
        unknown = set(edits) - {"hue", "shift", "sat", "light", "tint"}
        if unknown:
            sys.exit(f"unknown key(s) {unknown}; use hue, shift, sat, light, tint")
        groups[g].update(edits)

    table = {}
    for c in data["colors"]:
        i, g = c["index"], groups[c["group"]]
        override = color_edits.get(i) or c.get("new_hex")
        if override:
            table[i] = rgb_of(override)
            continue
        h, l, s = colorsys.rgb_to_hls(*[v / 255 for v in rgb_of(c["hex"])])
        l = min(1.0, max(0.0, l + float(g.get("light") or 0)))
        if c["group"] == 0:
            if g.get("hue") is not None and float(g.get("tint") or 0) > 0:
                h, s = float(g["hue"]) / 360, min(1.0, s + float(g["tint"]))
        else:
            shift = float(g.get("shift") or 0) + extra_shift
            if g.get("hue") is not None and g.get("avg_hue") is not None:
                shift += float(g["hue"]) - float(g["avg_hue"])
            h = (h + shift / 360) % 1.0
            s = min(1.0, max(0.0, s * float(g.get("sat") if g.get("sat") is not None else 1)))
        table[i] = tuple(int(round(v * 255)) for v in colorsys.hls_to_rgb(h, l, s))
    return table


def render(pal_file: Path, table: dict, name: str) -> Path:
    data = json.loads(pal_file.read_text(encoding="utf-8"))
    idx = np.asarray(Image.open(pal_file.parent / data["indexed"]))
    src = Path(data["source"])
    if src.exists():
        alpha = np.asarray(Image.open(src).convert("RGBA"))[..., 3]
    else:  # fall back to the indexed image's own on/off transparency
        alpha = np.where(idx == data["transparent_index"], 0, 255).astype(np.uint8)
    lut = np.zeros((256, 3), dtype=np.uint8)
    for i, rgb in table.items():
        lut[i] = rgb
    out = np.dstack([lut[idx], alpha])
    folder = pal_file.parent / "recolor"
    parts = list(pal_file.parent.parts)
    if "palette" in parts:
        i = len(parts) - 1 - parts[::-1].index("palette")
        parts[i] = "recolor"
        folder = Path(*parts)
    folder.mkdir(parents=True, exist_ok=True)
    stem = pal_file.stem[: -len("_palette")] if pal_file.stem.endswith("_palette") else pal_file.stem
    dst = folder / f"{stem}_{name}.png"
    Image.fromarray(out, "RGBA").save(dst)
    return dst


def find_palettes(paths: list[Path]) -> list[Path]:
    found = []
    for p in paths:
        if p.is_dir():
            found += sorted(p.rglob("*_palette.json"))
        elif p.exists():
            found.append(p)
        else:
            print(f"skip (not found): {p}")
    return found


# ---------------------------------------------------------------- CLI
def main() -> None:
    ap = argparse.ArgumentParser(description="Palette swapping for stickers")
    sub = ap.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("extract", help="make indexed image + editable palette")
    e.add_argument("paths", nargs="+", type=Path, help="cutout images or folders (output/character/ works)")
    e.add_argument("--colors", type=int, default=128, help="size of the colour table (16-255)")
    e.add_argument("--groups", type=int, default=6, help="number of colour families (besides neutrals)")
    e.add_argument("--merge", type=float, default=30,
                   help="merge colour families whose hues are closer than this (degrees)")
    e.add_argument("--no-dither", action="store_true",
                   help="flat colour areas instead of dithered gradients (more banding)")
    e.add_argument("--redo", action="store_true")

    a = sub.add_parser("apply", help="recolour from a palette file")
    a.add_argument("palettes", nargs="+", type=Path, help="*_palette.json files or folders")
    a.add_argument("--set", action="append", metavar="EDIT",
                   help="GROUP:key=value (hue, shift, sat, light, tint) or cINDEX=#rrggbb; repeatable")
    a.add_argument("--name", default="recolor", help="variant name used in the output file name")

    v = sub.add_parser("variants", help="hue-rotated colour variants")
    v.add_argument("palettes", nargs="+", type=Path)
    v.add_argument("--shifts", default="60,120,180,240,300", help="hue rotations in degrees")

    args = ap.parse_args()

    if args.cmd == "extract":
        if not 16 <= args.colors <= 255:
            sys.exit("--colors must be between 16 and 255")
        files = []
        for p in args.paths:
            if p.is_dir():
                root = p / "cutout" if (p / "cutout").is_dir() else p
                files += sorted(f for f in root.rglob("*") if f.suffix.lower() in IMAGE_EXTS
                                and "palette" not in f.parts and "recolor" not in f.parts
                                and not f.stem.endswith("_indexed"))
            elif p.exists():
                files.append(p)
        if not files:
            sys.exit("No images found.")
        print(f"{len(files)} image(s)")
        for f in files:
            extract(f, args.colors, args.groups, not args.no_dither, args.redo, args.merge)
        return

    pals = find_palettes(args.palettes)
    if not pals:
        sys.exit("No *_palette.json found. Run `uv run scripts/palette.py extract output/character/` first.")
    for pf in pals:
        data = json.loads(pf.read_text(encoding="utf-8"))
        if args.cmd == "apply":
            ge, ce = parse_sets(args.set)
            print(f"  ok   {render(pf, recolor_table(data, ge, ce), args.name)}")
        else:
            for s in [float(x) for x in args.shifts.split(",") if x.strip()]:
                dst = render(pf, recolor_table(data, {}, {}, extra_shift=s), f"hue{int(s):03d}")
                print(f"  ok   {dst}")


if __name__ == "__main__":
    main()
