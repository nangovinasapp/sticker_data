"""Generate attachable items (wings, weapons, hats ...) from inputs/item_prompts.json.

Same engine and options as generate.py, with different defaults:
    input   inputs/item_prompts.json
    output  output/item/original/<node>/<node>_1.png        generated (flat colour background)
            output/item/cutout/<node>/<node>_1_cutout.png   transparent, item only
    done    item_prompts.done.json
    export  catalog/items.json (no prompts, BlurHash, "file" -> the transparent cutout)
    aspect  1:1

Usage:
    uv run scripts/items.py                      # all items
    uv run scripts/items.py -n 2                 # 2 versions of each
    uv run scripts/items.py --only flame_greatsword starry_wizard_hat
    uv run scripts/items.py --redo               # generate again (adds new numbers)
"""

import generate

if __name__ == "__main__":
    generate.main(
        defaults={
            "input": str(generate.HERE / "inputs" / "item_prompts.json"),
            "out": str(generate.HERE / "output" / "item"),
            "aspect": "1:1",
            # items never had a sticker outline, so there is nothing to un-border
            "no_noborder": True,
        },
        description="Generate attachable items from inputs/item_prompts.json",
    )
