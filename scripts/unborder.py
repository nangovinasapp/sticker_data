"""Remove the white die-cut sticker outline from cutouts.

Usage:
    uv run scripts/unborder.py output/character/                      # every cutout in output/character/cutout
    uv run scripts/unborder.py some_cutout.png              # one file
    uv run scripts/unborder.py output/character/ --strength 1.5       # peel a bit deeper
    uv run scripts/unborder.py output/character/ --redo               # overwrite existing results

Results (cutouts are never changed):
    output/character/cutout/<node>/<node>_1_cutout.png  ->  output/character/noborder/<node>/<node>_1.png

How it works: it finds white / near-white pixels that are connected to the
transparent outside, measures how thick that white band is, and removes only
that band. White inside the creature (eyes, scales, water) that is deeper than
the outline is kept. The new edge is smoothed and the leftover white halo is
taken out of the edge pixels.

Flat sticker-white patches that touch the edge (e.g. fill between wings and
legs) are removed too. If a very white creature loses a bit of its own white
at the edge, redo it with --gentle, which keeps those patches:
    uv run scripts/unborder.py output/character/cutout/crystal_unicorn_paladin --gentle --redo
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

SUFFIX = "_cutout"
IMAGE_EXTS = {".png", ".webp"}


def remove_border(img: Image.Image, strength: float = 1.0, white_min: int = 170,
                  white_spread: int = 50, padding: int = 12,
                  aggressive: bool = True) -> tuple[Image.Image, float]:
    """Return (image without the white outline, measured outline thickness in px)."""
    from scipy import ndimage

    arr = np.asarray(img.convert("RGBA")).astype(np.float32)
    rgb, alpha = arr[..., :3], arr[..., 3] / 255.0
    outside = alpha < 0.5

    lo, hi = rgb.min(axis=2), rgb.max(axis=2)
    whiteish = (lo >= white_min) & (hi - lo <= white_spread) & ~outside

    # white regions that touch the outside = candidates for the outline
    labels, _ = ndimage.label(whiteish)
    touching = np.unique(labels[ndimage.binary_dilation(outside, iterations=2) & whiteish])
    band = np.isin(labels, touching[touching > 0])
    if not band.any():
        return img, 0.0

    # Is there an outline at all? With a sticker outline almost the whole outer
    # edge is white; without one (newer prompts) only a few white bits touch it.
    dist = ndimage.distance_transform_edt(~outside)
    edge_ring = (dist >= 2) & (dist < 5)
    if edge_ring.any() and band[edge_ring].mean() < 0.5:
        return img, 0.0

    # How thick is the outline? Walk inward ring by ring (1 px each) from the
    # outside; the outline ends where less than half of a ring is still white.
    thickness = 0.0
    for r in range(1, 120):
        ring = (dist >= r) & (dist < r + 1)
        n = ring.sum()
        if n == 0 or band[ring].sum() / n < 0.5:
            thickness = float(r)
            break
    thickness = min(max(thickness, 2.0), 100.0)
    if thickness < 8 or thickness >= 45:  # real sticker outlines measure ~15-25 px
        return img, 0.0

    reach = thickness * strength + 2
    remove = band & (dist <= reach)
    # near-white semi-transparent pixels right at the old edge
    remove |= whiteish & (alpha < 1.0) & (dist <= reach + 1)

    # enclosed pockets of flat sticker-white (e.g. between legs and wings): big,
    # very white and almost texture-free, so painted white details are kept
    flat = (lo >= 228) & (hi - lo <= 22) & ~outside & ~remove
    plabels, count = ndimage.label(flat)
    if count:
        ids = np.arange(1, count + 1)
        area = ndimage.sum(flat, plabels, ids)
        lum = rgb.mean(axis=2)
        std = np.sqrt(np.maximum(ndimage.mean(lum ** 2, plabels, ids)
                                 - ndimage.mean(lum, plabels, ids) ** 2, 0))
        min_area = max(150.0, (thickness ** 2) * 1.5)
        lum_all = rgb.mean(axis=2)
        boxes = ndimage.find_objects(plabels)

        def dark_surround(i: int) -> bool:
            """Sticker fill sits against dark line art; painted white sits against light paint."""
            sl = boxes[i - 1]
            sl = tuple(slice(max(0, x.start - 4), x.stop + 4) for x in sl)
            m = plabels[sl] == i
            ring = ndimage.binary_dilation(m, iterations=3) & ~m & ~outside[sl] & ~remove[sl]
            if not ring.any():
                return False
            vals = lum_all[sl][ring]
            return float(np.median(vals)) < 120 or float(np.mean(vals < 90)) >= 0.4

        pockets = np.array([i for i in ids[(area >= min_area) & (std <= 6)] if dark_surround(i)],
                           dtype=int)
        if len(pockets):
            pocket_mask = np.isin(plabels, pockets)
            # take the soft white rim around each pocket too
            rim = ndimage.binary_dilation(pocket_mask, iterations=max(2, int(thickness * 0.25)))
            remove |= pocket_mask | (rim & whiteish)
        # small flat-white slivers (e.g. in torn wings) only when they sit right
        # next to the outside or a removed area, so eye glints etc. are kept
        cleared = outside | remove
        near = ndimage.distance_transform_edt(~cleared) <= thickness
        small = np.array([i for i in ids[(area >= 40) & (area < min_area) & (std <= 6)]
                          if dark_surround(i)], dtype=int)
        if len(small):
            touching_small = np.unique(plabels[near & np.isin(plabels, small)])
            touching_small = touching_small[touching_small > 0]
            if len(touching_small):
                mask = np.isin(plabels, touching_small)
                remove |= mask | (ndimage.binary_dilation(mask, iterations=2) & whiteish)
    if aggressive:
        # also remove flat-white patches touching the new edge, whatever surrounds
        # them (good for creatures with no white parts; can cut white creatures)
        for _ in range(2):
            cleared = outside | remove
            edge_near = ndimage.binary_dilation(cleared, iterations=2)
            flat2 = (lo >= 228) & (hi - lo <= 22) & ~cleared
            l2, c2 = ndimage.label(flat2)
            if not c2:
                break
            hit = np.unique(l2[edge_near & flat2])
            hit = hit[hit > 0]
            if not len(hit):
                break
            ids2 = np.arange(1, c2 + 1)
            area2 = ndimage.sum(flat2, l2, ids2)
            lum2 = rgb.mean(axis=2)
            std2 = np.sqrt(np.maximum(ndimage.mean(lum2 ** 2, l2, ids2)
                                      - ndimage.mean(lum2, l2, ids2) ** 2, 0))
            ok = set(ids2[(area2 >= 40) & (std2 <= 6)].tolist())
            sel = [i for i in hit if i in ok]
            if not sel:
                break
            mask = np.isin(l2, sel)
            remove |= mask | (ndimage.binary_dilation(mask, iterations=3) & whiteish)

    # faint traces of the outline's outer edge: semi-transparent pixels in the old
    # outline zone, and tiny specks left there after the white was removed
    zone = dist <= reach + 1
    remove |= zone & (alpha < 0.9)
    kept = (alpha >= 0.5) & ~remove
    slabels, scount = ndimage.label(kept)
    if scount:
        sids = np.arange(1, scount + 1)
        sizes = ndimage.sum(kept, slabels, sids)
        in_zone = ndimage.maximum(zone.astype(np.uint8), slabels, sids)
        specks = sids[(sizes < 30) & (in_zone > 0)]
        if len(specks):
            remove |= np.isin(slabels, specks)
    new_alpha = np.where(remove, 0.0, alpha)

    # soften the new edge: pixels next to the removed band fade by how white they are
    edge = ndimage.binary_dilation(remove, iterations=2) & ~remove & (new_alpha > 0)
    to_white = np.linalg.norm(255.0 - rgb, axis=2)
    ramp = np.clip(to_white / 180.0, 0.0, 1.0)
    new_alpha = np.where(edge, np.minimum(new_alpha, ramp), new_alpha)

    # un-mix the white from those edge pixels so no light halo remains
    a = new_alpha[..., None]
    unmixed = np.clip((rgb - (1.0 - a) * 255.0) / np.maximum(a, 1e-3), 0, 255)
    rgb = np.where(edge[..., None] & (a > 0.01), unmixed, rgb)
    rgb[new_alpha <= 0] = 0

    out = Image.fromarray(np.dstack([rgb, new_alpha * 255.0]).round().astype(np.uint8), "RGBA")
    box = out.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if box:
        l, t, r, b = box
        out = out.crop((max(0, l - padding), max(0, t - padding),
                        min(out.width, r + padding), min(out.height, b + padding)))
    return out, thickness


def target_for(src: Path) -> Path:
    stem = src.stem[: -len(SUFFIX)] if src.stem.endswith(SUFFIX) else src.stem
    parts = list(src.resolve().parts)
    if "cutout" in parts[:-1]:
        i = len(parts) - 2 - parts[-2::-1].index("cutout")
        parts[i] = "noborder"
        return Path(*parts[:-1]) / f"{stem}.png"
    return src.with_name(f"{stem}_noborder.png")


def collect(paths: list[Path]) -> list[Path]:
    files = []
    for p in paths:
        if p.is_dir():
            root = p / "cutout" if (p / "cutout").is_dir() else p
            files += sorted(f for f in root.rglob("*") if f.suffix.lower() in IMAGE_EXTS
                            and "noborder" not in f.parts)
        elif p.exists():
            files.append(p)
        else:
            print(f"skip (not found): {p}")
    return files


def main() -> None:
    ap = argparse.ArgumentParser(description="Remove the white sticker outline from cutouts")
    ap.add_argument("paths", nargs="+", type=Path, help="cutout images or folders (output/character/ works)")
    ap.add_argument("--strength", type=float, default=1.0,
                    help="how deep to peel relative to the measured outline (default 1.0)")
    ap.add_argument("--padding", type=int, default=12, help="transparent margin kept around it")
    ap.add_argument("--redo", action="store_true", help="overwrite existing results")
    ap.add_argument("--gentle", action="store_true",
                    help="keep flat-white patches touching the edge (for very white creatures; "
                         "may leave a few sticker-white patches)")
    args = ap.parse_args()

    files = collect(args.paths)
    if not files:
        sys.exit("No cutout images found.")
    print(f"{len(files)} image(s)")
    for f in files:
        dst = target_for(f)
        if dst.exists() and not args.redo:
            print(f"  skip {f.name} (done, --redo to overwrite)")
            continue
        try:
            with Image.open(f) as im:
                out, thick = remove_border(im.convert("RGBA"), args.strength,
                                           padding=args.padding, aggressive=not args.gentle)
        except Exception as exc:
            print(f"  FAIL {f.name}: {exc}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        out.save(dst)
        note = f"outline ~{thick:.0f}px removed" if thick else "no outline found, copied as is"
        print(f"  ok   {dst}  ({note})")


if __name__ == "__main__":
    main()
