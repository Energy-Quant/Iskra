#!/usr/bin/env python3
"""Strict validation and staging of the 1.0.0 wardrobe packs (V3).

One pack is assets/wardrobe/<Look>/manifest.json plus exactly 43 scenes
at the native 320px camera. A scene is either a legacy 8-frame loop
timed by frame_ms alone, or a native 9-frame loop carrying a mandatory
durations_ms beat per frame. Validation is
all-or-nothing and defense-in-depth: exact profile, exact key set,
exact ordered canonical relative paths, integer frame times, bounded
contacts, real RGBA 320x320 PNGs, no symlinks in any path component —
including the wardrobe root chain itself — and nothing outside the pack.

CLI:
    python3 scripts/lib_wardrobe.py check --root PATH [--look LOOK]
    python3 scripts/lib_wardrobe.py stage --root PATH --dest PATH

Importable: load(), stage(), WardrobeError (alias of lib_assets.AssetError).
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_assets
from lib_assets import AssetError as WardrobeError, _fail

PROFILE = "iskra-wardrobe-320"
VERSION = 3
FRAME = 320
LOGICAL = 320
FRAMES_PER_ANIM = 8

LOOKS = ("Workshop", "Classic", "Studio")
EXTRA = (
    "top_edge_idle",
    "corner_top_left_idle",
    "corner_top_right_idle",
    "corner_bottom_left_idle",
    "corner_bottom_right_idle",
)
SCENES = tuple(sorted(lib_assets.REQUIRED_ANIMATIONS)) + EXTRA
# Sorted order is only a stable iteration order; membership is what matters.
SCENE_SET = frozenset(SCENES)

# The only authored one-shot bridge routes of the 1.0.0 wardrobe.
ROUTES = (
    "standing_idle-to-floor_idle",
    "floor_idle-to-standing_idle",
    "standing_idle-to-standing_focus_laptop",
    "standing_focus_laptop-to-standing_idle",
)
ROUTE_SET = frozenset(ROUTES)
MAX_BRIDGE_FRAMES = 16


def canonical_transition_frames(route, count):
    return [f"transitions/{route}/{i:02}.png" for i in range(count)]


def validate_transitions(m, manifest_path):
    """Strictly validate the optional `transitions` object. Anything
    malformed in a declared route fails the whole manifest; an absent
    object is valid and means zero routes."""
    if "transitions" not in m:
        return
    t = m["transitions"]
    if not isinstance(t, dict):
        _fail(f"{manifest_path}: transitions is not an object")
    for route in sorted(t):
        if route not in ROUTE_SET:
            _fail(f"{manifest_path}: unknown transition route '{route}'")
        spec = t[route]
        if not isinstance(spec, dict):
            _fail(f"{manifest_path}: transition '{route}' is not an object")
        frames = spec.get("frames")
        if not isinstance(frames, list) or any(not isinstance(f, str) for f in frames):
            _fail(f"{manifest_path}: transition '{route}' frames is not a string list")
        if not 1 <= len(frames) <= MAX_BRIDGE_FRAMES:
            _fail(f"{manifest_path}: transition '{route}' needs 1..{MAX_BRIDGE_FRAMES} frames, got {len(frames)}")
        if frames != canonical_transition_frames(route, len(frames)):
            _fail(f"{manifest_path}: transition '{route}' frames are not the exact ordered canonical transitions/{route}/NN.png sequence")
        durations = spec.get("durations_ms")
        if (
            not isinstance(durations, list)
            or any(not isinstance(d, int) or isinstance(d, bool) for d in durations)
            or any(d < lib_assets.FRAME_MS_MIN or d > lib_assets.FRAME_MS_MAX for d in durations)
        ):
            _fail(f"{manifest_path}: transition '{route}' durations_ms must be integers in [{lib_assets.FRAME_MS_MIN}, {lib_assets.FRAME_MS_MAX}]")
        if len(durations) != len(frames):
            _fail(f"{manifest_path}: transition '{route}' durations count != frames count")
        exit_frame = spec.get("exit_frame")
        # The exit frame lands on the route's source loop, so it must fit
        # that scene's real frame count — 8 legacy or 9 native.
        count = len(m["animations"][route.split("-to-")[0]]["frames"])
        if not isinstance(exit_frame, int) or isinstance(exit_frame, bool) or not 0 <= exit_frame < count:
            _fail(f"{manifest_path}: transition '{route}' exit_frame must be an integer in 0..{count - 1}")
        if count == 9 and route in ('standing_idle-to-floor_idle', 'floor_idle-to-standing_idle'):
            if len(frames) != 9 or exit_frame != 7:
                _fail(f"{manifest_path}: native transition '{route}' requires nine frames and exit_frame 7")


def canonical_frames(key, count=FRAMES_PER_ANIM):
    return [f"frames/{key}/{i:02}.png" for i in range(count)]


def _reject_symlink_components(root):
    """Every path component at or below the assets/wardrobe directory must
    be a real directory — a symlink inside the wardrobe tree can smuggle
    pack contents outside the reviewed tree. Components above the
    wardrobe directory (the owner's own checkout location) are not the
    pack's business."""
    root = Path(root)
    parts = root.parts
    try:
        idx = parts.index("wardrobe")
    except ValueError:
        idx = max(0, len(parts) - 1)
    for k in range(1, len(parts) + 1):
        comp = Path(*parts[:k])
        if k - 1 >= idx and comp.is_symlink():
            _fail(f"{root}: path component is a symlink: {comp}")


def load(root, look):
    """Parse and fully validate one look's V3 manifest. Returns the dict."""
    root = Path(root)
    if look not in LOOKS:
        _fail(f"{root}: unknown look {look!r} (one of {', '.join(LOOKS)})")
    _reject_symlink_components(root)
    if not root.is_dir():
        _fail(f"{root}: not a directory")
    manifest_path = root / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        _fail(f"{manifest_path}: missing or not a regular file")
    try:
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        _fail(f"{manifest_path}: {e}")
    if not isinstance(m, dict):
        _fail(f"{manifest_path}: manifest is not an object")
    if m.get("version") != VERSION:
        _fail(f"{manifest_path}: version != {VERSION}")
    if m.get("profile") != PROFILE:
        _fail(f"{manifest_path}: profile != {PROFILE}")
    if m.get("frame_width") != FRAME or m.get("frame_height") != FRAME:
        _fail(f"{manifest_path}: frame size != {FRAME}x{FRAME}")
    if m.get("logical_width") != LOGICAL or m.get("logical_height") != LOGICAL:
        _fail(f"{manifest_path}: logical size != {LOGICAL}x{LOGICAL}")
    anims = m.get("animations")
    if not isinstance(anims, dict):
        _fail(f"{manifest_path}: manifest has no animations object")
    names = set(anims)
    missing = sorted(SCENE_SET - names)
    if missing:
        _fail(f"{manifest_path}: missing scenes: {', '.join(missing)}")
    extra = sorted(names - SCENE_SET)
    if extra:
        _fail(
            f"{manifest_path}: unexpected scenes (exactly the "
            f"{len(SCENE_SET)} keys allowed): {', '.join(extra)}"
        )
    for name in sorted(anims):
        entry = anims[name]
        if not isinstance(entry, dict):
            _fail(f"{manifest_path}: scene '{name}' is not an object")
        frames = entry.get("frames")
        if not isinstance(frames, list):
            _fail(f"{manifest_path}: scene '{name}' frames is not a list")
        if len(frames) not in (FRAMES_PER_ANIM, 9) or frames != canonical_frames(name, len(frames)):
            _fail(
                f"{manifest_path}: scene '{name}' frames are not the exact "
                f"ordered canonical frames/{name}/NN.png sequence"
            )
        if len(frames) == 9:
            durations = entry.get('durations_ms')
            if (not isinstance(durations, list) or len(durations) != len(frames) or
                    any(type(d) is not int or not lib_assets.FRAME_MS_MIN <= d <= lib_assets.FRAME_MS_MAX for d in durations)):
                _fail(f"{manifest_path}: scene '{name}' needs nine valid durations_ms")
        elif 'durations_ms' in entry:
            _fail(f"{manifest_path}: legacy loop '{name}' must use frame_ms only")
        fms = entry.get("frame_ms")
        if not isinstance(fms, int) or isinstance(fms, bool) or not (
            lib_assets.FRAME_MS_MIN <= fms <= lib_assets.FRAME_MS_MAX
        ):
            _fail(
                f"{manifest_path}: scene '{name}' frame_ms must be an "
                f"integer in [{lib_assets.FRAME_MS_MIN}, {lib_assets.FRAME_MS_MAX}]"
            )
        if len(frames) == 9 and fms != (sum(entry['durations_ms']) + 4) // 9:
            _fail(f"{manifest_path}: scene '{name}' frame_ms must be the rounded mean")
        if entry.get("playback") != "loop":
            _fail(f"{manifest_path}: scene '{name}' playback != loop")
        contact = entry.get("contact")
        if (
            not isinstance(contact, list)
            or len(contact) != 2
            or any(not isinstance(c, int) or isinstance(c, bool) for c in contact)
            or any(c < 0 or c >= FRAME for c in contact)
        ):
            _fail(f"{manifest_path}: scene '{name}' contact must be two integers within 0..{FRAME - 1}")
    validate_transitions(m, manifest_path)
    frames_dir = root / "frames"
    if frames_dir.is_symlink() or not frames_dir.is_dir():
        _fail(f"{frames_dir}: missing or not a real directory")
    for name in sorted(anims):
        scene_dir = frames_dir / name
        if scene_dir.is_symlink() or not scene_dir.is_dir():
            _fail(f"{scene_dir}: missing or not a real directory")
        for rel in anims[name]['frames']:
            fp = root / rel
            if fp.is_symlink():
                _fail(f"{fp}: frame is a symlink")
    trans = m.get("transitions") or {}
    if trans:
        tdir = root / "transitions"
        if tdir.is_symlink() or not tdir.is_dir():
            _fail(f"{tdir}: missing or not a real directory")
        for route in sorted(trans):
            rdir = tdir / route
            if rdir.is_symlink() or not rdir.is_dir():
                _fail(f"{rdir}: missing or not a real directory")
            for rel in trans[route]["frames"]:
                fp = root / rel
                if fp.is_symlink():
                    _fail(f"{fp}: transition frame is a symlink")
    return m


def validate_frames(manifest, root):
    """Resolve + PNG-check every canonical frame at 320px. Returns the
    sorted relative path list. Reuses lib_assets' escape defense and the
    generalized PNG checker."""
    root = Path(root)
    rels = set()
    for name, entry in manifest["animations"].items():
        for rel in entry["frames"]:
            real = lib_assets.resolve_frame(root, rel)
            lib_assets.check_png(real, expected_size=FRAME)
            rels.add(rel)
    for spec in (manifest.get("transitions") or {}).values():
        for rel in spec["frames"]:
            real = lib_assets.resolve_frame(root, rel)
            lib_assets.check_png(real, expected_size=FRAME)
            rels.add(rel)
    return sorted(rels)


def stage(root, dest):
    """Validate the pack at root, then copy manifest.json + the canonical
    frames into dest with the same layout. Nothing else is copied — no
    scripts, no extras, nothing the manifest does not reference."""
    root = Path(root)
    dest = Path(dest)
    look = root.name
    m = load(root, look)
    rels = validate_frames(m, root)
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(root / "manifest.json", dest / "manifest.json")
    for rel in rels:
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(lib_assets.resolve_frame(root, rel), out)
    return m, rels


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "stage"):
        p = sub.add_parser(name)
        p.add_argument("--root", required=True, help="pack directory (…/wardrobe/<Look>)")
        if name == "stage":
            p.add_argument("--dest", required=True)
        else:
            p.add_argument("--look", default=None)
    args = ap.parse_args(argv)
    root = Path(args.root)
    look = getattr(args, "look", None) or root.name
    try:
        if args.cmd == "check":
            m = load(root, look)
            rels = validate_frames(m, root)
            print(f"ok: {look}: {len(m['animations'])} scenes, {len(rels)} frames under {root}")
        else:
            m, rels = stage(root, args.dest)
            print(f"staged {look}: manifest + {len(rels)} frames -> {args.dest}")
    except WardrobeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
