#!/usr/bin/env python3
"""Deterministic README media: docs/media/wardrobe-idle.gif and
docs/media/limits-ember.gif from the canonical wardrobe manifests and
the four checked-in ember poses. No cropping, no repositioning, no
motion interpolation; playback honors each look's real frame_ms on a
synchronized timeline. limits-ember.gif is a schematic fixture — never
a GTK screenshot or live numbers."""
import json
import sys
from math import gcd, lcm
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / 'docs' / 'media'
LOOKS = ('Workshop', 'Classic', 'Studio')
INK = (22, 17, 32, 255)
RASPBERRY = (255, 42, 109, 255)


def load_idle(look):
    m = json.loads((ROOT / 'assets' / 'wardrobe' / look / 'manifest.json').read_text())
    anim = m['animations']['standing_idle']
    frames = [Image.open(ROOT / 'assets' / 'wardrobe' / look / rel).convert('RGBA')
              for rel in anim['frames']]
    return frames, anim.get('durations_ms', [int(anim['frame_ms'])] * len(frames))


def wardrobe_idle():
    packs = {look: load_idle(look) for look in LOOKS}
    scale_num, scale_den = 3, 4  # uniform 3:4 to keep the file size down
    cell = 320 * scale_num // scale_den
    pad, label_h = 12, 22
    width = cell * 3 + pad * 4
    height = cell + label_h + pad * 2
    ticks = [d for _, beats in packs.values() for d in beats]
    tick = ticks[0]
    for ms in ticks[1:]:
        tick = gcd(tick, ms)
    cycles = [sum(beats) for _, beats in packs.values()]
    total = lcm(*cycles)
    if total // tick > 240:
        raise ValueError(f'incompatible frame timings: {total // tick} frames — never coarsen authored timing')
    # Union of the real frame-boundary times across all looks: one output
    # frame per distinct visual change, exact authored durations — no
    # duplicate canvases, no rounding by the GIF export.
    boundaries = {0, total}
    for _, beats in packs.values():
        t = 0
        while t < total:
            for beat in beats:
                t += beat
                boundaries.add(t)
    times = sorted(boundaries)
    font = ImageFont.load_default()
    frames_out = []
    durations = []
    canvases = {}
    for look in LOOKS:
        fr, beats = packs[look]
        canvases[look] = ([f.resize((cell, cell), Image.NEAREST) for f in fr], beats)
    # One fixed palette for every frame: quantize a contact sheet of all
    # poses of all looks plus a caption/baseline probe, so labels and the
    # baseline never shimmer between frames.
    sheet_width = cell * max(len(fr) for fr, _ in packs.values())
    sheet = Image.new('RGB', (sheet_width, cell * 3 + label_h), INK[:3])
    probe = ImageDraw.Draw(sheet)
    for i, look in enumerate(LOOKS):
        for j, f in enumerate(canvases[look][0]):
            sheet.paste(f.convert('RGB'), (j * cell, i * cell))
        probe.text((4, cell * 3 + i * 6), look, fill=RASPBERRY[:3], font=font)
    probe.rectangle([0, cell * 3 + label_h - 2, sheet_width, cell * 3 + label_h], fill=RASPBERRY[:3])
    palette = sheet.quantize(colors=256, method=Image.MEDIANCUT, dither=Image.Dither.NONE)
    for t, end in zip(times, times[1:]):
        stage = Image.new('RGBA', (width, height), INK)
        draw = ImageDraw.Draw(stage)
        for i, look in enumerate(LOOKS):
            x = pad + i * (cell + pad)
            fr, beats = canvases[look]
            phase = t % sum(beats)
            for idx, duration in enumerate(beats):
                if phase < duration:
                    break
                phase -= duration
            stage.alpha_composite(fr[idx], (x, pad))
            draw.text((x + 4, pad + cell + 6), look, fill=RASPBERRY, font=font)
        # raspberry baseline
        draw.rectangle([0, height - 2, width, height], fill=RASPBERRY)
        frames_out.append(stage.convert('RGB').quantize(palette=palette, dither=Image.Dither.NONE))
        durations.append(end - t)
    MEDIA.mkdir(parents=True, exist_ok=True)
    frames_out[0].save(MEDIA / 'wardrobe-idle.gif', save_all=True,
                       append_images=frames_out[1:], duration=durations,
                       loop=0, disposal=1, optimize=False)
    return len(frames_out), tick, total


def limits_ember():
    """Schematic fixture: static cached-limit sample gauges; only the
    ember moves, on its 250 ms beat. ASCII-only text — the default Pillow
    bitmap font has no em dash."""
    embers = [Image.open(ROOT / 'plugin' / 'iskra' / 'hud' / f'ember-{i}.png').convert('RGBA')
              for i in range(4)]
    embers = [e.resize((28, 28), Image.NEAREST) for e in embers]
    w, h = 300, 110
    font = ImageFont.load_default()
    base = Image.new('RGBA', (w, h), INK)
    draw = ImageDraw.Draw(base)
    draw.text((44, 12), 'CACHED LIMITS / SAMPLE', fill=(255, 233, 201), font=font)
    rows = [('5h', '42%', 0.42), ('week', '71%', 0.71)]
    y = 44
    for window, pct, frac in rows:
        draw.text((10, y), f'{window:<5} {pct}', fill=(230, 222, 240), font=font)
        draw.rectangle([90, y + 1, 90 + 190, y + 8], outline=(90, 82, 110))
        draw.rectangle([90, y + 1, 90 + int(190 * frac), y + 8], fill=RASPBERRY)
        y += 30
    frames_out = []
    for i in range(4):
        frame = base.copy()
        frame.alpha_composite(embers[i], (8, 4))
        frames_out.append(frame.convert('P', palette=Image.ADAPTIVE, colors=64))
    frames_out[0].save(MEDIA / 'limits-ember.gif', save_all=True,
                       append_images=frames_out[1:], duration=[250] * 4,
                       loop=0, disposal=1, optimize=False)
    return len(frames_out)


def main():
    n, tick, total = wardrobe_idle()
    print(f'wardrobe-idle.gif: {n} frames, tick {tick} ms over {total} ms')
    print(f'limits-ember.gif: {limits_ember()} frames at 250 ms')
    return 0


if __name__ == '__main__':
    sys.exit(main())
