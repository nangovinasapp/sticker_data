"""Generate card backgrounds (no cutout) from inputs/background_prompts.json into output/background/.

Same engine and options as generate.py, with different defaults:
    input   inputs/background_prompts.json
    output  output/background/<node>/<node>_1.png, <node>_2.png, ...
    done    background_prompts.done.json (separate from the stickers)
    aspect  3:4 portrait (a node can set its own "aspect" in the JSON)
    cutout  off (backgrounds stay full images)

Usage:
    uv run scripts/backgrounds.py                    # all backgrounds
    uv run scripts/backgrounds.py -n 2               # 2 images per background
    uv run scripts/backgrounds.py --only jungle_temple
    uv run scripts/backgrounds.py --aspect 1:1       # square, e.g. for the card's art box
    uv run scripts/backgrounds.py --redo             # generate again (adds new numbers)
"""

import generate

if __name__ == "__main__":
    generate.main(
        defaults={
            "input": str(generate.HERE / "inputs" / "background_prompts.json"),
            "out": str(generate.HERE / "output" / "background"),
            "aspect": "3:4",
            "no_cutout": True,
            "flat": True,
        },
        description="Generate card backgrounds from inputs/background_prompts.json",
    )
