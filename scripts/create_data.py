"""One command for everything: generate, cut out and export a data type.

    uv run scripts/create_data.py character          # inputs/character_prompts.json  -> output/character/
    uv run scripts/create_data.py background         # inputs/background_prompts.json -> output/background/
    uv run scripts/create_data.py item               # inputs/item_prompts.json       -> output/item/
    uv run scripts/create_data.py all                # all three, one after another

Any generate.py option can follow the type:
    uv run scripts/create_data.py character -n 2 --only obsidian_magma_dragon
    uv run scripts/create_data.py item --redo --model nano2-lite
    uv run scripts/create_data.py background --aspect 1:1
    uv run scripts/create_data.py character --help   # list every option

Each run only does what's missing: generates new/changed nodes (paced and
resumable), makes the transparent cutout (character, item), removes old sticker
outlines (character), and refreshes catalog/<name>.json.

To add a new type, add a block to TYPES below and an inputs/<type>_prompts.json.
"""

from __future__ import annotations

import random
import sys
import time

import generate

HERE = generate.HERE

# ---------------------------------------------------------------- settings per type
TYPES = {
    "character": {
        "input": HERE / "inputs" / "character_prompts.json",
        "out": HERE / "output" / "character",   # original/ + cutout/ + noborder/
        "aspect": "1:1",
        # export -> catalog/stickers.json
    },
    "background": {
        "input": HERE / "inputs" / "background_prompts.json",
        "out": HERE / "output" / "background",  # <node>/<node>_1.png, full images
        "aspect": "3:4",
        "no_cutout": True,
        "flat": True,
        # export -> catalog/backgrounds.json
    },
    "item": {
        "input": HERE / "inputs" / "item_prompts.json",
        "out": HERE / "output" / "item",        # original/ + cutout/
        "aspect": "1:1",
        "no_noborder": True,                  # items never had a sticker outline
        # export -> catalog/items.json
    },
}
# pause between types when running "all" and the previous type generated images
PAUSE_BETWEEN_TYPES = (45, 120)


def usage(code: int = 0) -> None:
    print(__doc__.strip().split("\n\nAny")[0])
    print(f"\nTypes: {', '.join(TYPES)}, all")
    sys.exit(code)


def run(kind: str, extra: list[str]) -> int:
    cfg = {k: (str(v) if hasattr(v, "is_absolute") else v) for k, v in TYPES[kind].items()}
    sys.argv = [f"create_data.py {kind}"] + extra
    print(f"\n=== {kind} ({TYPES[kind]['input'].name}) ===")
    return generate.main(defaults=cfg, description=f"Create {kind} data")


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        usage()
    kind, extra = sys.argv[1], sys.argv[2:]
    if kind == "all":
        if "--only" in extra:
            sys.exit("--only can't be used with 'all' (node names differ per type).")
        kinds = list(TYPES)
        for i, k in enumerate(kinds):
            generated = run(k, extra)
            if generated and i < len(kinds) - 1:
                pause = random.uniform(*PAUSE_BETWEEN_TYPES)
                print(f"\nPausing {pause:.0f}s before the next type (keeps Google's bot check calm)...")
                time.sleep(pause)
    elif kind in TYPES:
        run(kind, extra)
    else:
        print(f"Unknown type '{kind}'.")
        usage(2)


if __name__ == "__main__":
    main()
