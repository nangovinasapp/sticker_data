"""Generate card backgrounds (no cutout) from backgrounds.json into output_backgrounds/.

Same engine and options as generate.py, with different defaults:
    input   backgrounds.json
    output  output_backgrounds/<node>/<node>_1.png, <node>_2.png, ...
    done    backgrounds.done.json (separate from the stickers)
    aspect  3:4 portrait (a node can set its own "aspect" in the JSON)
    cutout  off (backgrounds stay full images)

Usage:
    uv run backgrounds.py                    # all backgrounds
    uv run backgrounds.py -n 2               # 2 images per background
    uv run backgrounds.py --only jungle_temple
    uv run backgrounds.py --aspect 1:1       # square, e.g. for the card's art box
    uv run backgrounds.py --redo             # generate again (adds new numbers)
"""

import generate

if __name__ == "__main__":
    generate.main(
        defaults={
            "input": str(generate.HERE / "backgrounds.json"),
            "out": str(generate.HERE / "output_backgrounds"),
            "aspect": "3:4",
            "no_cutout": True,
            "flat": True,
        },
        description="Generate card backgrounds from backgrounds.json",
    )
