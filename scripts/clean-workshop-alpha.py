#!/usr/bin/env python3
"""One-time alpha fringe cleanup for Workshop wardrobe PNGs.

For every manifest-declared PNG (loop frames and transition cels) under
the SOURCE pack, apply the exact channel recipe and write to DEST with
the same relative layout. RGB is never touched; alpha >=144 cores and
all positions/timing are preserved by construction. Existing correct
output is skipped, so re-runs are cheap but never cumulative — the
recipe always reads the original SOURCE.
"""
import sys
from pathlib import Path
from PIL import Image, ImageChops, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_wardrobe


def clean(im):
    a = im.getchannel('A')
    mask = a.point(lambda n: 255 if n >= 144 else 0)
    cap = mask.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(.7))
    result = ImageChops.darker(a, cap)
    result = ImageChops.lighter(result, ImageChops.multiply(mask, a))
    out = im.copy()
    out.putalpha(result)
    return out


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    src, dst = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if src == dst:
        print('error: SOURCE and DEST must be distinct roots', file=sys.stderr)
        return 2
    m = lib_wardrobe.load(src, 'Workshop')
    rels = lib_wardrobe.validate_frames(m, src)
    written = skipped = 0
    for rel in rels:
        out_path = dst / rel
        with Image.open(src / rel) as im:
            im = im.convert('RGBA')
            rgb_before = im.convert('RGB').tobytes()
            out = clean(im)
            assert out.convert('RGB').tobytes() == rgb_before, f'{rel}: RGB changed'
            if out_path.exists():
                with Image.open(out_path) as have:
                    same = (have.mode == 'RGBA' and have.size == out.size
                            and have.tobytes() == out.tobytes())
                if same:
                    skipped += 1
                    continue
                raise SystemExit(f'error: stale existing output, refusing to overwrite: {out_path}')
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out.save(out_path)
        written += 1
    print(f'written={written} skipped={skipped} total={len(rels)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
