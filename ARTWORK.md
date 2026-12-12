# Iskra artwork — license and attribution

The original Iskra artwork in this repository is by **Quant**
(copyright holder), and is licensed under the
**Creative Commons Attribution 4.0 International license (CC BY 4.0)**
— to the extent the owner holds the applicable rights. The full,
unmodified license text is in [`LICENSE-ARTWORK`](LICENSE-ARTWORK).

This grant covers the artwork only. Code, scripts, plugin Luau sources
and developer documentation are under the MIT license — see
[`LICENSE`](LICENSE). Third-party marks are excluded entirely — see
[`TRADEMARKS.md`](TRADEMARKS.md).

## Covered assets

The CC BY 4.0 grant applies to the original Iskra artwork, including:

- `assets/wardrobe/` — the original full-figure Workshop, Classic and
  Studio drawings, including animated adaptations generated with
  OpenAI Images from Quant's character references, registered on a common
  320 px canvas. The same runtime drawings are used by the companion
  and, for the standing status clips, by the plugin;
- `assets/v6/` — the current V6 artwork set (38 animations × 8 frames,
  256×256 source PNGs), and the packaged copies of the same frames under
  `plugin/iskra/assets/v6/` produced by `scripts/build-plugin.py`;
- `assets/branding/raspberry-flame.png` and `.svg` — the original,
  owner-approved laptop badge (see `docs/BRANDING.md`);
- `plugin/iskra/icon.svg` — the plugin icon;
- `docs/media/iskra.gif` — the README hero animation, built from the real
  V6 frames by `scripts/build-readme-gif.py`.

Older artwork, rejected/source sheets, moodboard images and private
working history are not included in this public snapshot.

The movement studies are not a license to redistribute the original
performers' footage. The redrawn outfits use Iskra's own character
references; the videos informed weight shifts, placement of the hands
and feet, timing and reactions. No video frames are shipped. The
[motion reference index](docs/WARDROBE-MOTION.md) separates observation
from authored acting and links the credited sources.

Generated machine-readable listings that accompany the frames (for
example `assets/*/manifest.json` and `plugin/iskra/assets/animations.luau`)
are build data and fall under the MIT license with the rest of the code.

## Attribution

Per CC BY 4.0, reusers must give appropriate credit. Suggested
attribution:

> Iskra artwork by Quant, licensed under CC BY 4.0
> (https://creativecommons.org/licenses/by/4.0/).

## Provenance and rights caveats (unresolved)

This file records an ownership **decision and grant**, not a legal
clearance:

- V6's documented generation inputs include earlier Iskra sheets and
  Pinterest moodboard references; generation-service terms assign output
  rights to the user only to the extent permitted by law and do not
  clear third-party rights. Known provenance limitations and the reviewed publication scope are
  recorded in `docs/LICENSE_AUDIT.md`.
- The private working repository retains earlier artwork; it is excluded
  from this public snapshot and its fresh publication history.
  The grant applies to artwork as distributed here to the extent the
  owner holds applicable rights; it does not certify clearance of every
  historical asset.
- Moodboard reference images are third-party material and are not part
  of this grant.
- Current V6 laptop badges and the README hero use the original Raspberry
  Flame after the targeted replacement documented in `docs/ART_REBRAND.md`.
  The excluded private archive can still depict Arch.
- The Arch Linux mark in excluded older material is **not** licensed here —
  no rights in third-party marks are granted or implied. See
  [`TRADEMARKS.md`](TRADEMARKS.md); excluded historical uses require separate review before redistribution
  as described in `docs/LICENSE_AUDIT.md`.

## README media and the ember

`docs/media/wardrobe-idle.gif` and `docs/media/limits-ember.gif` are
deterministic renders by `scripts/build-wardrobe-previews.py` from the
canonical wardrobe manifests and the four ember poses — derivatives of
the same CC BY 4.0 artwork, no new characters or third-party material.
`plugin/iskra/hud/ember-0..3.png` are original Iskra project assets (the
decorative raspberry ember) under the same artwork license, shared by the
Linux HUD, the plugin and those media. `limits-ember.gif` is a schematic
fixture: its gauge values are invented placeholders, not real usage.
