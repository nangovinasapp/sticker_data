# Flow image batch (Nano Banana)

Generates images through **your own Google Flow account** using the unofficial
[gflow-cli](https://pypi.org/project/gflow-cli/). Image generation uses your
daily Flow quota, not credits.

## Project layout

```
inputs/     <type>_prompts.json   what to generate (character, background, item)
scripts/    all Python scripts    run them from the project folder: uv run scripts/<name>.py ...
state/      <type>_prompts.done.json   which nodes are already generated (local only, not in git)
output/     character/ background/ item/   generated images
catalog/     stickers.json backgrounds.json items.json   data for other repos
```

## Using the data from another repo

This repo (`git@github.com:nangovinasapp/sticker_data.git`, branch `main`) is the
data source. Another project only needs two things from it: the **JSON files in
`catalog/`** and the **image files they point to**. Everything else (scripts,
prompts, `.done.json`) is for producing the data.

### What's in the repo for you

| JSON | Contents | Images it points to |
|---|---|---|
| `catalog/stickers.json` | characters / monsters | `output/character/noborder/<node>/<node>_N.png` - transparent PNG, no outline |
| `catalog/backgrounds.json` | card backgrounds | `output/background/<node>/<node>_N.png` - full image, 3:4 portrait (896x1200) |
| `catalog/items.json` | wings, weapons, hats, armor ... | `output/item/cutout/<node>/<node>_N_cutout.png` - transparent PNG |
| `catalog/data_config.json` | every category of the app, with the nodes in each | - (refers to the files above by `node`) |

Original renders (green-screen) and cutouts with the white outline are **not**
pushed; the JSON never points at them.

### JSON format (all three files)

A list of nodes. Each node:

```json
{
  "node": "obsidian_magma_dragon",
  "category": ["Dragon", "Fire", "Volcanic", "Dark"],
  "images": [
    {
      "file": "output/character/noborder/obsidian_magma_dragon/obsidian_magma_dragon_1.png",
      "width": 847,
      "height": 760,
      "blurhash": "UcM%+e%M.8s:MwaeRjxa_Nt7f+o0x^t7tRRj"
    }
  ]
}
```

| Field | Type | Meaning |
|---|---|---|
| `node` | string | Unique id within its file (snake_case). Stable - use it as your key. |
| `category` | string[] (0-4) | Tags for grouping, e.g. type (`Dragon`), element (`Fire`), theme (`Royal`). |
| `images` | object[] | One or more versions of the node, in order `_1`, `_2`, ... Nodes without images are left out. |
| `images[].file` | string | Path **relative to the repo root**. |
| `images[].width` / `height` | int | Pixel size, so you can reserve space before loading. |
| `images[].blurhash` | string | [BlurHash](https://blurha.sh) placeholder; decode it to show a blurred preview while the image loads. Transparent images were hashed on white. |
| `aspect` | string, optional | Only if set in the input (e.g. `"1:1"`). |

Prompts are never exported.

### `data_config.json` - the app's categories

All categories from the three catalogs merged into one sorted list (each
category once, even if spelled with different case or spaces), with the nodes
that carry it, grouped by catalog. Use it to build category menus/filters, then
look the nodes up in the matching catalog file by `node`.

```json
{
  "sources": {"backgrounds": "catalog/backgrounds.json", "items": "catalog/items.json",
              "stickers": "catalog/stickers.json"},
  "category_count": 81,
  "categories": [
    {
      "name": "Fire",
      "slug": "fire",
      "count": 13,
      "nodes": {
        "backgrounds": ["volcanic_crater", "dragon_lair_treasure"],
        "items": ["flame_greatsword", "samurai_kabuto_helmet", "dragon_scale_shield", "phoenix_feather_cape"],
        "stickers": ["red_yellow_dragon", "obsidian_magma_dragon", "..."]
      }
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `sources` | Catalog name -> file. The keys are also the keys of every `nodes` object. |
| `categories[].name` | Display name. Sorted A-Z. |
| `categories[].slug` | Lower-case id (`ancient_egypt`), safe for URLs and keys. |
| `categories[].count` | Total nodes in this category across all catalogs. |
| `categories[].nodes.<catalog>` | Node ids in that catalog with this category (empty list if none). |

Only nodes that have images are included, so every id can be found in its catalog.

### Option A - git submodule (recommended: versioned, works offline)

```bash
# in the other repo
git submodule add git@github.com:nangovinasapp/sticker_data.git data/stickers
git commit -m "add sticker data"

# later, to get the newest data
git submodule update --remote data/stickers
git commit -am "update sticker data"
```

Then read `data/stickers/catalog/stickers.json` and join each `file` onto `data/stickers/`.
Fresh clones of the other repo need `git clone --recurse-submodules` (or
`git submodule update --init`).

To download only what's needed (skips scripts and inputs):

```bash
git clone --filter=blob:none --sparse git@github.com:nangovinasapp/sticker_data.git
cd sticker_data
git sparse-checkout set export output/character/noborder output/background output/item/cutout
```

### Option B - load over HTTP (no clone)

Every path becomes a URL by prefixing it:

```
https://raw.githubusercontent.com/nangovinasapp/sticker_data/main/<path>
```

e.g. `https://raw.githubusercontent.com/nangovinasapp/sticker_data/main/catalog/stickers.json`.
Replace `main` with a commit SHA or tag to pin a version (recommended for
production, so new data doesn't change under you).

- **Public repo:** works directly. A CDN alternative with caching:
  `https://cdn.jsdelivr.net/gh/nangovinasapp/sticker_data@main/<path>`.
- **Private repo:** raw URLs need a token
  (`Authorization: Bearer <github token with read access>`); don't ship that token
  in a client app - fetch on your server/build step instead, or use Option A.

### Example: TypeScript

```ts
type DataImage = { file: string; width: number; height: number; blurhash: string };
type DataNode = { node: string; category: string[]; images: DataImage[]; aspect?: string };

const BASE = "https://raw.githubusercontent.com/nangovinasapp/sticker_data/main/";

async function load(kind: "stickers" | "backgrounds" | "items"): Promise<DataNode[]> {
  const res = await fetch(`${BASE}catalog/${kind}.json`);
  return res.json();
}

const stickers = await load("stickers");
const fire = stickers.filter(s => s.category.includes("Fire"));
const url = BASE + fire[0].images[0].file;          // image URL
const placeholder = fire[0].images[0].blurhash;      // decode with the `blurhash` npm package
```

BlurHash decoders: `blurhash` / `react-blurhash` (web, React), `react-native-blurhash`,
`flutter_blurhash` (Flutter), `blurhash-python` (Python), plus Swift/Kotlin libraries
listed on https://blurha.sh.

### Example: Python (submodule or local clone)

```python
import json
from pathlib import Path

ROOT = Path("data/stickers")                       # where the repo is checked out
stickers = json.loads((ROOT / "catalog/stickers.json").read_text())
for s in stickers:
    img = s["images"][0]
    print(s["node"], s["category"], ROOT / img["file"], img["width"], img["height"])
```

### For whoever updates the data

Run the pipeline, then commit `catalog/` together with the image folders, so the
JSON and the files always match:

```bash
uv run scripts/create_data.py all        # generate what's new, cut out, refresh catalog/*.json
git add export output inputs
git commit -m "data: <what changed>"
git push
```

## One command (everything)

```bash
uv run scripts/create_data.py character    # inputs/character_prompts.json  -> generate, cutout, noborder -> catalog/stickers.json
uv run scripts/create_data.py background   # inputs/background_prompts.json -> generate -> catalog/backgrounds.json
uv run scripts/create_data.py item         # inputs/item_prompts.json       -> generate, cutout -> catalog/items.json
uv run scripts/create_data.py all          # all three, one after another (with a pause between them)
```

Any option can follow the type, e.g. `uv run scripts/create_data.py character -n 2 --only obsidian_magma_dragon`
or `uv run scripts/create_data.py item --redo`. `uv run scripts/create_data.py character --help` lists them all.
Per-type settings (input file, output folder, aspect, steps) are in the `TYPES` block at the
top of `scripts/create_data.py`; add a block there plus `inputs/<type>_prompts.json` for a new type.
The older commands (`scripts/generate.py`, `scripts/backgrounds.py`, `scripts/items.py`) still work and do the same.

Everything generated lives under `output/`, one folder per type:

```
output/
├── character/   original/  cutout/  noborder/   (+ palette/ recolor/ from scripts/palette.py)
├── background/  <node>/<node>_1.png
└── item/        original/  cutout/
```

Each run does all steps, in order, and only what's missing:

1. Generates images for new or changed nodes in `inputs/character_prompts.json` (paced, resumable).
2. Makes the transparent cutout: `output/character/cutout/<node>/<node>_N_cutout.png`.
3. Makes the borderless version: `output/character/noborder/<node>/<node>_N.png` (removes
   the white outline from older stickers; newer stickers have no outline and are
   copied as is).
4. Refreshes `catalog/stickers.json` (no prompts, BlurHash, `file` -> noborder).

Steps 2-4 also catch up on images made earlier, so running the same command
with nothing new to generate just fills in anything missing and refreshes the export.

Useful flags: `-n 2` (images per node), `--only NODE`, `--redo`,
`--gentle` (noborder for very white creatures), `--no-noborder`, `--no-export`.
The separate scripts (`scripts/cutout.py`, `scripts/unborder.py`, `scripts/export.py`) still work for
redoing one step, e.g. `uv run scripts/unborder.py output/character/ --redo`.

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

1. Put your prompts in `inputs/character_prompts.json`:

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
uv run scripts/generate.py                              # defaults: nano2, 1:1, 1 image each
uv run scripts/generate.py --model nano2-lite --aspect 16:9 -n 4
uv run scripts/generate.py --only red_dragon            # just one (or more) nodes
uv run scripts/generate.py --headed                     # watch the browser while it works
```

Results, one folder per node:

```
output/character/original/red_dragon/red_dragon_1.png, red_dragon_2.png ...
output/character/cutout/red_dragon/red_dragon_1_cutout.png ...   (transparent)
```

- Running a node again continues the numbering (`_3`, `_4`, ...); nothing is overwritten.
- Finished nodes are saved in `state/character_prompts.done.json` and skipped next time, so when the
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
- Run log: `output/<type>/log.txt`.

Models: `nano2` = Nano Banana 2.1 (default), `nano2-lite` = Nano Banana 2 Lite.
Nano Banana 3 isn't supported by gflow-cli yet; check later with `uv lock --upgrade && uv sync`.

## Card backgrounds (separate config and output)

```bash
uv run scripts/backgrounds.py                    # all scenes in inputs/background_prompts.json
uv run scripts/backgrounds.py -n 2 --only jungle_temple
uv run scripts/backgrounds.py --aspect 1:1       # square instead of the default 3:4 portrait
```

- Input: `inputs/background_prompts.json` (same format as character_prompts.json: `node`, `category`, `prompt`,
  plus an optional `"aspect"` per node: 9:16, 16:9, 1:1, 4:3, 3:4).
- Output: `output/background/<node>/<node>_1.png, <node>_2.png ...` - full images,
  no cutout, kept apart from the stickers in `output/character/`.
- Finished scenes are remembered in `state/background_prompts.done.json` (stickers use `state/character_prompts.done.json`).
- Same options and safety pacing as scripts/generate.py (`--wait`, `--model`, `--redo`, ...).
- Prompts ask for a pure environment (no creatures) with a calmer centre, so a
  sticker can be placed on top later.

## Attachable items (wings, weapons, hats ...)

```bash
uv run scripts/items.py                          # all items in inputs/item_prompts.json
uv run scripts/items.py -n 2 --only flame_greatsword starry_wizard_hat
```

- Input: `inputs/item_prompts.json` (same format: `node`, `category`, `prompt`).
  20 items: wings (angel, bat, crystal fairy, mechanical), weapons (flame
  greatsword, frost katana, bone axe, thunder spear, crystal staff), headwear
  (wizard hat, demon crown, pharaoh headdress, samurai helmet), armor (two
  shields, pauldrons, vine gauntlet) and accessories (phoenix cape, shadow
  cloak, sunstone amulet).
- Prompts ask for the item alone (no character, hands or mannequin), straight-on
  view, wings symmetric from the back, weapons vertical, on a flat chroma-key
  background with no outline - so the cutout shows only the item.
- Output: `output/item/original/<node>/<node>_1.png` and the transparent
  `output/item/cutout/<node>/<node>_1_cutout.png` (no noborder step: items never
  have an outline). `catalog/items.json` points `file` at the cutout.
- Finished items are remembered in `state/item_prompts.done.json`. Same pacing and
  options as scripts/generate.py.

## Export for your app (no prompts, with BlurHash)

```bash
uv run scripts/export.py                 # -> catalog/stickers.json, backgrounds.json, items.json + data_config.json
uv run scripts/export.py --only backgrounds
uv run scripts/export.py --bg "#000000"  # colour behind transparent stickers for the hash
```

Each node keeps every input field except `prompt`, plus an `images` list:

```json
{"node": "red_yellow_dragon", "category": ["Dragon", "Fire", "Light", "Legendary"],
 "images": [{"file": "output/character/cutout/red_yellow_dragon/red_yellow_dragon_1_cutout.png",
             "width": 911, "height": 965, "blurhash": "UrK_n7xu~Wof-;Rjs;t7?HR*WBofofR*WAof"}]}
```

- Stickers point `file` at the best transparent version: `output/character/noborder`
  (from scripts/unborder.py) > `output/character/cutout` > the original. `--with-border` uses `output/character/cutout`;
  backgrounds have only `file`. Paths are relative to this folder.
- `blurhash` (https://blurha.sh) is a short string your app decodes into a
  blurred placeholder while the real image loads. Transparent stickers are
  hashed on top of `--bg` (default white) because BlurHash has no transparency.
- Nodes without images yet are left out (`--include-empty` keeps them with `images: []`).
- Hashes are cached in `catalog/.blurhash_cache.json`; re-runs only hash new images.

## Transparent cutouts (automatic)

Every image `scripts/generate.py` makes also gets a transparent copy:
`output/character/original/red_dragon/red_dragon_1.png` -> `output/character/cutout/red_dragon/red_dragon_1_cutout.png`
(background removed, cropped with a small margin).

**Prompts should ask for a flat chroma-key background.** All prompts in
`inputs/character_prompts.json` end with a block asking for a perfectly flat pure green
(`#00FF00`) background and NO outline / white border (the creature's edge sits
directly on the background). Creatures that
contain green use magenta (`#FF00FF`), blue (`#0000FF`) or orange (`#FF8000`)
instead, so the background colour never appears on the creature. Copy that
ending when you add new nodes.

Cutout modes (`--cutout-mode` in scripts/generate.py, `--mode` in scripts/cutout.py):

- `key` (default): detects the flat background colour from the image border,
  removes it (also enclosed pockets, e.g. between legs), smooths the edge and
  removes green/magenta fringe. Keeps the white outline. If the border isn't one
  flat colour, it falls back to `ai` automatically.
- `ai`: AI removal (rembg) for any background; model downloads once (~180 MB).
  `--cutout-model isnet-anime` is better for cartoon styles.
- `white`: simple flood fill of the edge colour, no edge smoothing.

```bash
uv run scripts/generate.py -n 4                    # generate + auto cutout (key mode)
uv run scripts/generate.py --sticker -n 4          # also add a sticker + green-background hint to prompts
uv run scripts/generate.py --no-cutout             # generate only
uv run scripts/cutout.py output/character/ --redo            # redo cutouts for everything in output/character/original
```

- `--no-trim` keeps the full canvas size instead of cropping.

## Remove the white sticker outline

```bash
uv run scripts/unborder.py output/character/                 # every cutout -> output/character/noborder/<node>/<node>_1.png
uv run scripts/unborder.py output/character/cutout/crystal_unicorn_paladin --gentle --redo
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
uv run scripts/palette.py extract output/character/                     # all cutouts -> output/character/palette/<node>/
uv run scripts/palette.py variants output/character/palette/            # hue-rotated variants of everything
uv run scripts/palette.py apply output/character/palette/red_yellow_dragon/red_yellow_dragon_1_palette.json \
    --set 1:hue=210 --name ice                        # one recolour
```

`extract` writes per image: `<name>_indexed.png` (real 8-bit palette PNG, 128
colours), `<name>_palette.json` (editable colour table) and `<name>_swatch.png`
(shows the colour families). Recolours go to `output/character/recolor/<node>/<name>_<variant>.png`.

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
