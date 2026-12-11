# Flow image batch (Nano Banana)

Generates images through **your own Google Flow account** using the unofficial
[gflow-cli](https://pypi.org/project/gflow-cli/). Image generation uses your
daily Flow quota, not credits.

## One-time setup

```bash
# install uv if you don't have it
curl -LsSf https://astral.sh/uv/install.sh | sh

cd goole_cli
uv sync                                    # creates .venv and installs gflow-cli
uv run playwright install chromium         # browser engine gflow uses (~150 MB)
uv run gflow auth login --browser chrome   # sign in to Google once
uv run gflow doctor                        # optional: check everything works
```

## Use

1. Put your prompts in `prompts.json`:

```json
[
  {"node": "red_dragon", "category": ["Dragon", "Fire"], "prompt": "Create ONE majestic red dragon ..."},
  {"node": "lotus_logo", "category": ["Plant"], "prompt": "a minimalist lotus logo, plain white background"}
]
```

`category` is optional: up to 4 strings, for your own display/grouping. It
doesn't change the image or the output folders.

2. Run:

```bash
uv run generate.py                              # defaults: nano2, 1:1, 1 image each
uv run generate.py --model nano2-lite --aspect 16:9 -n 4
uv run generate.py --only red_dragon            # just one (or more) nodes
uv run generate.py --headed                     # watch the browser while it works
```

Results, one folder per node:

```
output/original/red_dragon/red_dragon_1.png, red_dragon_2.png ...
output/cutout/red_dragon/red_dragon_1_cutout.png ...   (transparent)
```

- Running a node again continues the numbering (`_3`, `_4`, ...); nothing is overwritten.
- Finished nodes are saved in `done.json` and skipped next time, so when the
  daily quota runs out just run it again later. `--redo` ignores it; changing a
  node's prompt also makes it run again.
- Node names become folder/file names: characters other than letters, digits,
  `-` and `_` turn into `_` (e.g. `lotus logo!` -> `lotus_logo`).
- After 3 failures in a row the script stops (usually quota or expired login).
- There is a random 45-120 s pause between nodes (`--wait`). Shorter pauses
  trigger Google's "unusual activity" block (gflow's tests: ~14 images in 10 min
  got blocked; 45-120 s apart passed).
- All runs reuse one Flow project (id saved in `flow_project.txt`), because
  creating a new project per image also looks like a bot. `--new-project` makes a fresh one.

## "WAF rejection (HTTP 403): PUBLIC_ERROR_UNUSUAL_ACTIVITY" (exit 10)

Google's bot check flagged gflow's browser profile (not a ban, nothing charged).
The script stops right away. Wait 30-60 minutes, then run the same command again;
finished nodes are skipped. Using Flow normally in a browser meanwhile helps.
- Run log: `output/log.txt`.

Models: `nano2` = Nano Banana 2.1 (default), `nano2-lite` = Nano Banana 2 Lite.
Nano Banana 3 isn't supported by gflow-cli yet; check later with `uv lock --upgrade && uv sync`.

## Card backgrounds (separate config and output)

```bash
uv run backgrounds.py                    # all scenes in backgrounds.json
uv run backgrounds.py -n 2 --only jungle_temple
uv run backgrounds.py --aspect 1:1       # square instead of the default 3:4 portrait
```

- Input: `backgrounds.json` (same format as prompts.json: `node`, `category`, `prompt`,
  plus an optional `"aspect"` per node: 9:16, 16:9, 1:1, 4:3, 3:4).
- Output: `output_backgrounds/<node>/<node>_1.png, <node>_2.png ...` - full images,
  no cutout, nothing mixed with the stickers in `output/`.
- Finished scenes are remembered in `backgrounds.done.json` (stickers use `done.json`).
- Same options and safety pacing as generate.py (`--wait`, `--model`, `--redo`, ...).
- Prompts ask for a pure environment (no creatures) with a calmer centre, so a
  sticker can be placed on top later.

## Export for your app (no prompts, with BlurHash)

```bash
uv run export.py                 # -> export/stickers.json and export/backgrounds.json
uv run export.py --only backgrounds
uv run export.py --bg "#000000"  # colour behind transparent stickers for the hash
```

Each node keeps every input field except `prompt`, plus an `images` list:

```json
{"node": "red_yellow_dragon", "category": ["Dragon", "Fire", "Light", "Legendary"],
 "images": [{"file": "output/cutout/red_yellow_dragon/red_yellow_dragon_1_cutout.png",
             "original": "output/original/red_yellow_dragon/red_yellow_dragon_1.png",
             "width": 911, "height": 965, "blurhash": "UrK_n7xu~Wof-;Rjs;t7?HR*WBofofR*WAof"}]}
```

- Stickers point `file` at the best transparent version: `output/noborder`
  (from unborder.py) > `output/cutout` > the original. `--with-border` uses `output/cutout`;
  backgrounds have only `file`. Paths are relative to this folder.
- `blurhash` (https://blurha.sh) is a short string your app decodes into a
  blurred placeholder while the real image loads. Transparent stickers are
  hashed on top of `--bg` (default white) because BlurHash has no transparency.
- Nodes without images yet are left out (`--include-empty` keeps them with `images: []`).
- Hashes are cached in `export/.blurhash_cache.json`; re-runs only hash new images.

## Transparent cutouts (automatic)

Every image `generate.py` makes also gets a transparent copy:
`output/original/red_dragon/red_dragon_1.png` -> `output/cutout/red_dragon/red_dragon_1_cutout.png`
(background removed, cropped with a small margin).

**Prompts should ask for a flat chroma-key background.** All prompts in
`prompts.json` end with a block asking for a perfectly flat pure green
(`#00FF00`) background and NO outline / white border (the creature's edge sits
directly on the background). Creatures that
contain green use magenta (`#FF00FF`), blue (`#0000FF`) or orange (`#FF8000`)
instead, so the background colour never appears on the creature. Copy that
ending when you add new nodes.

Cutout modes (`--cutout-mode` in generate.py, `--mode` in cutout.py):

- `key` (default): detects the flat background colour from the image border,
  removes it (also enclosed pockets, e.g. between legs), smooths the edge and
  removes green/magenta fringe. Keeps the white outline. If the border isn't one
  flat colour, it falls back to `ai` automatically.
- `ai`: AI removal (rembg) for any background; model downloads once (~180 MB).
  `--cutout-model isnet-anime` is better for cartoon styles.
- `white`: simple flood fill of the edge colour, no edge smoothing.

```bash
uv run generate.py -n 4                    # generate + auto cutout (key mode)
uv run generate.py --sticker -n 4          # also add a sticker + green-background hint to prompts
uv run generate.py --no-cutout             # generate only
uv run cutout.py output/ --redo            # redo cutouts for everything in output/original
```

- `--no-trim` keeps the full canvas size instead of cropping.

## Remove the white sticker outline

```bash
uv run unborder.py output/                 # every cutout -> output/noborder/<node>/<node>_1.png
uv run unborder.py output/cutout/crystal_unicorn_paladin --gentle --redo
```

- For stickers generated before the prompts dropped the outline. New stickers
  have no outline, so they don't need this step.
- Measures the white outline's width on each image (usually 17-22 px) and peels
  only that band, plus flat sticker-white fill between wings/legs and faint
  traces of the old edge. The new edge is smoothed with no white halo.
- White inside the creature (eyes, scales, water, crystal) is kept.
- `--gentle`: for very white creatures, if they lose a bit of their own white
  at the edge (may leave a few sticker-white patches).
- `--strength 0.8` / `1.3`: peel less / more than the measured width.
- Cutouts are never changed; existing results are skipped unless `--redo`.

## Palette swap (recolour like indexed-colour sprites)

```bash
uv run palette.py extract output/                     # all cutouts -> output/palette/<node>/
uv run palette.py variants output/palette/            # hue-rotated variants of everything
uv run palette.py apply output/palette/red_yellow_dragon/red_yellow_dragon_1_palette.json \
    --set 1:hue=210 --name ice                        # one recolour
```

`extract` writes per image: `<name>_indexed.png` (real 8-bit palette PNG, 128
colours), `<name>_palette.json` (editable colour table) and `<name>_swatch.png`
(shows the colour families). Recolours go to `output/recolor/<node>/<name>_<variant>.png`.

The colours are grouped into families (group 0 = whites/greys/blacks incl. the
sticker outline, then e.g. "red", "cyan"). Edit a family, and all its shades move
together, so shading is kept:

| edit | meaning |
|---|---|
| `1:hue=210` | move family 1 so its average hue is 210 (0 red, 30 orange, 60 yellow, 120 green, 180 cyan, 240 blue, 280 purple, 320 pink) |
| `1:shift=40` | rotate family 1's hue by 40 degrees |
| `1:sat=1.3` | more (>1) or less (<1) saturated |
| `1:light=-0.1` | darker / lighter |
| `0:hue=40` + `0:tint=0.15` | tint the neutrals (whites/greys) |
| `c17=#ff8800` | replace one table entry |

The same keys can be edited in the `groups` section of the JSON instead, then run
`apply` without `--set`. Options for `extract`: `--colors` (16-255),
`--groups`, `--merge` (degrees), `--no-dither`.

## "Flow redirected to its public landing page (/about)" (exit 31)

Google wants the account to "Confirm it's you". The script now opens the
sign-in window automatically once per run: click the main button on the Flow
page, finish Google's check, wait for the Flow app, then it retries.

Manual version:

```bash
uv run gflow auth login --profile default --browser chrome
```

If that still doesn't clear it, open Chrome yourself on gflow's profile and do the
check there (quit Chrome first):

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --user-data-dir="$HOME/Library/Application Support/gflow-cli/profile_default" \
  https://flow.google.com/
```

If https://flow.google.com also shows the landing page in your normal browser,
the account itself has no Flow access (plan or country) and no script can fix that.
