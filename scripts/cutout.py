"""Make image backgrounds transparent (for stickers).

Usage:
    uv run scripts/cutout.py output/character/                     # every PNG/JPG under output/character/
    uv run scripts/cutout.py my_sticker.png              # one file
    uv run scripts/cutout.py output/character/ --mode ai           # AI removal (any background)
    uv run scripts/cutout.py output/character/ --mode white        # simple flood fill of the edge colour
    uv run scripts/cutout.py output/character/ --no-trim           # keep the original canvas size

Where results go (originals are never changed):
  - output/character/ (has an original/ folder)  -> output/character/original/... mirrored into output/character/cutout/...
  - a folder named original/           -> its sibling cutout/ folder
  - anything else                      -> next to the image
  - or choose a folder with --out DIR
Each result is named <name>_cutout.png. Files that already have a *_cutout.png
are skipped unless you pass --redo.

Modes:
  key    (default) Chroma key for flat-colour backgrounds (the prompts ask for pure
         green #00FF00, or magenta/blue/orange for green creatures). Detects the
         background colour from the image border, removes it plus enclosed pockets
         of it, softens the edge and removes colour spill. Keeps white outlines.
  ai     AI background removal with rembg. Works on any background.
         The model is downloaded once on first use (~40-180 MB).
  white  Simple flood fill of the edge colour (no edge smoothing).
If key mode finds a messy (non-flat) border it falls back to ai automatically.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

SUFFIX = "_cutout"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
AI_MODELS = ["isnet-general-use", "isnet-anime", "u2net", "birefnet-general-lite", "birefnet-general"]

_sessions: dict[str, object] = {}


def _session(model: str):
    """Load an AI model once and reuse it."""
    if model not in _sessions:
        from rembg import new_session

        print(f"  loading model {model} (first time downloads it)...")
        _sessions[model] = new_session(model)
    return _sessions[model]


def remove_ai(img: Image.Image, model: str) -> Image.Image:
    from rembg import remove

    return remove(img, session=_session(model), post_process_mask=True)


def remove_key(img: Image.Image, hard: float = 50, soft: float = 220,
               spill_band: int = 6) -> Image.Image | None:
    """Chroma-key a flat background colour. Returns None if the border isn't flat."""
    import numpy as np
    from scipy import ndimage

    rgb = np.asarray(img.convert("RGB")).astype(np.float32)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    border_dist = np.linalg.norm(border - bg, axis=1)
    if np.mean(border_dist < hard) < 0.8:  # border is not one flat colour
        return None

    dist = np.linalg.norm(rgb - bg, axis=2)
    near = dist < hard
    labels, count = ndimage.label(near)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    bg_ids = set(int(i) for i in edge if i)
    # enclosed pockets of background colour (e.g. between legs or wings)
    if count:
        ids = np.arange(1, count + 1)
        sizes = ndimage.sum(near, labels, ids)
        means = ndimage.mean(dist, labels, ids)
        bg_ids |= {int(i) for i, n, m in zip(ids, sizes, means) if n >= 64 and m < hard * 0.5}
    bgmask = np.isin(labels, list(bg_ids))

    alpha = np.where(bgmask, 0.0, 1.0)
    band = ndimage.binary_dilation(bgmask, iterations=3) & ~bgmask
    ramp = np.clip((dist - hard) / (soft - hard), 0.0, 1.0)
    alpha = np.where(band, ramp, alpha)

    # un-mix the background colour from semi-transparent edge pixels
    a = alpha[..., None]
    fg = np.where(a > 0.01, (rgb - (1.0 - a) * bg) / np.maximum(a, 1e-3), rgb)
    fg = np.clip(fg, 0, 255)

    # remove leftover colour spill near the edge (e.g. green fringe)
    key = bg > 160
    other = bg < 100
    if key.any() and other.any() and (key | other).all():
        zone = ndimage.binary_dilation(bgmask, iterations=spill_band) & ~bgmask
        spill = fg[..., key].min(axis=-1) - fg[..., other].max(axis=-1)
        spill = np.where(zone, np.clip(spill, 0, None), 0)
        for c in np.flatnonzero(key):
            fg[..., c] -= spill

    fg[alpha <= 0] = 0  # no hidden background colour under transparent pixels
    out = np.dstack([fg, alpha * 255.0]).round().astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def remove_solid(img: Image.Image, tolerance: int) -> Image.Image:
    """Flood-fill the background colour from every edge pixel that matches a corner."""
    img = img.convert("RGBA")
    w, h = img.size
    bg = img.getpixel((0, 0))
    clear = (0, 0, 0, 0)

    def close(px) -> bool:
        return px[3] != 0 and all(abs(px[i] - bg[i]) <= tolerance for i in range(3))

    # Start from every edge pixel that looks like background, so regions split
    # by the subject (left/right of it) are all removed.
    edge = [(x, 0) for x in range(w)] + [(x, h - 1) for x in range(w)]
    edge += [(0, y) for y in range(h)] + [(w - 1, y) for y in range(h)]
    for xy in edge:
        if close(img.getpixel(xy)):
            ImageDraw.floodfill(img, xy, clear, thresh=tolerance)
    return img


def trim(img: Image.Image, padding: int) -> Image.Image:
    """Crop to the visible pixels plus a little padding."""
    box = img.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if not box:
        return img
    l, t, r, b = box
    w, h = img.size
    return img.crop((max(0, l - padding), max(0, t - padding),
                     min(w, r + padding), min(h, b + padding)))


def output_path(src: Path, dst_dir: Path | None = None) -> Path:
    folder = dst_dir if dst_dir is not None else src.parent
    return folder / f"{src.stem}{SUFFIX}.png"


def cutout_file(src: Path, mode: str = "key", model: str = "isnet-general-use",
                tolerance: int = 30, do_trim: bool = True, padding: int = 12,
                redo: bool = False, dst_dir: Path | None = None) -> Path | None:
    dst = output_path(src, dst_dir)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and not redo:
        return None
    with Image.open(src) as im:
        im.load()
        img = im.convert("RGBA")
    if mode == "key":
        keyed = remove_key(img)
        img = keyed if keyed is not None else remove_ai(img, model)
    elif mode == "ai":
        img = remove_ai(img, model)
    else:
        img = remove_solid(img, tolerance)
    if do_trim:
        img = trim(img, padding)
    img.save(dst)
    return dst


def _is_image(f: Path) -> bool:
    return (f.suffix.lower() in IMAGE_EXTS and not f.stem.endswith(SUFFIX)
            and "cutout" not in f.parts)


def collect(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.is_file() and _is_image(f))
        elif p.is_file():
            files.append(p)
        else:
            print(f"skip (not found): {p}")
    return files


def plan(paths: list[Path], out: Path | None) -> list[tuple[Path, Path | None]]:
    """Pair every source image with the folder its cutout should go to."""
    jobs: list[tuple[Path, Path | None]] = []
    for p in paths:
        p = p.resolve() if p.exists() else p
        if p.is_dir():
            if (p / "original").is_dir():
                src_root, dst_root = p / "original", (out or p / "cutout")
            elif p.name == "original":
                src_root, dst_root = p, (out or p.parent / "cutout")
            else:
                src_root, dst_root = p, out
            for f in collect([src_root]):
                dst = dst_root / f.parent.relative_to(src_root) if dst_root else None
                jobs.append((f, dst))
        else:
            jobs += [(f, out) for f in collect([p])]
    return jobs


def add_args(ap: argparse.ArgumentParser, prefix: str = "") -> None:
    """Shared options (also used by generate.py with prefix 'cutout-')."""
    ap.add_argument(f"--{prefix}mode", default="key", choices=["key", "ai", "white"],
                    help="key = chroma key for flat backgrounds (default); ai = AI removal "
                         "(any background); white = simple flood fill of the edge colour")
    ap.add_argument(f"--{prefix}model", default="isnet-general-use", choices=AI_MODELS,
                    help="AI model: isnet-general-use (default), isnet-anime for cartoon "
                         "stickers, birefnet-general = best quality but big/slow")
    ap.add_argument(f"--{prefix}tolerance", type=int, default=30,
                    help="white mode: how different from the background colour still counts (0-255)")
    ap.add_argument(f"--{prefix}padding", type=int, default=12, help="pixels kept around the sticker")
    ap.add_argument("--no-trim", action="store_true", help="keep the full canvas, don't crop")


def main() -> None:
    ap = argparse.ArgumentParser(description="Make image backgrounds transparent")
    ap.add_argument("paths", nargs="+", type=Path, help="image files or folders")
    add_args(ap)
    ap.add_argument("--redo", action="store_true", help="overwrite existing *_cutout.png")
    ap.add_argument("--out", type=Path, help="folder to save cutouts in (keeps subfolders)")
    args = ap.parse_args()

    jobs = plan(args.paths, args.out)
    if not jobs:
        sys.exit("No images found.")
    print(f"{len(jobs)} image(s) to process")
    made = 0
    for f, dst_dir in jobs:
        try:
            dst = cutout_file(f, args.mode, args.model, args.tolerance,
                              not args.no_trim, args.padding, args.redo, dst_dir)
        except Exception as exc:  # keep going on one bad file
            print(f"  FAIL {f.name}: {exc}")
            continue
        if dst:
            made += 1
            print(f"  ok   {dst}")
        else:
            print(f"  skip {f.name} (already done)")
    print(f"Done: {made} transparent image(s) made.")


if __name__ == "__main__":
    main()
