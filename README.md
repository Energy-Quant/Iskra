# Iskra ✦

The tiny raspberry flame that lives inside [Zeron](https://zeron.sh).

She shows agent status, keeps your usage cache warm, and — if you let her —
sets up camp on your Linux desktop. She watches the build so you don't have
to. Glaring at red CI is a personality trait, not a repair strategy — but it
does pair nicely with the `wall_right_sadness` animation set.

![Workshop, Classic and Studio standing idle, side by side at their authored tempo](docs/media/wardrobe-idle.gif)

*The three looks at their authored idle timings, without desktop pauses. The widget switches
immediately; with desktop controls enabled, a running wardrobe companion
switches without restarting. A stopped pet stays stopped.*

![Schematic fixture of the usage gauges with the decorative ember](docs/media/limits-ember.gif)

*Schematic fixture, not a screenshot: sample numbers, and only the flame
moves.*

## What she does

- Reports what your agent is up to, without asking it awkward questions.
- Shows cached usage numbers — read-only, no telemetry, no drama.
- Stays on your desktop as an optional illustrated companion. In 1.0,
  choose Workshop, Classic or Studio. The widget changes outfits from
  Settings; with desktop controls enabled, a running companion follows
  without restarting.

She doesn't fix your CI. She *comments* on it. Emotionally.

## Install

**Zeron → Settings → Plugins → Install** →
[latest stable release](https://github.com/Energy-Quant/Iskra/releases/latest),
or select its signed `.zeron-plugin` file. Review the author and permissions —
Iskra reads status, she doesn't sign anything herself.

The 1.0.1 candidate keeps the Linux/Wayland tarball and adds Linux and
Windows x86_64 companion ZIPs. Windows desktop testing is pending a
contributor. Managed updates are off by default; after a one-time manager
install the signed plugin pins the exact ZIP. A running pet is never
restarted. Older stable releases may not carry this feature.
[Full installation guide](docs/INSTALLATION.md) ·
[Desktop & ashell](docs/ASHELL.md) · [Make your avatar](docs/AVATARS.md)

Building with us? [Contributing](CONTRIBUTING.md) · [Development & delivery](docs/DEVELOPMENT.md) ·
[Maintainer rollout](docs/DEVELOPMENT.md#maintainer-access-rollout) — planned access,
not active Write until that rollout is complete. Nightlies are unsigned developer
previews — fun, but not signed. Stable keys stay home, like a responsible flame.

## Thanks to

[Zeron](https://github.com/zeronsh/zeron), [Rust](https://www.rust-lang.org/),
[GTK](https://www.gtk.org/) and the open-source people keeping this little
raspberry campfire alive. You know who you are.

## Licenses

Code/docs: [MIT](LICENSE). Original artwork: [CC BY 4.0](LICENSE-ARTWORK),
with [attribution and provenance notes](ARTWORK.md). Third-party notices stay
with their owners; your avatar needs its own rights and credits — Iskra
shares, but she does check.

## Star history

[![Star History](https://api.star-history.com/svg?repos=Energy-Quant/Iskra&type=Date)](https://star-history.com/#Energy-Quant/Iskra&Date)
