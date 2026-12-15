"""Batch-generate images with Google Flow (Nano Banana) via gflow-cli.

Input: inputs/character_prompts.json, a list of nodes:
    [
      {"node": "red_dragon", "category": ["Dragon", "Fire"], "prompt": "Create ONE ..."},
      {"node": "lotus_logo", "category": ["Plant"], "prompt": "a minimalist lotus logo ..."}
    ]
"category" is optional: a list of up to 4 strings (used for display; it does
not change the image or the output folders).

Output (one folder per node):
    output/character/original/<node>/<node>_1.png, <node>_2.png, ...
    output/character/cutout/<node>/<node>_1_cutout.png, ...      (transparent copies)
Running a node again adds new numbers (_5, _6, ...) instead of overwriting.

Usage:
    uv run scripts/generate.py                       # all nodes in inputs/character_prompts.json
    uv run scripts/generate.py --model nano2-lite --aspect 16:9 -n 4
    uv run scripts/generate.py --only red_dragon     # just these node(s)
    uv run scripts/generate.py --input other.json --out my_images
    uv run scripts/generate.py --redo                # ignore the .done.json file, run everything again
    uv run scripts/generate.py --sticker             # add a sticker / white-background hint to prompts
    uv run scripts/generate.py --no-cutout           # skip the automatic background removal

Finished nodes are remembered in <input name>.done.json (node + prompt). If your daily quota
runs out, run the script again later and it continues with the unfinished ones.
Change a node's prompt and it counts as new again.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from PIL import Image

import cutout

HERE = Path(__file__).resolve().parent.parent  # project root (scripts live in scripts/)
STICKER_HINT = ("centered and fully visible, no outline and no white border, on a "
                "perfectly flat solid pure chroma-key green (#00FF00) background with no "
                "gradient, no shadow and no glow on the background, no green on the subject, "
                "no text")
EXIT_FLOW_LANDING = 31  # gflow: Flow redirected to /about (usually "Confirm it's you")
EXIT_RATE_LIMIT = 4     # gflow: daily / per-minute quota reached
EXIT_WAF = 10           # gflow: Google's bot check (PUBLIC_ERROR_UNUSUAL_ACTIVITY)
PROJECT_FILE = HERE / "flow_project.txt"
# Models your Flow account offers that gflow-cli supports:
#   nano2      = Nano Banana 2.1
#   nano2-lite = Nano Banana 2 Lite
# (Nano Banana 3 has no gflow-cli alias yet; nano-pro/imagen4 are not on your account.)
MODELS = ["nano2", "nano2-lite"]
ASPECTS = ["9:16", "16:9", "1:1", "4:3", "3:4"]
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_CATEGORIES = 4


def find_gflow() -> str:
    """Prefer the gflow installed in this project's .venv."""
    local = Path(sys.executable).parent / "gflow"
    if local.exists():
        return str(local)
    found = shutil.which("gflow")
    if not found:
        sys.exit("gflow not found. Run `uv sync` in this folder first.")
    return found


def safe_name(node: str) -> str:
    """Make a node name safe as a folder/file name (keeps letters, digits, - and _)."""
    name = re.sub(r"[^\w\-]+", "_", node.strip(), flags=re.UNICODE).strip("_")
    return name or "node"


def read_nodes(path: Path) -> list[dict]:
    if not path.exists():
        sys.exit(f"Input file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.exit(f"{path.name} is not valid JSON: {exc}")
    if not isinstance(data, list):
        sys.exit(f'{path.name} must be a list like [{{"node": "...", "prompt": "..."}}]')

    nodes, problems = [], []
    for n, item in enumerate(data, 1):
        if not isinstance(item, dict):
            problems.append(f"item {n} is not an object")
            continue
        node = str(item.get("node", "")).strip()
        prompt = str(item.get("prompt", "")).strip()
        if not node or not prompt:
            problems.append(f'item {n} needs both "node" and "prompt"')
            continue
        category = item.get("category", [])
        if isinstance(category, str):
            category = [category]
        if (not isinstance(category, list)
                or not all(isinstance(c, str) and c.strip() for c in category)):
            problems.append(f'"{node}": "category" must be a list of strings')
            continue
        if len(category) > MAX_CATEGORIES:
            problems.append(f'"{node}": "category" has {len(category)} items '
                            f"(max {MAX_CATEGORIES})")
            continue
        aspect = item.get("aspect")
        if aspect is not None and aspect not in ASPECTS:
            problems.append(f'"{node}": "aspect" must be one of {", ".join(ASPECTS)}')
            continue
        nodes.append({"node": node, "folder": safe_name(node), "prompt": prompt,
                      "category": [c.strip() for c in category], "aspect": aspect})
    if problems:
        sys.exit("Problems in " + path.name + ":\n  " + "\n  ".join(problems))
    return nodes


def read_done(path: Path) -> set[tuple[str, str]]:
    if not path.exists():
        return set()
    try:
        return {(d["node"], d["prompt"]) for d in json.loads(path.read_text(encoding="utf-8"))}
    except (json.JSONDecodeError, KeyError, TypeError):
        print(f"warning: could not read {path.name}, treating everything as not done")
        return set()


def mark_done(path: Path, node: str, prompt: str) -> None:
    items = []
    if path.exists():
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            items = []
    items = [d for d in items if d.get("node") != node]  # keep only the latest prompt per node
    items.append({"node": node, "prompt": prompt,
                  "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def next_index(folder: Path, base: str) -> int:
    """Next free number for <base>_<n>.png in folder."""
    pattern = re.compile(rf"^{re.escape(base)}_(\d+)$")
    nums = [int(m.group(1)) for f in folder.glob(f"{base}_*")
            if (m := pattern.match(f.stem))]
    return max(nums, default=0) + 1


def collect_new_images(tmp: Path, dest: Path, base: str) -> list[Path]:
    """Move gflow's files from tmp into dest as <base>_<n>.<ext>."""
    dest.mkdir(parents=True, exist_ok=True)
    files = sorted((f for f in tmp.rglob("*") if f.suffix.lower() in IMAGE_EXTS),
                   key=lambda f: f.stat().st_mtime)
    moved = []
    n = next_index(dest, base)
    for f in files:
        target = dest / f"{base}_{n}{f.suffix.lower()}"
        shutil.move(str(f), target)
        moved.append(target)
        n += 1
    shutil.rmtree(tmp, ignore_errors=True)
    return moved


def get_project(gflow: str, args: argparse.Namespace) -> str | None:
    """Reuse one Flow project for every run (creating many projects looks like a bot)."""
    if args.project:
        return args.project
    if PROJECT_FILE.exists() and not args.new_project:
        pid = PROJECT_FILE.read_text(encoding="utf-8").strip()
        if pid:
            return pid
    print("Creating one Flow project to reuse for all runs...")
    res = subprocess.run([gflow, "project", "create", "--name", "Sticker batch",
                          "--profile", args.profile, "-o", "id"],
                         capture_output=True, text=True)
    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    if res.returncode != 0 or not lines:
        print("  could not create a project, continuing without one "
              f"(exit {res.returncode}): {res.stderr.strip()[-300:]}")
        return None
    pid = lines[-1]
    PROJECT_FILE.write_text(pid + "\n", encoding="utf-8")
    print(f"  project {pid} (saved in {PROJECT_FILE.name})")
    return pid


def numbered(folder: Path, base: str) -> list[Path]:
    """<base>_1.png, <base>_2.png ... in number order."""
    pat = re.compile(rf"^{re.escape(base)}_(\d+)$")
    found = []
    if folder.is_dir():
        for f in folder.iterdir():
            m = pat.match(f.stem)
            if m and f.suffix.lower() in IMAGE_EXTS:
                found.append((int(m.group(1)), f))
    return [f for _, f in sorted(found)]


def finish_images(images: list[Path], cutout_dir: Path, args: argparse.Namespace) -> tuple[int, int]:
    """Make the missing cutout (transparent) and noborder (outline removed) files.

    cutout:   output/character/cutout/<node>/<name>_cutout.png
    noborder: output/character/noborder/<node>/<name>.png  (copy of the cutout if it has no outline)
    """
    import unborder

    noborder_dir = cutout_dir.parent.parent / "noborder" / cutout_dir.name
    made_cut = made_nob = 0
    for img in images:
        cut = cutout_dir / f"{img.stem}{cutout.SUFFIX}.png"
        if not cut.exists():
            try:
                cutout.cutout_file(img, args.cutout_mode, args.cutout_model, args.cutout_tolerance,
                                   not args.no_trim, args.cutout_padding, dst_dir=cutout_dir)
                made_cut += 1
                print(f"  -> cutout: {cut.name}")
            except Exception as exc:  # never stop the batch for a cutout problem
                print(f"  -> cutout FAILED for {img.name}: {exc}")
                continue
        if args.no_noborder:
            continue
        nob = noborder_dir / f"{img.stem}.png"
        if not nob.exists():
            try:
                with Image.open(cut) as im:
                    out, thick = unborder.remove_border(im.convert("RGBA"),
                                                        aggressive=not args.gentle)
                nob.parent.mkdir(parents=True, exist_ok=True)
                out.save(nob)
                made_nob += 1
                what = f"outline ~{thick:.0f}px removed" if thick else "no outline, copied"
                print(f"  -> noborder: {nob.name} ({what})")
            except Exception as exc:
                print(f"  -> noborder FAILED for {img.name}: {exc}")
    return made_cut, made_nob


def catch_up(nodes: list[dict], out_root: Path, args: argparse.Namespace) -> None:
    """Fill in cutouts / noborder images missing for any earlier image of these nodes."""
    total_cut = total_nob = 0
    for item in nodes:
        folder = item["folder"]
        images = numbered(out_root / "original" / folder, folder)
        if not images:
            continue
        cut_dir = out_root / "cutout" / folder
        nob_dir = out_root / "noborder" / folder
        missing = [i for i in images
                   if not (cut_dir / f"{i.stem}{cutout.SUFFIX}.png").exists()
                   or (not args.no_noborder and not (nob_dir / f"{i.stem}.png").exists())]
        if missing:
            print(f"  {item['node']}: finishing {len(missing)} earlier image(s)")
            c, n = finish_images(missing, cut_dir, args)
            total_cut += c
            total_nob += n
    if total_cut or total_nob:
        print(f"Caught up: {total_cut} cutout(s), {total_nob} noborder image(s).")


def run_export(input_path: Path, out_root: Path, args: argparse.Namespace) -> None:
    """Refresh catalog/<name>.json (no prompts, with BlurHash) for this input."""
    try:
        import export
    except ImportError as exc:
        print(f"Export skipped ({exc}). Run `uv sync`, then `uv run scripts/export.py`.")
        return
    name = {"character_prompts": "stickers", "background_prompts": "backgrounds",
            "item_prompts": "items"}.get(input_path.stem, input_path.stem)
    hasher = export.Hasher(HERE / "catalog" / ".blurhash_cache.json", 4, "#ffffff")
    export.export_config(name, input_path, out_root, "flat" if args.flat else "split",
                         hasher, HERE / "catalog", include_empty=False, with_border=False)
    hasher.save()
    export.build_data_config(HERE / "catalog")  # categories merged across all catalogs


def generate_nodes(todo: list[dict], args: argparse.Namespace, out_root: Path,
                   done_file: Path, log_file: Path) -> int:
    """Generate every node in todo with gflow (with pacing, re-login and stop rules)."""
    gflow = find_gflow()
    project = get_project(gflow, args)
    lo, _, hi = args.wait.partition("-")
    wait_lo, wait_hi = float(lo), float(hi or lo)

    ok = failed = streak = 0
    relogin_done = False  # only try the automatic re-login once per run
    relogin_ok = False
    for k, item in enumerate(todo):
        node, folder, prompt = item["node"], item["folder"], item["prompt"]
        if args.flat:
            original_dir = cutout_dir = out_root / folder
        else:
            original_dir = out_root / "original" / folder
            cutout_dir = out_root / "cutout" / folder
        tmp_dir = out_root / ".tmp" / folder
        shutil.rmtree(tmp_dir, ignore_errors=True)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        short = prompt if len(prompt) <= 90 else prompt[:87] + "..."
        print(f"\n[{k + 1}/{len(todo)}] {node}: {short}")

        sent_prompt = f"{prompt}, {args.sticker_hint}" if args.sticker else prompt
        cmd = [gflow, "image", "t2i", sent_prompt,
               "--model", args.model, "--aspect", item["aspect"] or args.aspect,
               "-n", str(args.count), "--out", str(tmp_dir), "--profile", args.profile]
        if project:
            cmd += ["--project", project]
        if args.headed:
            cmd += ["--browser-visibility", "headed"]

        result = subprocess.run(cmd)

        if result.returncode == EXIT_FLOW_LANDING and not relogin_done:
            relogin_done = True
            print("\n  Flow sent us to its landing page - Google probably wants you to")
            print("  'Confirm it's you'. Opening the sign-in window now:")
            print("  click the main button on the Flow page, finish Google's check,")
            print("  and wait until the Flow app itself loads.\n")
            login = subprocess.run([gflow, "auth", "login", "--profile", args.profile,
                                    "--browser", args.login_browser])
            if login.returncode == 0:
                relogin_ok = True
                print("\n  Signed in again - retrying this node.")
                result = subprocess.run(cmd)
            else:
                print(f"  Sign-in did not finish (exit {login.returncode}).")
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        images = collect_new_images(tmp_dir, original_dir, folder) if result.returncode == 0 else []
        if result.returncode == 0 and images:
            ok += 1
            streak = 0
            mark_done(done_file, node, prompt)
            status = f"OK ({len(images)})"
            print(f"  -> saved: {', '.join(i.name for i in images)}  in "
                  f"{original_dir.relative_to(out_root.parent)}/")
            if not args.no_cutout:
                finish_images(images, cutout_dir, args)
        else:
            failed += 1
            streak += 1
            status = (f"FAIL (exit {result.returncode})" if result.returncode
                      else "FAIL (no image files returned)")
            print(f"  -> failed: {status}")
            shutil.rmtree(tmp_dir, ignore_errors=True)

        with log_file.open("a", encoding="utf-8") as f:
            f.write(f"{stamp}\t{status}\t{node}\t{prompt}\n")

        if result.returncode == EXIT_FLOW_LANDING and not relogin_ok:
            print("\nCould not sign in again, so stopping. Fix the sign-in and run again")
            print("(see the error above, and 'Confirm it's you' in README.md).")
            break
        if result.returncode == EXIT_FLOW_LANDING:
            print("\nStill redirected to flow.google.com/about after signing in again.")
            print("Open https://flow.google.com in a normal browser with the same account:")
            print("if it also shows the landing page, this account has no Flow access.")
            print("If it works there, see 'Confirm it's you' in README.md.")
            break

        if result.returncode == EXIT_WAF:
            print("\nGoogle flagged 'unusual activity' (too many requests too fast).")
            print("Nothing was charged. Stopping now - more attempts make it worse.")
            print("Wait 30-60 minutes (use Flow normally in a browser meanwhile if you like),")
            print("then run the same command again: finished nodes are skipped.")
            break
        if result.returncode == EXIT_RATE_LIMIT:
            print("\nQuota reached for this model. Run again after it resets, or try")
            print("--model nano2-lite. Finished nodes are skipped.")
            break

        if streak >= args.max_fails:
            print(f"\n{streak} failures in a row - probably the daily quota is used up "
                  "or you need to log in again. Stopping; run again later to continue.")
            break

        if k < len(todo) - 1:
            time.sleep(random.uniform(wait_lo, wait_hi))

    shutil.rmtree(out_root / ".tmp", ignore_errors=True)
    print(f"\nDone: {ok} ok, {failed} failed. Images are in {out_root}")
    return ok


def main(defaults: dict | None = None, description: str | None = None) -> int:
    """Run everything for one input; returns how many nodes were generated."""
    ap = argparse.ArgumentParser(description=description or
                                 "Batch Nano Banana images via Google Flow")
    ap.add_argument("--input", default=str(HERE / "inputs" / "character_prompts.json"),
                    help='JSON list of {"node": ..., "prompt": ...}')
    ap.add_argument("--only", nargs="+", metavar="NODE", help="run only these node names")
    ap.add_argument("--out", default=str(HERE / "output" / "character"), help="output root folder")
    ap.add_argument("--model", default="nano2", choices=MODELS)
    ap.add_argument("--aspect", default="1:1", choices=ASPECTS)
    ap.add_argument("-n", "--count", type=int, default=1, choices=[1, 2, 3, 4],
                    help="images per node (1-4)")
    ap.add_argument("--wait", default="45-120",
                    help="random pause between nodes in seconds (default 45-120). Shorter "
                         "pauses trigger Google's 'unusual activity' block")
    ap.add_argument("--project", help="Flow project id to generate in (default: reuse the "
                                       "one saved in flow_project.txt)")
    ap.add_argument("--new-project", action="store_true",
                    help="create a new Flow project instead of reusing flow_project.txt")
    ap.add_argument("--max-fails", type=int, default=3,
                    help="stop after this many failures in a row (usually = quota used up)")
    ap.add_argument("--headed", action="store_true", help="show the browser window")
    ap.add_argument("--redo", action="store_true", help="ignore the .done.json file (generate everything again)")
    ap.add_argument("--profile", default="default", help="gflow profile name")
    ap.add_argument("--no-cutout", action="store_true",
                    help="don't make transparent _cutout.png copies after generating")
    ap.add_argument("--sticker", action="store_true",
                    help="add a sticker / plain-white-background hint to every prompt")
    ap.add_argument("--sticker-hint", default=STICKER_HINT,
                    help="text appended to each prompt when --sticker is on")
    cutout.add_args(ap, prefix="cutout-")
    ap.add_argument("--login-browser", default="auto", choices=["chrome", "internal", "auto"],
                    help="browser for re-login: auto = Chrome if installed, else built-in Chromium")
    ap.add_argument("--no-noborder", action="store_true",
                    help="don't make output/character/noborder (outline-removed) versions")
    ap.add_argument("--gentle", action="store_true",
                    help="noborder: keep flat-white patches at the edge (very white creatures)")
    ap.add_argument("--no-export", action="store_true",
                    help="don't refresh catalog/<name>.json at the end")
    ap.add_argument("--done-file", help="where finished nodes are remembered "
                                        "(default: state/<input name>.done.json, e.g. "
                                        "state/character_prompts.done.json)")
    ap.add_argument("--flat", action="store_true",
                    help="save images straight into <out>/<node>/ (no original/ and cutout/ split)")
    if defaults:
        ap.set_defaults(**defaults)
    args = ap.parse_args()

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    input_path = Path(args.input)
    if args.done_file:
        done_file = Path(args.done_file)
    else:
        done_file = HERE / "state" / f"{input_path.stem}.done.json"
        done_file.parent.mkdir(parents=True, exist_ok=True)
    log_file = out_root / "log.txt"

    nodes = read_nodes(input_path)
    if args.only:
        wanted = set(args.only)
        missing = wanted - {n["node"] for n in nodes}
        if missing:
            sys.exit(f"Not found in {Path(args.input).name}: {', '.join(sorted(missing))}")
        nodes = [n for n in nodes if n["node"] in wanted]

    done = set() if args.redo else read_done(done_file)
    todo = [n for n in nodes if (n["node"], n["prompt"]) not in done]

    print(f"{len(nodes)} nodes, {len(nodes) - len(todo)} already done, {len(todo)} to go.")
    if not todo:
        print(f"No new images to generate: every node is in {done_file.name}.")
        print("(--redo generates again, --only NODE for one node.) Checking cutouts and export...")

    generated = generate_nodes(todo, args, out_root, done_file, log_file) if todo else 0

    if not args.flat and not args.no_cutout:
        catch_up(nodes, out_root, args)
    if not args.no_export:
        run_export(input_path, out_root, args)
    return generated


if __name__ == "__main__":
    main()
