#!/usr/bin/env python3
"""Import the three native Iskra review packs. Requires Python 3 and Pillow."""

import argparse
import hashlib
import json
import re
import statistics
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

REFERENCE = Path(__file__).resolve().parents[1] / "assets" / "wardrobe"
SOURCES = {
    "Classic": "Iskra-Classic-V6/Final",
    "Workshop": "Iskra-Workshop-12C/Final",
    "Studio": "Iskra-Studio-19C/pack/Studio-19C-r2",
}
ROUTES = {
    "standing_to_floor": ("standing_idle", "floor_idle"),
    "floor_to_standing": ("floor_idle", "standing_idle"),
}
LOOPS = {
    f"{pose}_{activity}"
    for pose in ("standing", "floor", "wall_left", "wall_right")
    for activity in (
        "idle",
        "focus_laptop",
        "focus_solder",
        "question",
        "anger",
        "sadness",
        "blush",
        "joy",
        "dance_back",
    )
} | {
    "floor_recline",
    "top_edge_idle",
    "dragged",
    "corner_bottom_left_idle",
    "corner_bottom_right_idle",
    "corner_top_left_idle",
    "corner_top_right_idle",
}
SIZE = 320
MATTE = (37, 38, 51)
RESAMPLE = Image.Resampling.LANCZOS
RUN = re.compile(b"\xff+")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path, obj):
    path.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def regions(mask):
    """8-connected scanline components. Runs also let us fill a mask in bulk."""
    width, height = mask.size
    data = mask.tobytes()
    parents = []
    spans = []

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    previous = []
    for y in range(height):
        row = data[y * width : (y + 1) * width]
        current = []
        j = 0
        for match in RUN.finditer(row):
            a, b = match.span()
            while j < len(previous) and previous[j][1] < a:
                j += 1
            index = len(parents)
            parents.append(index)
            k = j
            while k < len(previous) and previous[k][0] <= b:
                left = root(previous[k][2])
                parents[left] = index
                k += 1
            current.append((a, b, index))
            spans.append((a, b, y))
        previous = current
    groups = {}
    for i, span in enumerate(spans):
        groups.setdefault(root(i), []).append(span)
    return groups.values()


def matte_score(r, g, b, bg):
    # The slate has a blue cast even in shadow. Warm black linework and
    # low-luminance fabric remain distinguishable at the same brightness.
    br, bg_green, bb = bg
    chroma = max(abs(r - g * br / bg_green), abs(b - g * bb / bg_green))
    level = max(0, abs(g - bg_green) - 13)
    return max(chroma, level * 1.4)


def remove_matte(source, classic_key=None):
    rgba = source.convert("RGBA")
    rgb = rgba.convert("RGB")
    p = rgb.quantize(colors=256, dither=Image.Dither.NONE)
    palette = p.getpalette()
    colors = list(zip(palette[::3], palette[1::3], palette[2::3]))
    dominant = colors[max(p.getcolors())[1]]
    bg = dominant if max(abs(x - y) for x, y in zip(dominant, MATTE)) <= 10 else MATTE
    scores = [matte_score(*c, bg) for c in colors]

    def channel(values):
        return p.point(values + [0] * (256 - len(values)), "L")

    candidate = channel([255 if v < 5.5 else 0 for v in scores])
    exact = channel(
        [255 if max(abs(x - y) for x, y in zip(c, bg)) <= 3 else 0 for c in colors]
    )
    width, height = rgb.size
    seeds = exact.tobytes()
    background = Image.new("L", rgb.size)
    draw = ImageDraw.Draw(background)
    for group in regions(candidate):
        if any(a == 0 or b == width or y in (0, height - 1) for a, b, y in group):
            clear = True
        else:
            area = sum(b - a for a, b, y in group)
            seed_area = sum(
                seeds.count(255, y * width + a, y * width + b) for a, b, y in group
            )
            clear = seed_area >= max(6, area * 0.1)
        if clear:
            for a, b, y in group:
                draw.line((a, y, b - 1, y), fill=255)

    solid = ImageChops.invert(background)
    # Discard detached flecks but retain independent furniture and accessories.
    groups = list(regions(solid))
    sizes = [sum(b - a for a, b, y in group) for group in groups]
    principal = max(sizes, default=0)
    distinct = channel([255 if v > 18 else 0 for v in scores]).tobytes()
    for group, area in zip(groups, sizes):
        # A long, almost-slate column on the Workshop joy take is a GIF border.
        has_detail = area == principal or any(
            distinct.count(255, y * width + a, y * width + b) for a, b, y in group
        )
        if area < 70 or not has_detail:
            for a, b, y in group:
                draw.line((a, y, b - 1, y), fill=255)

    solid = ImageChops.invert(background)
    edge = solid.filter(ImageFilter.MaxFilter(5))
    core = solid.filter(ImageFilter.MinFilter(5))
    coverage = [min(255, max(0, round((v - 3) * 255 / 18))) for v in scores]
    alpha = ImageChops.lighter(core, ImageChops.darker(edge, channel(coverage)))
    # Straight-alpha decontamination before Pillow's premultiplied resizing.
    corrected = []
    for index in range(3):
        lookup = []
        for c, a in zip(colors, coverage):
            value = bg[index] + (c[index] - bg[index]) * 255 / max(1, a)
            lookup.append(max(0, min(255, round(value))))
        corrected.append(Image.composite(rgb.getchannel(index), channel(lookup), core))
    if classic_key in {
        "corner_bottom_left_idle",
        "corner_top_left_idle",
        "floor_joy",
        "floor_focus_solder",
        "wall_right_sadness",
        "standing_anger",
        "floor_anger",
    }:
        # Some Classic takes have a brown extension above the hair and slate-
        # tinted ground shadows. Their palette differs from the base matte.
        # Each local mask has independent seeds for hair, stocking and shoe.
        left, top, right, bottom = solid.getbbox()
        span = bottom - top

        def envelope(flags, radius):
            seed = channel([255 if flag else 0 for flag in flags])
            mask = seed.filter(ImageFilter.BoxBlur(radius)).point(
                lambda a: 255 if a > 9 else 0
            )
            draw = ImageDraw.Draw(mask)
            for group in regions(ImageChops.invert(mask)):
                if all(a and b < width and 0 < y < height - 1 for a, b, y in group):
                    for a, b, y in group:
                        draw.line((a, y, b - 1, y), fill=255)
            return mask.filter(ImageFilter.GaussianBlur(0.75))

        def trim(mask, region):
            alpha.paste(
                ImageChops.darker(alpha.crop(region), mask.crop(region)), region
            )

        hair = envelope((r >= 90 and r - b > 18 for r, g, b in colors), 5)
        trim(hair, (0, 0, width, round(top + span * 0.32)))
        if classic_key in {"corner_bottom_left_idle", "floor_joy", "floor_anger"}:
            shoes = envelope(
                (
                    r >= 85 or (r - g >= 8 and g - b >= 2 and r - b >= 12)
                    for r, g, b in colors
                ),
                2,
            )
            start = {
                "corner_bottom_left_idle": 0.65,
                "floor_joy": 0.94,
                "floor_anger": 0.86,
            }[classic_key]
            trim(shoes, (0, round(top + span * start), width, height))
        if classic_key == "corner_top_left_idle":
            grip = envelope(
                (r >= 100 and r - g >= 20 and r - b >= 26 for r, g, b in colors), 1
            )
            trim(
                grip,
                (0, 0, round(left + (right - left) * 0.27), round(top + span * 0.08)),
            )
    alpha = ImageChops.darker(alpha, rgba.getchannel("A"))
    return Image.merge("RGBA", (*corrected, alpha))



# Classic corner cleanup reuses the left-corner masks: the bottom-right take
# shares the same brown fringe; the upper-right take needs no side-keyed trim.
CLASSIC_CLEANUP = {
    "corner_bottom_left_idle": "corner_bottom_left_idle",
    "corner_top_left_idle": "corner_top_left_idle",
    "corner_bottom_right_idle": "corner_bottom_left_idle",
    "floor_joy": "floor_joy",
    "floor_focus_solder": "floor_focus_solder",
    "wall_right_sadness": "wall_right_sadness",
    "standing_anger": "standing_anger",
    "floor_anger": "floor_anger",
}

# Donor frame and starting offsets for the clipped upper-right toes, in
# source coordinates. Verified against the decoded take: donors are the
# exposures with complete toe caps.
TOE_DONORS = {5: (4, -14, 20), 6: (1, 27, 34), 7: (0, 18, 10), 8: (0, -15, 6)}


def _shifted(image, dx, dy):
    canvas = Image.new("RGBA", image.size)
    canvas.paste(image, (round(dx), round(dy)))
    return canvas


def _foot_window(frame, rows):
    alpha = frame.getchannel("A")
    low = alpha.crop((0, rows[0], frame.width, rows[1]))
    box = low.getbbox()
    if not box:
        return None
    return (box[0], box[2])


def _alignment_cost(donor, target, dx, dy, rows, window):
    """Color and coverage mismatch over the overlap rows where both the
    donor shoe and the clipped pair are present."""
    x0, x1 = window
    strip = (x0, rows[0], x1, rows[1])
    d = _shifted(donor, dx, dy).crop(strip)
    t = target.crop(strip)
    da = d.getchannel("A").tobytes()
    ta = t.getchannel("A").tobytes()
    dr, dg, db, _ = d.split()
    tr, tg, tb, _ = t.split()
    dr, dg, db = dr.tobytes(), dg.tobytes(), db.tobytes()
    tr, tg, tb = tr.tobytes(), tg.tobytes(), tb.tobytes()
    cost = 0.0
    overlap = 0
    for i in range(len(da)):
        a, b = da[i], ta[i]
        if a >= 128 and b >= 128:
            overlap += 1
            cost += abs(dr[i] - tr[i]) + abs(dg[i] - tg[i]) + abs(db[i] - tb[i])
        elif (a >= 128) != (b >= 128):
            cost += 40
    if overlap < 40:
        return float("inf")
    return cost / overlap


def repair_corner_top_right(frames):
    """The upper-right Classic take clips the toe caps on zero-based
    exposures 5-8 and hangs the figure below the source canvas. Extend the
    canvas downward, then register a same-take intact toe donor onto each
    clipped pair by searching a small neighborhood around the measured
    offsets and feather the join over the laces."""
    grown = []
    for f in frames:
        canvas = Image.new("RGBA", (f.width, 552))
        canvas.paste(f, (0, 0))
        grown.append(canvas)
    for index, (donor_index, dx0, dy0) in TOE_DONORS.items():
        target = grown[index]
        donor = grown[donor_index]
        rows = (455, 503)
        windows = [
            w for w in (_foot_window(target, rows), _foot_window(donor, rows)) if w
        ]
        x0 = min(w[0] for w in windows) - 12
        x1 = max(w[1] for w in windows) + 12
        best, cost = None, float("inf")
        for dy in range(dy0 - 5, dy0 + 6):
            for dx in range(dx0 - 5, dx0 + 6):
                c = _alignment_cost(donor, target, dx, dy, (477, 503), (x0, x1))
                if c < cost:
                    best, cost = (dx, dy), c
        if best is None:
            raise ValueError(f"corner_top_right_idle: no toe overlap on frame {index}")
        donor = _shifted(donor, *best)
        mask = Image.new("L", donor.size, 0)
        ramp = Image.new("L", (1, 552))
        for y in range(552):
            # Transparent above the laces, fully donor below the join.
            ramp.putpixel((0, y), max(0, min(255, round((y - 489) * 255 / 7))))
        x0, x1 = max(0, x0), min(donor.width, x1)
        mask.paste(255, (x0, 0, x1, 552))
        ramped = ramp.resize(donor.size)
        mask = ImageChops.darker(mask, ramped)
        mask = ImageChops.darker(mask, donor.getchannel("A"))
        grown[index] = Image.composite(donor, target, mask)
    return grown


# Feathered clear of the floor-resting arm in the lower-right take. The
# breast and waist stay outside the polygon in every exposure.
FLOOR_ARM_POLYGON = [
    (387, 267),
    (395, 290),
    (385, 305),
    (367, 316),
    (349, 350),
    (349, 368),
    (379, 431),
    (382, 452),
    (500, 460),
    (500, 210),
    (395, 214),
]

# Bent wall-bracing arm isolated inside the donor take: upper arm root at
# the shoulder down to the armpit, elbow, forearm and flat palm, with no
# hair or chest remnants.
DONOR_ARM_POLYGON = [
    (404, 126),
    (421, 113),
    (439, 139),
    (454, 137),
    (458, 88),
    (501, 88),
    (501, 192),
    (430, 193),
    (412, 169),
]
DONOR_ARM_SCALE = 1.6
# Anchor the donor shoulder root onto the seated figure's bare shoulder;
# the join hides behind the chest. Donor point (408, 147) maps to (366, 242).
DONOR_ARM_ROOT_SRC = (408, 147)
DONOR_ARM_ROOT_DST = (366, 242)

# Matte residue beneath the seated figure (the footstool shadow) and along
# the exposed shoulder above the donor arm join.
FOOTSTOOL_TRIM_POLYGON = [
    (192, 466),
    (225, 471),
    (255, 477),
    (275, 479),
    (300, 479),
    (320, 477),
    (340, 475),
    (355, 471),
    (380, 454),
    (390, 490),
    (190, 490),
]
SHOULDER_TRIM_POLYGON = [
    (373, 197),
    (362, 217),
    (376, 219),
    (384, 225),
    (390, 238),
    (405, 238),
    (409, 197),
]


def donor_wall_arm(frames):
    """The upraised, wall-braced right arm from the same Classic look's
    right-wall idle, first exposure, matte removed and isolated with a
    polygon so no hair or chest remnants survive."""
    donor = remove_matte(frames[0], "wall_right_idle")
    mask = Image.new("L", donor.size, 0)
    ImageDraw.Draw(mask).polygon(DONOR_ARM_POLYGON, fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(1.2))
    alpha = ImageChops.darker(donor.getchannel("A"), mask)
    donor.putalpha(alpha)
    x0 = min(x for x, _ in DONOR_ARM_POLYGON)
    y0 = min(y for _, y in DONOR_ARM_POLYGON)
    x1 = max(x for x, _ in DONOR_ARM_POLYGON)
    y1 = max(y for _, y in DONOR_ARM_POLYGON)
    arm = donor.crop((x0, y0, x1, y1))
    size = (round(arm.width * DONOR_ARM_SCALE), round(arm.height * DONOR_ARM_SCALE))
    arm = arm.resize(size, RESAMPLE)
    root = (
        round((DONOR_ARM_ROOT_SRC[0] - x0) * DONOR_ARM_SCALE),
        round((DONOR_ARM_ROOT_SRC[1] - y0) * DONOR_ARM_SCALE),
    )
    return arm, root


def _despill_boundary(frame):
    """The lower-right generation leaves a translucent brown fringe around
    hair, shoulders, skirt and feet. Brownish semi-transparent boundary
    pixels are fringe, not line art: decay their alpha. Opaque interior
    hair is untouched."""
    frame = frame.copy()
    pixels = frame.load()
    # Hair-only scope: the fringe mass sits behind the hair; arm and
    # skirt anti-aliasing must keep its soft alpha.
    for y in range(min(195, frame.height)):
        for x in range(frame.width):
            r, g, b, a = pixels[x, y]
            if 60 <= r < 170 and r - g >= 12 and r - b >= 22 and 10 < a < 245:
                pixels[x, y] = (r, g, b, round(a * 0.3))
    return frame


def repair_corner_bottom_right(frames, arm_root):
    """Replace the floor-resting right arm with the braced wall arm. The
    donor texture is identical across exposures, so the palm cannot jitter;
    the figure is composited over the donor shoulder so the joint reads as
    attached, and the original arm is cleared with a feathered polygon."""
    arm, root = arm_root
    xy = (DONOR_ARM_ROOT_DST[0] - root[0], DONOR_ARM_ROOT_DST[1] - root[1])
    out = []
    for i, f in enumerate(frames):
        canvas = Image.new("RGBA", (580, 512))
        canvas.paste(f, (0, 0))
        erase = Image.new("L", canvas.size, 0)
        ImageDraw.Draw(erase).polygon(FLOOR_ARM_POLYGON, fill=255)
        erase = erase.filter(ImageFilter.GaussianBlur(1.2))
        alpha = ImageChops.subtract(canvas.getchannel("A"), erase)
        trim = Image.new('L', canvas.size)
        cut = ImageDraw.Draw(trim)
        # Detached fleck under the shoe on later frames breaks the sole baseline.
        cut.rectangle((0, 481, 191, 511), fill=255)
        cut.polygon(FOOTSTOOL_TRIM_POLYGON, fill=255)
        # Follow the exposed shoulder above the arm, per-frame. Keep the
        # pink hair tips intact.
        shoulder = 6 if 4 <= i <= 6 else (4 if i == 7 else 2 if i == 8 else 0)
        cut.polygon(
            [(x + shoulder, y) if x < 405 else (x, y)
             for x, y in SHOULDER_TRIM_POLYGON],
            fill=255,
        )
        alpha = ImageChops.subtract(alpha, trim.filter(ImageFilter.GaussianBlur(0.85)))
        canvas.putalpha(alpha)
        base = Image.new("RGBA", canvas.size)
        base.paste(arm, xy)
        base.alpha_composite(canvas)
        out.append(_despill_boundary(base))
    return out


def smoothstep_route(key, boxes, targets):
    """Per-frame scale and horizontal offset for a floor route, calibrated
    from the silhouette height at both idle junctions with a smoothstep
    interpolation, so each endpoint meets its independently drawn idle."""
    start, end = ROUTES[key]
    a, b = targets[start][7], targets[end][0]
    result = []
    for i in range(len(boxes)):
        p = i / (len(boxes) - 1)
        w = p * p * (3 - 2 * p)
        f0 = height(a) / height(boxes[0])
        f1 = height(b) / height(boxes[-1])
        factor = (1 - w) * f0 + w * f1
        dx0 = center(a) - center(boxes[0]) * f0
        dx1 = center(b) - center(boxes[-1]) * f1
        result.append((factor, (1 - w) * dx0 + w * dx1))
    return result


def decode(path, entry):
    if path.is_symlink() or entry["file"] != path.name:
        raise ValueError(f"Unexpected source file {path}")
    if (
        "sha256" in entry
        and hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]
    ):
        raise ValueError(f"Source digest mismatch: {path}")
    with Image.open(path) as gif:
        if gif.n_frames != 9 or list(gif.size) != entry["size"]:
            raise ValueError(f"Source geometry or exposure count: {path}")
        expected_loop = 0 if entry["playback"] == "loop" else None
        if gif.info.get("loop") != expected_loop:
            raise ValueError(f"GIF playback mismatch: {path}")
        frames, timing = [], []
        for i in range(9):
            gif.seek(i)
            timing.append(gif.info["duration"])
            frames.append(gif.convert("RGBA"))
    if timing != entry["timing_ms"] or any(
        type(t) is not int or t <= 0 for t in timing
    ):
        raise ValueError(f"Source timing mismatch: {path}")
    if len({hashlib.sha256(f.convert("RGBa").tobytes()).digest() for f in frames}) != 9:
        raise ValueError(f"Duplicate GIF exposure: {path}")
    return frames, timing


def bounds(image, threshold=128):
    return image.getchannel("A").point(lambda x: 255 if x >= threshold else 0).getbbox()


def height(box):
    return box[3] - box[1]


def center(box):
    return (box[0] + box[2]) / 2


def geometry(frames, key, targets, name):
    boxes = [bounds(f) for f in frames]
    heights = [height(b) for b in boxes]
    top = key.startswith(("corner_top", "top_edge"))
    seated = key.startswith(("floor_", "corner_bottom"))
    route = key in ROUTES
    if route:
        # A single least-squares scale matches both independently drawn endpoints.
        start, end = ROUTES[key]
        start_height = height(targets[start][7])
        end_height = height(targets[end][0])
        scale = (start_height * heights[0] + end_height * heights[-1]) / (
            heights[0] ** 2 + heights[-1] ** 2
        )
    else:
        target = 288
        if key == "floor_recline":
            target = 184 if name == "Workshop" else 164
        elif seated:
            target = {"Classic": 212, "Workshop": 184, "Studio": 204}[name]
        scale = target / statistics.median(heights)

    scale = min(scale, 298 / max(heights), 294 / max(b[2] - b[0] for b in boxes))
    median_x = statistics.median(center(b) for b in boxes)
    offsets = []
    for index, box in enumerate(boxes):
        xmin, t, r, b = box
        x = 160 - median_x * scale
        y = 308 - b * scale
        if top:
            y = 13 - t * scale
        if "_left_" in key:
            x = 13 - xmin * scale
        elif "_right_" in key:
            x = 308 - r * scale
        elif key == "top_edge_idle":
            # Use the grip instead of the center of the hanging figure.
            mask = frames[index].getchannel("A").point(lambda a: 255 if a >= 128 else 0)
            grip = mask.crop(
                (0, t, mask.width, t + max(2, round(height(box) * 0.025)))
            ).getbbox()
            x = 160 - center(grip) * scale
        elif route:
            start, end = ROUTES[key]
            dx0 = center(targets[start][7]) - center(boxes[0]) * scale
            dx1 = center(targets[end][0]) - center(boxes[-1]) * scale
            x = dx0 + (dx1 - dx0) * index / (len(boxes) - 1)
        elif key == "dragged":
            y = 160 - statistics.median((b[1] + b[3]) / 2 for b in boxes) * scale
        offsets.append((x, y))
    return scale, offsets


def render(frame, scale, offset):
    # Resize the complete GIF canvas so the sampling grid stays identical
    # across exposures even when flyaway hair changes a frame's tight bounds.
    size = (round(frame.width * scale), round(frame.height * scale))
    scaled = frame.resize(size, RESAMPLE)
    x, y = map(round, offset)
    xmin, ymin, xmax, ymax = scaled.getchannel("A").getbbox()
    placed = (xmin + x, ymin + y, xmax + x, ymax + y)
    if min(placed[:2]) < 0 or max(placed[2:]) > SIZE:
        raise ValueError(f"Canvas overflow: {placed}")
    canvas = Image.new("RGBA", (SIZE, SIZE))
    canvas.paste(scaled, (x, y))
    return canvas


def register_contact(canvas, key):
    """Snap the rendered sole or grip, including rounding from resampling."""
    if key == "dragged":
        return canvas
    mask = canvas.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
    xmin, t, r, b = mask.getbbox()
    left = "_left_" in key
    right = "_right_" in key
    top = key.startswith(("corner_top", "top_edge"))
    foot = b
    if ("focus_" in key or "question" in key) and not key.startswith("floor_"):
        head = mask.crop((0, t, SIZE, t + max(2, round((b - t) * 0.13)))).getbbox()
        radius = (b - t) * 0.26
        foot_zone = mask.crop(
            (
                max(0, round(center(head) - radius)),
                t,
                min(SIZE, round(center(head) + radius)),
                b,
            )
        ).getbbox()
        if foot_zone and b - (foot_zone[3] + t) <= 8:
            foot = foot_zone[3] + t
    dy = 13 - t if top else 308 - foot
    dx = 13 - xmin if left else 308 - r if right else 0
    if top or left or right:
        # A nearby palm takes precedence over flyaway hair or a protruding
        # sleeve. Table-only and tucked-arm poses use the silhouette boundary.
        red, green, blue, _ = canvas.split()
        warm = ImageChops.subtract(red, green).point(lambda v: 255 if v > 15 else 0)
        bright = red.point(lambda v: 255 if v >= 104 else 0)
        skin = ImageChops.darker(mask, ImageChops.darker(warm, bright))
        band = 0.075 if top else 1.0 if key.startswith("corner_bottom") else 0.68
        palm = skin.crop((0, t, SIZE, t + max(2, round((b - t) * band)))).getbbox()
        if palm:
            if left and palm[0] - xmin <= 8:
                dx = 13 - palm[0]
            if right and r - palm[2] <= 8:
                dx = 308 - palm[2]
            if top and palm[1] <= 6:
                dy = 13 - (palm[1] + t)
            if key == "top_edge_idle":
                grip = skin.crop(
                    (0, t, SIZE, t + max(2, round((b - t) * 0.025)))
                ).getbbox()
                if grip:
                    dx = round(160 - center(grip))
    if dx or dy:
        xmin, t, r, b = canvas.getchannel("A").getbbox()
        dx = max(1 - xmin, min(SIZE - 1 - r, dx))
        dy = max(1 - t, min(SIZE - 1 - b, dy))
        placed = Image.new("RGBA", canvas.size)
        placed.paste(canvas, (dx, dy))
        return placed
    return canvas


def backgrounds():
    checker = Image.new("RGB", (SIZE, SIZE), "#b9bdc4")
    draw = ImageDraw.Draw(checker)
    for y in range(0, SIZE, 16):
        for x in range(0, SIZE, 16):
            if (x + y) % 32:
                draw.rectangle((x, y, x + 15, y + 15), fill="#e1e3e7")
    return {
        "light": Image.new("RGB", (SIZE, SIZE), "#f6f1e8"),
        "dark": Image.new("RGB", (SIZE, SIZE), "#172029"),
        "checker": checker,
    }


def sheet(pack, clips, qa, theme, bg):
    w, h = 138, 156
    out = Image.new("RGB", (w * 9, h * len(clips)), "#ececec")
    draw = ImageDraw.Draw(out)
    for row, (key, paths) in enumerate(clips):
        for i, path in enumerate(paths):
            with Image.open(pack / path) as img:
                tile = bg.copy()
                tile.paste(img, mask=img.getchannel("A"))
            x, y = w * i, h * row
            out.paste(tile.resize((w, w), RESAMPLE), (x, y))
        draw.text((3, h * row + w + 1), key, fill="black")
    out.save(qa / f"{pack.name}-{theme}.jpg", quality=94, subsampling=0)


def build_pack(name, source, out):
    ref = REFERENCE / name
    manifest = load(ref / "manifest.json")
    dimensions = ("frame_width", "frame_height", "logical_width", "logical_height")
    if (
        manifest["version"] != 3
        or manifest["profile"] != "iskra-wardrobe-320"
        or any(manifest[k] != SIZE for k in dimensions)
    ):
        raise ValueError(f"Unexpected reference profile: {name}")
    entries = load(source / "manifest.json")
    keys = LOOPS | ROUTES.keys()
    if set(manifest["animations"]) != LOOPS or set(entries) != keys:
        raise ValueError(f"Expected 43 canonical loops and both routes in {source}")
    pack = out / "wardrobe" / name
    manifest["transitions"] = {}
    qa = out / "qa"
    qa.mkdir(exist_ok=True)
    donor_arm = None
    if name == "Classic":
        donor_frames, _ = decode(
            source / "wall_right_idle.gif", entries["wall_right_idle"]
        )
        donor_arm = donor_wall_arm(donor_frames)
    stats, targets, clips = {}, {}, []
    for key in [
        "standing_idle",
        "floor_idle",
        *sorted(keys - ROUTES.keys() - {"standing_idle", "floor_idle"}),
        *ROUTES,
    ]:
        frames, timing = decode(source / f"{key}.gif", entries[key])
        route = key in ROUTES
        if entries[key]["playback"] != ("once" if route else "loop"):
            raise ValueError(f"Playback mismatch: {key}")
        frames = [
            remove_matte(f, CLASSIC_CLEANUP.get(key) if name == "Classic" else None)
            for f in frames
        ]
        if name == "Classic" and key == "corner_top_right_idle":
            frames = repair_corner_top_right(frames)
        if name == "Classic" and key == "corner_bottom_right_idle":
            frames = repair_corner_bottom_right(frames, donor_arm)
        dirname = (
            "transitions/" + "-to-".join(ROUTES[key]) if route else "frames/" + key
        )
        paths = [f"{dirname}/{i:02}.png" for i in range(9)]
        (pack / dirname).mkdir(parents=True)
        boxes = [bounds(f) for f in frames]
        if route and name == "Studio":
            scales = smoothstep_route(key, boxes, targets)
            scale = [round(f, 4) for f, _ in scales]
            placements = [
                (factor, (dx, 308 - boxes[i][3] * factor))
                for i, (factor, dx) in enumerate(scales)
            ]
        else:
            scale, offsets = geometry(frames, key, targets, name)
            placements = [(scale, offset) for offset in offsets]
        for path, frame, (fscale, offset) in zip(paths, frames, placements):
            try:
                register_contact(render(frame, fscale, offset), key).save(
                    pack / path
                )
            except ValueError as exc:
                raise ValueError(f"{name}/{path}: {exc}") from exc
        if route:
            manifest["transitions"]["-to-".join(ROUTES[key])] = {
                "frames": paths,
                "durations_ms": timing,
                "exit_frame": 7,
            }
        else:
            manifest["animations"][key].update(
                frames=paths,
                playback="loop",
                durations_ms=timing,
                frame_ms=round(statistics.mean(timing)),
            )
        boxes, hashes = [], set()
        margins, occupied = [], []
        for path in paths:
            with Image.open(pack / path) as img:
                if img.mode != "RGBA" or img.size != (SIZE, SIZE):
                    raise ValueError(f"Invalid frame format: {path}")
                alpha = img.getchannel("A")
                xmin, t, r, b = alpha.getbbox()
                if (
                    alpha.getextrema() != (0, 255)
                    or min(xmin, t, SIZE - r, SIZE - b) < 1
                ):
                    raise ValueError(f"Invalid transparent margin: {name}/{path}")
                histogram = alpha.histogram()
                if not sum(histogram[1:255]):
                    raise ValueError(f"Missing antialiased edge: {name}/{path}")
                occupied.append(sum(histogram[128:]))
                margins.append(min(xmin, t, SIZE - r, SIZE - b))
                boxes.append(bounds(img))
                hashes.add(hashlib.sha256(img.convert("RGBa").tobytes()).digest())
        if len(hashes) != 9:
            raise ValueError(f"Duplicate exposure: {name}/{key}")
        if key in ("standing_idle", "floor_idle"):
            targets[key] = boxes
        stats[key] = {
            "source": entries[key]["file"],
            "take": entries[key]["take"],
            "source_sha256": hashlib.sha256(
                (source / f"{key}.gif").read_bytes()
            ).hexdigest(),
            "source_delays_ms": timing,
            "scale": scale,
            "opaque_bounds": boxes,
            "distinct_frames": len(hashes),
            "minimum_clear_margin_px": min(margins),
            "occupied_pixel_range": [min(occupied), max(occupied)],
        }
        clips.append((key, paths))
    dump(pack / "manifest.json", manifest)
    for theme, bg in backgrounds().items():
        sheet(pack, clips, qa, theme, bg)
    dump(qa / f"{name}-geometry.json", stats)


def review_tile(path, background, side, guides=()):
    with Image.open(path) as frame:
        tile = background.copy()
        draw = ImageDraw.Draw(tile)
        for axis, value in guides:
            for start in range(0, SIZE, 12):
                end = min(start + 5, SIZE - 1)
                coords = (
                    (value, start, value, end)
                    if axis == "x"
                    else (start, value, end, value)
                )
                draw.line(coords, fill="#7a8793")
        tile.paste(frame, mask=frame.getchannel("A"))
        return tile.resize((side, side), RESAMPLE)


def write_review(out):
    qa = out / "qa"
    backgrounds_by_theme = backgrounds()
    poses = (
        "standing_idle",
        "floor_idle",
        "wall_left_idle",
        "wall_right_idle",
        "corner_top_left_idle",
        "corner_top_right_idle",
        "corner_bottom_left_idle",
        "corner_bottom_right_idle",
        "top_edge_idle",
    )
    labels = (
        "Standing",
        "Seated",
        "Left wall",
        "Right wall",
        "Upper left",
        "Upper right",
        "Lower left",
        "Lower right",
        "Top edge",
    )
    cell = 144
    overview = Image.new("RGB", (len(poses) * cell, 3 * (cell + 25) + 22), "#eeece7")
    draw = ImageDraw.Draw(overview)
    for i, label in enumerate(labels):
        draw.text((i * cell + 5, 4), label, fill="#25272c")

    side = 132
    junctions = Image.new("RGB", (side * 11, (side + 23) * 6 + 24), "#eeece7")
    jdraw = ImageDraw.Draw(junctions)
    for i, label in enumerate(
        ["Source idle 07", *[f"Route {i:02}" for i in range(9)], "Target idle 00"]
    ):
        jdraw.text((i * side + 5, 5), label, fill="#25272c")

    coverage = [
        "\n## Alpha checks\n",
        "The occupied area counts pixels with alpha ≥128. The clear margin includes antialiased edges.\n",
        "| Pack | Occupied area, min–max | Smallest transparent outer margin |",
        "| --- | ---: | ---: |",
    ]
    metrics = [
        "\n## Floor route endpoints\n",
        "Absolute differences in silhouette height and center are measured against the source idle at frame 7 and destination idle at frame 0. All six routes use the same floor baseline at both junctions.\n",
        "| Pack | Route | Height difference, entry / exit (px) | Center difference, entry / exit (px) |",
        "| --- | --- | ---: | ---: |",
    ]
    for row, name in enumerate(SOURCES):
        pack = out / "wardrobe" / name
        manifest = load(pack / "manifest.json")
        stats = load(qa / f"{name}-geometry.json")
        small = min(c["occupied_pixel_range"][0] for c in stats.values()) / SIZE**2
        large = max(c["occupied_pixel_range"][1] for c in stats.values()) / SIZE**2
        margin = min(c["minimum_clear_margin_px"] for c in stats.values())
        coverage.append(f"| {name} | {small:.1%}–{large:.1%} | {margin} px |")
        y = 22 + row * (cell + 25)
        draw.text((5, y + 5), name, fill="#25272c")
        for i, key in enumerate(poses):
            meta = manifest["animations"][key]
            cx, cy = meta["contact"]
            guides = [("y", cy + 1 if cy > 160 else cy - 1)]
            if cx != 160:
                guides.append(("x", cx - 1 if cx < 160 else cx + 1))
            theme = ("light", "dark", "checker")[(row + i) % 3]
            frame = pack / meta["frames"][0]
            overview.paste(
                review_tile(frame, backgrounds_by_theme[theme], cell, guides),
                (i * cell, y + 23),
            )

        for j, (key, (start, end)) in enumerate(ROUTES.items()):
            desc = f"{start}-to-{end}"
            route = manifest["transitions"][desc]
            paths = [
                manifest["animations"][start]["frames"][route["exit_frame"]],
                *route["frames"],
                manifest["animations"][end]["frames"][0],
            ]
            y = 24 + (row * 2 + j) * (side + 23)
            jdraw.text((5, y + 3), f"{name}   {desc}", fill="#25272c")
            for i, path in enumerate(paths):
                junctions.paste(
                    review_tile(
                        pack / path, backgrounds_by_theme["light"], side, [("y", 308)]
                    ),
                    (i * side, y + 22),
                )
            a, b = stats[start]["opaque_bounds"][7], stats[end]["opaque_bounds"][0]
            first, last = (
                stats[key]["opaque_bounds"][0],
                stats[key]["opaque_bounds"][-1],
            )
            metrics.append(
                f"| {name} | {desc} | {abs(height(first) - height(a))} / "
                f"{abs(height(last) - height(b))} | {abs(center(first) - center(a)):g} / "
                f"{abs(center(last) - center(b)):g} |"
            )
    overview.save(qa / "contact-overview.jpg", quality=95, subsampling=0)
    junctions.save(qa / "floor-junctions.jpg", quality=95, subsampling=0)
    (out / "QA.md").write_text(
        REPORT + "\n".join(coverage + metrics) + "\n", encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pictures", type=Path, required=True)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New or empty destination for wardrobe, QA sheets and report",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error("output must be a new or empty directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".motion-", dir=output.parent) as temp:
        stage = Path(temp) / "motion"
        stage.mkdir()
        for name, subdir in SOURCES.items():
            build_pack(name, args.pictures / subdir, stage)
            print(f"Verified {name}", flush=True)
        write_review(stage)
        stage.replace(output)


REPORT = """# Iskra native motion

Original Iskra artwork by Quant, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Animated adaptations created using Sunburst. Local integration staging.

| Pack | Native nine-frame loops | Original eight-frame loops | Nine-frame floor routes | RGBA PNGs |
| --- | ---: | ---: | ---: | ---: |
| Classic V6 | 43 | 0 | 2 | 405 |
| Workshop 12C | 43 | 0 | 2 | 405 |
| Studio 19C R2 | 43 | 0 | 2 | 405 |

From the repository root, use a fresh output directory for each build.

```sh
python tools/import_motion.py --pictures "$PICTURES" --output artifacts/motion
python -m unittest tools.test_import_motion
```

PICTURES is the directory containing Iskra-Classic-V6, Iskra-Workshop-12C and
Iskra-Studio-19C. The importer reads the tracked wardrobe for contacts only.
It publishes only after all three outfits pass their checks.

## Artwork and timing

Every native clip retains the exposure order and integer delays decoded from the GIF.
The loop frame_ms field holds the rounded arithmetic mean. Both floor routes exit the
source idle at zero-based frame 7. The 320 × 320 frames use straight RGBA and the
same logical canvas. Every exposure is resized on a fixed sampling grid for its clip,
except the Studio floor routes whose per-frame scales interpolate between junctions.
Standing and seated cycles use different reference heights. Standing clips keep a
single horizontal offset. Contact poses register the visible extremity or nearby palm.
The floating dragged pose keeps a fixed offset on both axes.

Classic's upper-right take clips the toe caps below the source canvas on the
last four exposures. The importer extends the canvas downward and registers an
intact same-take toe donor onto each clipped pair, feathered over the laces; no
mirroring and no figure shrink. The lower-right take originally rested one hand
on the floor. That arm is replaced by the upraised, wall-braced arm from the
same look's right-wall idle, isolated with a polygon, anchored at the bare
shoulder behind the chest and held identical across exposures so the palm
cannot jitter. Several native Classic takes have brown
matte extensions around hair, grip or shoes. Shot-specific cleanup uses local masks
to preserve dark stockings and the laptop lid. The source GIFs have limited palettes,
so fine hair and dark outline details still vary between exposures.

Some source wall performances rest on a workstation or use a bent arm. Workshop's
left-wall laptop and soldering poses and Studio's left-wall question and right-wall
laptop are examples. They align their support-side silhouette. Studio's bottom corners
show floor-supported hands. Moving the origin cannot change the illustrated anatomy.

Both old Workshop laptop routes were omitted after comparison with the new idle and
laptop drawings. Their lower-leg and sole masks change visibly at the junctions.
The four old-to-new junctions compared against dev d0a2e9e had shoe-region mask IoU
of 0.65–0.81 versus 0.94–0.99 for adjacent native idle exposures (alpha ≥128,
rows 276–309). Common floor levels alone do not compensate for that change in stance.

## Verification and sheets

Every source GIF is checked against its canonical key, count, geometry, playback and
delay list. Source hashes are checked against the manifest where available and recorded
in the geometry reports for every take. Every output PNG is decoded and checked for
RGBA mode, 320 × 320 dimensions and a fully transparent outer margin. All native takes
have nine distinct source and output exposures.

The qa directory contains a nine-column sheet of every exposure on each of light, dark
and checkerboard backgrounds for each pack. contact-overview.jpg shows first-exposure
registration. Dashed guides sit one pixel outside the contact coordinates.
floor-junctions.jpg places both idles beside each performance.
Geometry JSON records half-open bounds at alpha ≥128. The independently drawn route
endpoints differ slightly in pose. Classic and Workshop routes keep a shared scale
for the entire take. Studio routes calibrate the scale at both idle junctions and
interpolate per frame with a smoothstep, recentered around the feet; the per-frame
scale list is recorded in the route statistics.

"""


if __name__ == "__main__":
    main()
