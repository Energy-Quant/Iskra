//! Platform-neutral desktop state: the `Shared` model, animation picking,
//! placement geometry, HUD layout and usage/status text shared by the
//! GTK layer-shell backend (desktop.rs) and the Win32 layered-window
//! backend (desktop_win.rs). No UI toolkit types appear here.

use crate::cli::Cli;
use crate::{assets, behavior, hyprland, model, motion as mot, usage, zeron};
use std::cell::RefCell;
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::sync::mpsc;
use std::time::{Duration, Instant};

pub(crate) struct Shared {
    pub(crate) cli: Cli,
    pub(crate) engine: model::Engine,
    pub(crate) snapshot: Option<model::Snapshot>,
    pub(crate) last_counts: Option<model::Counts>,
    pub(crate) connected: bool,
    pub(crate) selected_chat: Option<String>,

    pub(crate) monitors: Vec<hyprland::MonitorInfo>,
    pub(crate) clients: Vec<hyprland::ClientInfo>,
    pub(crate) hypr_ok: bool,
    pub(crate) monitor_name: Option<String>,
    /// Connector actually pushed to gtk_layer_set_monitor.
    pub(crate) applied_monitor: Option<String>,

    pub(crate) motion: mot::Motion,
    pub(crate) bounds: hyprland::Bounds,
    pub(crate) win_w: i32,
    pub(crate) win_h: i32,

    pub(crate) assets: assets::AssetSet,
    pub(crate) asset_root: PathBuf,

    pub(crate) click_through: bool,
    pub(crate) demo: Option<String>,
    pub(crate) demo_forced_dance: bool,
    pub(crate) cycle_demo: Option<Instant>,

    pub(crate) current_anim: String,
    pub(crate) anim_elapsed: Duration,
    /// Active V3 one-shot bridge: waiting on the source exit frame or
    /// playing the route cels. None for V1/V2 and outside transitions.
    pub(crate) bridge: Option<BridgeState>,
    /// Next same-pose loop and its deadline on the visible playing clock.
    pub(crate) handoff: Option<(String, Duration)>,
    /// Interrupted idle phase, retained across a real drag and its settle.
    pub(crate) drag_idle: Option<(String, Duration)>,
    pub(crate) focus_elapsed: Duration,
    pub(crate) ambient_elapsed: Duration,
    pub(crate) joy_elapsed: Duration,
    pub(crate) last_tick: Instant,
    pub(crate) tick_count: u32,
    pub(crate) last_error: Option<String>,
    pub(crate) last_emotion: model::Emotion,
    pub(crate) last_kind: model::StatusKind,
    pub(crate) behavior: behavior::Behavior,
}

impl Shared {
    /// Switch the running wardrobe look without a restart. Built-in V3
    /// packs only: a custom --assets directory or a non-V3 pack fails
    /// closed with the previous pack fully retained. The target pack is
    /// the sibling of the current root inside its `wardrobe` parent —
    /// never a cwd search — and nothing mutates until the new pack is
    /// decoded whole, error-free and dimensionally identical. Pause,
    /// position and support pose are untouched.
    pub(crate) fn switch_outfit(&mut self, look: &str) -> Result<(), String> {
        if !crate::cli::OUTFITS.contains(&look) {
            return Err(format!(
                "--set-outfit: unknown look '{look}' (one of {})",
                crate::cli::OUTFITS.join("|")
            ));
        }
        if self.cli.assets.is_some() {
            return Err(
                "--set-outfit: custom --assets pack, wardrobe switching unavailable".to_string(),
            );
        }
        if self.assets.version != 3 {
            return Err("--set-outfit: active pack is not a V3 wardrobe".to_string());
        }
        let parent = self
            .asset_root
            .parent()
            .ok_or("--set-outfit: asset root has no parent")?;
        if parent.file_name().and_then(|n| n.to_str()) != Some("wardrobe") {
            return Err("--set-outfit: asset root is not inside a wardrobe directory".to_string());
        }
        let root = parent.join(look);
        if root == self.asset_root {
            return Ok(());
        }
        if crate::assets::manifest_version(&root) != Some(3) {
            return Err(format!("--set-outfit: '{look}' is not a V3 wardrobe pack"));
        }
        let next = crate::assets::load(&root, self.cli.scale);
        if next.version != 3 || next.pending() {
            return Err(format!("--set-outfit: '{look}' decoded no usable wardrobe"));
        }
        if !next.errors.is_empty() {
            return Err(format!(
                "--set-outfit: '{look}': {}",
                next.errors.join("; ")
            ));
        }
        if next.logical_w != self.assets.logical_w || next.logical_h != self.assets.logical_h {
            return Err("--set-outfit: look dimensions differ".to_string());
        }
        let bridge_target = self.bridge.as_ref().map(|b| b.target.clone());
        self.assets = next;
        self.asset_root = root;
        self.cli.outfit = Some(look.to_string());
        self.anim_elapsed = Duration::ZERO;
        self.bridge = None;
        self.handoff = None;
        self.drag_idle = None;
        if let Some(target) = bridge_target {
            self.current_anim = if self.assets.animations.contains_key(&target) {
                target
            } else {
                "standing_idle".to_string()
            };
        } else if !self.assets.animations.contains_key(&self.current_anim) {
            self.current_anim = "standing_idle".to_string();
        }
        Ok(())
    }

    pub(crate) fn visibility(&self) -> hyprland::Visibility {
        if !self.hypr_ok || self.monitors.is_empty() {
            return hyprland::Visibility::HiddenUnknown;
        }
        match &self.monitor_name {
            Some(name) => hyprland::decide_visibility(&self.monitors, &self.clients, name),
            None => hyprland::Visibility::HiddenUnknown,
        }
    }

    /// The single visual-playing predicate for frame, ambient, focus,
    /// joy and reaction clocks: paused or hidden freezes them.
    /// Click-through only disables input — it is intentionally absent.
    pub(crate) fn visual_playing(&self) -> bool {
        self.motion.enabled && self.visibility() == hyprland::Visibility::Visible
    }

    pub(crate) fn status_line(&self, display: &model::DisplayState) -> String {
        let placement = self
            .behavior
            .forced_placement
            .unwrap_or(self.behavior.placement);
        let reaction = self.behavior.reaction.map(|r| r.token()).unwrap_or("none");
        format!(
            "connected={} emotion={:?} chats={} monitor={} pinned={} paused={} click_through={} assets={} last_error={}",
            display.connected,
            display.emotion,
            display.counts.shown,
            self.monitor_name.as_deref().unwrap_or("?"),
            self.motion.pinned,
            !self.motion.enabled,
            self.click_through,
            if self.assets.pending() { "pending" } else { "ok" },
            self.last_error.as_deref().unwrap_or("-"),
        ) + &format!(
            " visibility={} anim={} status={} placement={} reaction={}",
            match self.visibility() {
                hyprland::Visibility::Visible => "visible".to_string(),
                hyprland::Visibility::HiddenFullscreen { client } => {
                    format!("hidden_fullscreen({client})")
                }
                hyprland::Visibility::HiddenUnknown => "hidden_unknown".to_string(),
            },
            self.current_anim,
            display.kind.token(),
            placement.token(),
            reaction,
        )
    }
}

/// HUD content width in monitor-local logical px; height is content-sized.
pub(crate) const HUD_WIDTH: i32 = 216;

/// Clearance between the sprite window rect and the HUD rect.
pub(crate) const HUD_GAP: i32 = 8;

/// Vertical offset of side placements from the sprite's top edge.
pub(crate) const HUD_OFFSET_Y: i32 = 16;

/// Room reserved inside the HUD root so the crisp offset shadow of the
/// badge frame is not clipped by the layer surface.
pub(crate) const HUD_SHADOW_PAD: i32 = 4;

pub(crate) const TICK: Duration = Duration::from_millis(16);

pub(crate) const ASSET_POLL_EVERY: u32 = 125; // ~2s at 16ms

pub(crate) const CYCLE_EVERY: Duration = Duration::from_secs(5);

pub(crate) const DEMO_EMOTIONS: [model::Emotion; 8] = [
    model::Emotion::Idle,
    model::Emotion::Focus,
    model::Emotion::Joy,
    model::Emotion::Anger,
    model::Emotion::Sadness,
    model::Emotion::Question,
    model::Emotion::Subdued,
    model::Emotion::Disconnected,
];

pub(crate) fn parse_demo_emotion(name: &str) -> Option<model::Emotion> {
    Some(match name {
        "idle" => model::Emotion::Idle,
        "dance_back" => model::Emotion::Idle, // handled via forced dance flag
        "focus" => model::Emotion::Focus,
        "joy" => model::Emotion::Joy,
        "anger" => model::Emotion::Anger,
        "sadness" => model::Emotion::Sadness,
        "question" => model::Emotion::Question,
        "subdued" => model::Emotion::Subdued,
        "disconnected" => model::Emotion::Disconnected,
        _ => return None,
    })
}

/// Pure selector: every animation is played in a fixed window position.
/// `dance_back` is only the idle ambient back-dance or the forced demo —
/// never tied to movement (there is none) or live statuses.
// ── V3 one-shot bridges ─────────────────────────────────────────────
// A declared bridge plays once between two exact loop keys. While the
// source loop is still on display the bridge is `waiting`; after the
// source crosses into its exit frame the route key itself becomes the
// current animation and the cels play once at their own beats.

#[derive(Debug, Clone, PartialEq)]
pub(crate) struct BridgeState {
    pub(crate) route: String,
    pub(crate) source: String,
    pub(crate) target: String,
    pub(crate) waiting: bool,
}

/// Frame index of a one-shot bridge at `elapsed_ms`: cumulative beats,
/// clamped to the last cel (never modulo-looped).
pub(crate) fn bridge_frame_index(durations_ms: &[u64], elapsed_ms: u64) -> usize {
    if durations_ms.is_empty() {
        return 0;
    }
    let mut acc = 0u64;
    for (i, d) in durations_ms.iter().enumerate() {
        acc += d;
        if elapsed_ms < acc {
            return i;
        }
    }
    durations_ms.len() - 1
}

/// Total runtime of a one-shot bridge.
pub(crate) fn bridge_total_ms(durations_ms: &[u64]) -> u64 {
    durations_ms.iter().sum()
}

/// Did the source loop cross INTO `exit_frame` within the absolute-time
/// interval (from_ms, to_ms]? Boundary times are exact multiples:
/// exit*frame_ms inside every loop cycle of frames*frame_ms. Interval
/// scanning means a coarse tick skipping over the boundary still
/// detects the crossing.
pub(crate) fn crossed_exit_frame(
    exit_frame: usize,
    frames: usize,
    frame_ms: u64,
    from_ms: u64,
    to_ms: u64,
) -> bool {
    if frames == 0 || frame_ms == 0 || to_ms <= from_ms {
        return false;
    }
    let loop_ms = frames as u64 * frame_ms;
    let offset = exit_frame as u64 * frame_ms;
    // First boundary strictly after from_ms.
    let base = if from_ms < offset {
        0
    } else {
        (from_ms - offset) / loop_ms + 1
    };
    let boundary = offset + base * loop_ms;
    boundary > from_ms && boundary <= to_ms
}

/// Pure initial decision when the wanted loop differs from the current
/// one and no bridge is active yet: take the declared route when the
/// manifest carries it, otherwise cut immediately. The wait itself is
/// interval-based and needs no clock readouts here.
pub(crate) fn next_visual(
    current: &str,
    wanted: &str,
    bridges: &std::collections::HashMap<String, assets::BridgeSpec>,
) -> Option<String> {
    if current == wanted {
        return None;
    }
    let route = format!("{current}-to-{wanted}");
    if bridges.contains_key(&route) {
        Some(route)
    } else {
        None
    }
}

pub(crate) fn pick_animation_kind(
    has_dance: bool,
    forced_dance: bool,
    emotion: model::Emotion,
    ambient_ms: u64,
    focus_ms: u64,
) -> &'static str {
    if forced_dance {
        return if has_dance { "dance_back" } else { "idle" };
    }
    if emotion == model::Emotion::Idle && has_dance {
        return if ambient_ms % 20_000 < 12_000 {
            "idle"
        } else {
            "dance_back"
        };
    }
    let phase = (focus_ms / model::FOCUS_ALTERNATE.as_millis() as u64) % 2 == 1;
    emotion.animation(phase)
}

pub(crate) fn pick_animation(shared: &Shared, display: &model::DisplayState) -> String {
    if shared.assets.version == 2 || shared.assets.version == 3 {
        return pick_animation_v2(shared, display);
    }
    pick_animation_kind(
        shared.assets.animations.contains_key("dance_back"),
        shared.demo_forced_dance,
        display.emotion,
        shared.ambient_elapsed.as_millis() as u64,
        shared.focus_elapsed.as_millis() as u64,
    )
    .to_string()
}

/// V2 transparent-inset extension past usable edges (0 for V1): the 8
/// source px of frame padding become `round(8*logical/frame*scale)-2`
/// displayed px so the visible contact can reach the 2px usable gutter.
pub(crate) fn edge_inset(s: &Shared) -> i32 {
    // Transparent frame padding in source pixels: V2 pads 8 of 256,
    // V3 pads 13 logical px at scale 1 of the native 320px camera.
    let (pad, frame) = match s.assets.version {
        2 => (8.0, assets::V2_FRAME as f64),
        3 => (13.0, assets::V3_FRAME as f64),
        _ => return 0,
    };
    let v = pad * s.assets.logical_w as f64 / frame * s.cli.scale as f64;
    (v.round() as i32 - 2).max(0)
}

/// Window-clamp bounds: usable area extended by the V2 transparent inset
/// on left/right/bottom (top never extends). V1 returns usable bounds.
pub(crate) fn allowed_bounds(s: &Shared) -> hyprland::Bounds {
    let i = edge_inset(s);
    hyprland::Bounds {
        min_x: s.bounds.min_x - i,
        min_y: s.bounds.min_y,
        max_x: s.bounds.max_x + i,
        max_y: s.bounds.max_y + i,
    }
}

/// Per-family canonical contacts from the manifest's `_idle` entries
/// (all family contacts are consistent); placement defaults otherwise.
pub(crate) fn support_contacts(assets: &assets::AssetSet) -> behavior::SupportContacts {
    use behavior::Placement;
    let c = |name: &str, p: Placement| {
        assets
            .animations
            .get(name)
            .and_then(|a| a.contact)
            .unwrap_or_else(|| p.contact_frac())
    };
    behavior::SupportContacts {
        standing: c("standing_idle", Placement::Standing),
        floor: c("floor_idle", Placement::Floor),
        wall_left: c("wall_left_idle", Placement::WallLeft),
        wall_right: c("wall_right_idle", Placement::WallRight),
    }
}

/// Behavior geometry for the current monitor: real usable screen edges,
/// inset-extended window clamp and the *displayed* frame size. Missing
/// monitor data yields a degenerate screen that never snaps (free
/// clamped placement) instead of inventing edges.
pub(crate) fn current_geometry(s: &Shared) -> behavior::PlacementGeometry {
    let contacts = support_contacts(&s.assets);
    let frame = (s.win_w, s.win_h);
    let allowed = allowed_bounds(s);
    match s
        .monitor_name
        .as_ref()
        .and_then(|n| s.monitors.iter().find(|m| &m.name == n))
    {
        Some(mon) => behavior::placement_geometry(mon, frame, edge_inset(s), contacts),
        None => behavior::PlacementGeometry {
            screen: behavior::Bounds {
                x0: 0,
                y0: 0,
                x1: 0,
                y1: 0,
            },
            allowed,
            frame,
            contacts,
        },
    }
}

/// Placement actually shown: --pose override wins over snapped placement.
pub(crate) fn effective_placement(s: &Shared) -> behavior::Placement {
    s.behavior.forced_placement.unwrap_or(s.behavior.placement)
}

/// Resolve a V2 animation name for the effective placement, with safe
/// fallbacks so a missing entry degrades instead of going blank.
pub(crate) fn v2_anim(s: &Shared, suffix: &str) -> String {
    let p = effective_placement(s).prefix();
    let named = format!("{p}_{suffix}");
    if s.assets.animations.contains_key(&named) {
        return named;
    }
    if s.assets.animations.contains_key(suffix) {
        return suffix.to_string();
    }
    if s.assets.animations.contains_key("standing_idle") {
        return "standing_idle".to_string();
    }
    "idle".to_string()
}

/// V2 (iskra-v6) animation selection: pose-prefixed names, behavior
/// reactions first, semantic emotion underneath. Semantic status is never
/// consulted here — it lives in the badge only.
pub(crate) fn pick_animation_v2(s: &Shared, display: &model::DisplayState) -> String {
    if s.demo_forced_dance {
        return v2_anim(s, "dance_back");
    }
    if s.behavior.reaction == Some(behavior::Reaction::Dragged)
        && s.assets.animations.contains_key("dragged")
    {
        return "dragged".to_string();
    }
    if s.behavior.blush_active() {
        let n = v2_anim(s, "blush");
        if s.assets.animations.contains_key(&n) {
            return n;
        }
    }
    match display.emotion {
        model::Emotion::Idle => {
            match s.behavior.ambient_phase(
                s.ambient_elapsed,
                effective_placement(s) == behavior::Placement::Floor,
            ) {
                behavior::AmbientPhase::Dance => v2_anim(s, "dance_back"),
                behavior::AmbientPhase::Recline => {
                    if s.assets.animations.contains_key("floor_recline") {
                        "floor_recline".to_string()
                    } else {
                        v2_anim(s, "idle")
                    }
                }
                behavior::AmbientPhase::Idle => v2_anim(s, "idle"),
            }
        }
        model::Emotion::Focus => {
            let phase = (s.focus_elapsed.as_millis() as u64
                / behavior::FOCUS_ALTERNATE.as_millis() as u64)
                % 2
                == 1;
            // V3 wardrobe: real work is always the laptop. The solder
            // alternate is shown only as an explicit focus demo, never
            // as a random 12s swap under a live status.
            let demo_active = s.demo.is_some() || s.cycle_demo.is_some();
            let alternate = if s.assets.version == 3 {
                demo_active && phase
            } else {
                phase
            };
            v2_anim(
                s,
                if alternate {
                    "focus_solder"
                } else {
                    "focus_laptop"
                },
            )
        }
        model::Emotion::Joy => {
            // Fresh completion celebrates at most 6s, then a calm pose
            // while the semantic label keeps reporting the ready result.
            if s.joy_elapsed < behavior::JOY_MAX {
                v2_anim(s, "joy")
            } else {
                v2_anim(s, "idle")
            }
        }
        model::Emotion::Question => v2_anim(s, "question"),
        model::Emotion::Anger => v2_anim(s, "anger"),
        _ => v2_anim(s, "sadness"),
    }
}

/// HUD placement candidates in monitor-local usable-screen coordinates:
/// RIGHT, LEFT, ABOVE, BELOW — first rect that fits fully inside the
/// usable screen and stays disjoint from the full sprite window rect
/// (with the 8px gap) wins. `sprite` is the actual window rect
/// (x, y, w, h), not artwork alpha bounds. None means "hide the HUD"
/// rather than ever covering Iskra.
pub(crate) fn hud_position(
    sprite: (i32, i32, i32, i32),
    size: (i32, i32),
    screen: behavior::Bounds,
) -> Option<(i32, i32)> {
    let (sx, sy, sw, sh) = sprite;
    let (hw, hh) = size;
    if hw <= 0 || hh <= 0 || sw <= 0 || sh <= 0 {
        return None;
    }
    // A HUD that cannot fit the usable screen at all hides instead of
    // covering artwork (also keeps the clamps below from a min>max panic).
    if hw > screen.x1 - screen.x0 || hh > screen.y1 - screen.y0 {
        return None;
    }
    let inside = |x: i32, y: i32| {
        x >= screen.x0 && y >= screen.y0 && x + hw <= screen.x1 && y + hh <= screen.y1
    };
    let disjoint = |x: i32, y: i32| x + hw <= sx || sx + sw <= x || y + hh <= sy || sy + sh <= y;
    let fits = |x: i32, y: i32| (inside(x, y) && disjoint(x, y)).then_some((x, y));

    // Sides first: x is the sprite edge ± gap; y starts a little below
    // the sprite top and clamps into the usable screen.
    let y_side = (sy + HUD_OFFSET_Y).clamp(screen.y0, screen.y1 - hh);
    fits(sx + sw + HUD_GAP, y_side)
        .or_else(|| fits(sx - HUD_GAP - hw, y_side))
        // Then above/below: y is the sprite edge ± gap; x follows the
        // sprite's left edge clamped into the usable screen.
        .or_else(|| {
            let x_over = sx.clamp(screen.x0, screen.x1 - hw);
            fits(x_over, sy - HUD_GAP - hh).or_else(|| fits(x_over, sy + sh + HUD_GAP))
        })
}

/// Monitor-local artwork envelope used for HUD disjointness: the union
/// opaque bounds of the CURRENT animation across all frames — so
/// animation/pose switches never display new art beside a stale HUD —
/// expanded 2px on every side and clipped to the sprite window. A
/// missing or empty bounds entry falls back to the full window square.
pub(crate) fn art_envelope(s: &Shared) -> (i32, i32, i32, i32) {
    let (mx, my) = (s.motion.x.round() as i32, s.motion.y.round() as i32);
    let full = (mx, my, s.win_w, s.win_h);
    let Some((x0, y0, x1, y1)) = s
        .assets
        .animations
        .get(&s.current_anim)
        .map(|a| a.opaque_bounds)
    else {
        return full;
    };
    // A degenerate stored rect (the loader's (0,0,0,0) "unknown"
    // sentinel included) means no measured envelope — full square.
    if x1 <= x0 || y1 <= y0 {
        return full;
    }
    let x0 = (x0 - 2).clamp(0, s.win_w);
    let y0 = (y0 - 2).clamp(0, s.win_h);
    let x1 = (x1 + 2).clamp(0, s.win_w);
    let y1 = (y1 + 2).clamp(0, s.win_h);
    if x1 <= x0 || y1 <= y0 {
        return full;
    }
    (mx + x0, my + y0, x1 - x0, y1 - y0)
}

/// Where the HUD belongs for the current motion/screen state, or None
/// when no non-overlapping placement exists inside the usable screen.
pub(crate) fn hud_target(s: &Shared, size: (i32, i32)) -> Option<(i32, i32)> {
    let geo = current_geometry(s);
    hud_position(art_envelope(s), size, geo.screen)
}

/// Two-phase open-chat handoff, phase one: consume the triple-click
/// request and clone its dispatch targets under a single short borrow.
/// Returning owned data lets the caller drop every RefCell guard before
/// the picker maps — mapping can synchronously cancel the gesture, and
/// that callback also borrows Shared.
pub(crate) fn take_chat_jump_targets(shared: &RefCell<Shared>) -> Option<Vec<model::ChatMeta>> {
    let mut s = shared.borrow_mut();
    if !s.behavior.take_open_chat() {
        return None;
    }
    let snap = s.snapshot.as_ref()?;
    if let Some(sel) = &s.selected_chat {
        if let Some(c) = snap.chats.iter().find(|c| &c.id == sel) {
            return Some(vec![c.clone()]);
        }
    }
    let mut chats = snap.chats.clone();
    chats.sort_by(|a, b| b.last_message_at.cmp(&a.last_message_at));
    Some(chats)
}

/// Surfaces <=140 logical px wide (legacy 96x128) have no room for the
/// full Devin/Codex labels: they get one-letter names and
/// percentage-only cells. Everything still fits inside the badge.
pub(crate) fn usage_compact(win_w: i32) -> bool {
    win_w <= 140
}

/// Column width for one usage meter: window width minus badge padding
/// (16), provider name (38 normal / 14 compact) and spacing (8), halved
/// for the two columns. Capped so wide windows stay compact.
pub(crate) fn usage_cell_width(win_w: i32) -> i32 {
    if usage_compact(win_w) {
        ((win_w - 16 - 14 - 8) / 2).clamp(20, 28)
    } else {
        ((win_w - 16 - 38 - 8) / 2).clamp(24, 66)
    }
}

/// Localized window tag for the compact gauge text.
pub(crate) fn usage_window_tag(label: &str) -> &str {
    match label {
        "24h" => "24ч",
        "7d" => "7д",
        "5h" => "5ч",
        other => other,
    }
}

/// Compact cell text: localized window tag + percent from usage.rs.
/// Percentage-only on narrow surfaces; the tags stay in the tooltip.
pub(crate) fn usage_window_text(w: &usage::WindowUsage, compact: bool) -> String {
    if compact {
        w.percent_text()
    } else {
        format!("{} {}", usage_window_tag(w.label), w.percent_text())
    }
}

/// Localized, allowlisted problem text — cache payload strings never
/// reach the UI.
#[cfg(unix)]
pub(crate) fn usage_problem_text(problem: &str) -> &'static str {
    match problem {
        "no-credentials" | "unauthorized" => "Нужен вход в Codex/Devin в Zeron",
        "missing" | "missing-windows" | "missing-timestamp" => "Нет данных",
        "multiple-accounts" => "Несколько аккаунтов: источник неоднозначен",
        "network" | "provider-error" => "Обновление Zeron не удалось",
        "cache-unavailable" => "Кэш Zeron недоступен",
        "stale" => "Данные устарели",
        "direct-auth" => "Нужен вход в Codex CLI",
        "direct-timeout" => "Codex CLI не отвечает",
        "direct-rate-limited" => "Codex CLI: лимит запросов",
        "direct-schema" => "Ответ Codex CLI не распознан",
        "direct-unavailable" | "direct-network" => "Обновление Codex CLI не удалось",
        _ => "Нет данных",
    }
}

/// Provenance of a provider's numbers: the Zeron cache is the default;
/// the Codex fallback does not switch accounts — it is always labeled
/// as the CLI's current local login when direct.
#[cfg(unix)]
pub(crate) fn usage_source_text(source: usage::UsageSource) -> &'static str {
    match source {
        usage::UsageSource::ZeronCache => "кэш Zeron",
        usage::UsageSource::CodexDirect => "Codex CLI (прямое чтение, текущий локальный вход)",
    }
}

/// Short local timestamp, or a placeholder when it is not ISO-8601 —
/// raw cache strings never reach the UI.
#[cfg(unix)]
pub(crate) fn usage_ts_text(text: &str) -> String {
    crate::timefmt::format_local_iso(text).unwrap_or_else(|| "--".to_string())
}

#[cfg(unix)]
pub(crate) fn usage_ms_text(ms: u64) -> Option<String> {
    let secs = i64::try_from(ms / 1000).ok()?;
    crate::timefmt::format_local(secs)
}

#[cfg(unix)]
pub(crate) fn usage_row_tooltip(p: &usage::ProviderUsage) -> String {
    let name = match p.provider {
        usage::Provider::Devin => "Devin",
        usage::Provider::Codex => "Codex",
    };
    let mut lines = vec![format!("Израсходовано {name}:")];
    for w in &p.windows {
        let remain = w
            .remaining_percent()
            .map(|v| format!("{v}%"))
            .unwrap_or_else(|| "—".to_string());
        let reset = w
            .resets_at
            .as_deref()
            .map(usage_ts_text)
            .unwrap_or_else(|| "—".to_string());
        let note = match w.state {
            usage::WindowState::Live => "",
            usage::WindowState::Stale => " · устарело",
            usage::WindowState::ResetPending => " · ожидает обновления",
            usage::WindowState::Unavailable => " · нет данных",
        };
        lines.push(format!(
            "{} {} · осталось {remain} · сброс {reset}{note}",
            usage_window_tag(w.label),
            w.percent_text(),
        ));
    }
    if let Some(fetched) = p.fetched_at_ms.and_then(usage_ms_text) {
        lines.push(format!("данные от {fetched}"));
    }
    lines.push(format!("Источник: {}", usage_source_text(p.source)));
    if let Some(problem) = p.problem {
        lines.push(usage_problem_text(problem).to_string());
    }
    lines.join("\n")
}

/// Select a prepared asset set under `dir`. Newest complete published set
/// wins (a manifest is only written once every animation passes), then the
/// base `assets/` set — manifest or raw source presence counts for legacy.
pub(crate) fn asset_root_in(dir: &Path) -> Option<PathBuf> {
    for version in ["v6", "v5", "v4", "v3", "v2"] {
        let candidate = dir.join("assets").join(version);
        if candidate.join("manifest.json").is_file() {
            return Some(candidate);
        }
    }
    let base = dir.join("assets");
    if base.join("manifest.json").is_file() || base.join("raw").is_dir() {
        return Some(base);
    }
    None
}

/// The wardrobe pack of one look under `dir`, when complete enough to
/// carry a manifest. Frame/decode validation happens at load time.
pub(crate) fn wardrobe_root_in(dir: &Path, look: &str) -> Option<PathBuf> {
    let candidate = dir.join("assets").join("wardrobe").join(look);
    if candidate.join("manifest.json").is_file() {
        return Some(candidate);
    }
    None
}

/// Resolve the asset root for this invocation. Explicit --assets always
/// wins (and conflicts with --outfit at parse time). Otherwise the same
/// ancestor walk as the legacy V6 search applies, preferring
/// assets/wardrobe/<look> in each directory: the look is the explicit
/// --outfit or an implicit Workshop. A legacy-only deployment without
/// any wardrobe directory keeps resolving to V6 exactly as before. An
/// explicit outfit that is installed nowhere is a visible error, never
/// a silent fallthrough to V6.
pub(crate) fn resolve_assets(cli: &Cli) -> Result<PathBuf, String> {
    let mut roots: Vec<PathBuf> = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        roots.extend(exe.ancestors().skip(1).map(Path::to_path_buf));
    }
    roots.push(PathBuf::from("."));
    resolve_assets_in(cli, &roots)
}

/// Resolution over an explicit search path, split out for fixtures:
/// production feeds executable ancestors plus the working directory.
pub(crate) fn resolve_assets_in(cli: &Cli, roots: &[PathBuf]) -> Result<PathBuf, String> {
    if let Some(p) = &cli.assets {
        return Ok(p.clone());
    }
    let look = cli.outfit.as_deref().unwrap_or("Workshop");
    let mut searched: Vec<&PathBuf> = Vec::new();
    for dir in roots {
        if searched.iter().any(|d| ***d == **dir) {
            continue;
        }
        searched.push(dir);
        if let Some(w) = wardrobe_root_in(dir, look) {
            return Ok(w);
        }
        if cli.outfit.is_none() {
            // Implicit only: legacy fallback chain in the same directory.
            if let Some(p) = asset_root_in(dir) {
                return Ok(p);
            }
        }
    }
    if let Some(o) = &cli.outfit {
        return Err(format!(
            "outfit '{o}' is not installed: no assets/wardrobe/{o}/manifest.json \
             found beside the executable or in the working directory"
        ));
    }
    Ok(PathBuf::from("assets"))
}

/// Effective integer scale for a startup: the 320px wardrobe camera
/// (V3) defaults to scale 1 — its logical size is already the native
/// master size — while V1/V2 keep the historical default 2. Explicit
/// --scale always wins, but V3 is capped at 2: 8 frames x 43 scenes of
/// 320x320 RGBA scale superlinearly, and anything beyond 2 is a memory
/// footgun with no design review behind it.
pub(crate) fn effective_scale(cli: &Cli, version: Option<u32>) -> Result<u32, String> {
    if version == Some(3) {
        if cli.scale_explicit && cli.scale > 2 {
            return Err(format!(
                "--scale {} is too large for the 320px wardrobe camera (maximum 2;                  scale 1 is the native size)",
                cli.scale
            ));
        }
        if !cli.scale_explicit {
            return Ok(1);
        }
    }
    Ok(cli.scale)
}

/// Startup asset resolution shared by both backends: outfit-aware root,
/// effective scale and the decoded set. Err is fatal configuration —
/// the caller reports it and exits before any surface exists.
pub(crate) fn startup_assets(cli: &Cli) -> Result<(PathBuf, assets::AssetSet, u32), String> {
    let root = resolve_assets(cli)?;
    let version = assets::manifest_version(&root);
    let scale = effective_scale(cli, version)?;
    let set = assets::load(&root, scale);
    // A bundled wardrobe set must load completely: an explicit outfit
    // choice or a look directory under assets/wardrobe/ may never
    // activate with missing frames. Legacy and unrelated custom sets
    // keep their partial-load behavior.
    let bundled = cli.outfit.is_some()
        || root.parent().and_then(|p| p.file_name()) == Some(std::ffi::OsStr::new("wardrobe"));
    if bundled && (version != Some(3) || !set.errors.is_empty()) {
        let detail = if set.errors.is_empty() {
            "not a version-3 wardrobe manifest".to_string()
        } else {
            set.errors.join("; ")
        };
        return Err(format!(
            "incomplete wardrobe at {}: {}",
            root.display(),
            detail
        ));
    }
    Ok((root, set, scale))
}

/// Reconstruct the last display state for --status replies.
pub(crate) fn last_display(sh: &Rc<RefCell<Shared>>) -> model::DisplayState {
    let s = sh.borrow();
    let connected = s.connected
        && s.snapshot
            .as_ref()
            .is_some_and(|sn| sn.fresh(Instant::now()));
    model::DisplayState {
        emotion: s.last_emotion,
        badge: String::new(),
        connected,
        counts: s.last_counts.clone().unwrap_or_default(),
        kind: s.last_kind,
        selected_title: None,
        attention_episode: false,
        completion_episode: false,
    }
}

/// What changed after a successful asset hot-reload; the platform layer
/// reapplies its input region in any case and resizes the surface only
/// when `resized` — a profile change (V1<->V2) invalidates every sizing
/// constraint.
pub(crate) struct AssetPoll {
    pub(crate) resized: bool,
}

impl Shared {
    /// Drain the zeron engine and monitor-event channels into state.
    /// `apply_monitor` performs the platform-side output move and reports
    /// whether the connector could be bound now (false = retry next poll,
    /// e.g. GDK does not list the output yet). `on_snapshot` lets the
    /// platform refresh its chat list without a UI type leaking in here.
    pub(crate) fn drain_channels(
        &mut self,
        rx_z: &mpsc::Receiver<zeron::EngineMsg>,
        rx_h: &mpsc::Receiver<hyprland::HyprEvent>,
        mut apply_monitor: impl FnMut(&str) -> bool,
        mut on_snapshot: impl FnMut(&Shared),
    ) {
        for msg in rx_z.try_iter() {
            match msg {
                zeron::EngineMsg::Snapshot(snap) => {
                    self.snapshot = Some(snap);
                    self.connected = true;
                    on_snapshot(&*self);
                }
                zeron::EngineMsg::Down(e) => {
                    self.connected = false;
                    self.last_error = Some(e);
                }
            }
        }
        for ev in rx_h.try_iter() {
            match ev {
                hyprland::HyprEvent::State { monitors, clients } => {
                    self.hypr_ok = true;
                    if self
                        .applied_monitor
                        .as_ref()
                        .is_some_and(|name| !monitors.iter().any(|m| &m.name == name))
                    {
                        self.applied_monitor = None;
                    }
                    let mut connector_changed = false;
                    // Keep the CLI pin across hotplug. Use the last
                    // successful output for geometry until the platform
                    // surface moves us.
                    if let Some(name) = hyprland::monitor_to_apply(
                        &monitors,
                        self.cli.monitor.as_deref().or(self.monitor_name.as_deref()),
                        self.applied_monitor.as_deref(),
                    ) {
                        // No matching platform surface yet: retry next
                        // poll — do not record an apply that never happened.
                        if apply_monitor(&name) {
                            self.monitor_name = Some(name.clone());
                            self.applied_monitor = Some(name);
                            connector_changed = true;
                        }
                    }
                    // Install the fresh lists BEFORE geometry reads them;
                    // reanchor must use the new monitor's real rectangle.
                    self.monitors = monitors;
                    self.clients = clients;
                    if let Some(name) = &self.monitor_name {
                        if let Some(mon) = self.monitors.iter().find(|m| &m.name == name) {
                            let nb = hyprland::usable_bounds(mon, self.win_w, self.win_h);
                            let changed = nb.min_x != self.bounds.min_x
                                || nb.min_y != self.bounds.min_y
                                || nb.max_x != self.bounds.max_x
                                || nb.max_y != self.bounds.max_y;
                            self.bounds = nb;
                            if connector_changed {
                                // Input captured on the removed output is
                                // dead; support anchor is kept for reanchor.
                                self.behavior.cancel_all();
                            }
                            // Resize/unplug/connector re-anchors a snapped
                            // support to the new usable edge; a held press
                            // is exempt.
                            if (changed || connector_changed) && !self.behavior.is_pressing() {
                                let pos =
                                    (self.motion.x.round() as i32, self.motion.y.round() as i32);
                                let geo = current_geometry(self);
                                if let Some((tx, ty)) = self.behavior.reanchor(pos, geo) {
                                    self.motion.x = tx as f64;
                                    self.motion.y = ty as f64;
                                }
                            }
                        }
                    }
                }
                hyprland::HyprEvent::Unavailable(e) => {
                    self.hypr_ok = false;
                    self.last_error = Some(e);
                }
            }
        }
    }

    /// One tick of pure state: demo cycling, engine observation, behavior
    /// clocks and the animation pick. Returns the display state, the
    /// clamped dt for the frame clock and the visibility decision —
    /// callers use them for widget updates and surface placement.
    pub(crate) fn advance(
        &mut self,
        now: Instant,
    ) -> (model::DisplayState, Duration, hyprland::Visibility) {
        let dt = now
            .duration_since(self.last_tick)
            .min(Duration::from_millis(500));
        self.last_tick = now;

        if let Some(start) = self.cycle_demo {
            if now.duration_since(start) >= CYCLE_EVERY {
                let cur = self
                    .demo
                    .as_deref()
                    .and_then(parse_demo_emotion)
                    .unwrap_or(model::Emotion::Idle);
                let idx = DEMO_EMOTIONS.iter().position(|e| *e == cur).unwrap_or(0);
                let next = DEMO_EMOTIONS[(idx + 1) % DEMO_EMOTIONS.len()];
                // Rotating demos clears any forced reaction left behind.
                self.behavior.clear_transients();
                if next == model::Emotion::Joy {
                    // Entering the Joy demo restarts its visual budget.
                    self.joy_elapsed = Duration::ZERO;
                }
                self.demo = Some(format!("{next:?}").to_lowercase());
                self.demo_forced_dance = false;
                self.cycle_demo = Some(now);
            }
        }

        let snap = self.snapshot.clone();
        let sel = self.selected_chat.clone();
        let connected = self.connected;
        let mut display = self
            .engine
            .observe(snap.as_ref(), connected, sel.as_deref(), now);
        if !display.connected {
            if let Some(c) = &self.last_counts {
                display.counts = c.clone();
                display.badge = format!("disconnected · {}", c.summary());
            }
        }
        // A fresh awaiting-input/error episode interrupts an active blush;
        // a drag reaction is untouched. Semantic status stays live.
        if display.attention_episode {
            self.behavior.interrupt_blush();
        }
        // The held drag keeps input priority. After release, the native
        // pack's cosmetic settle yields to a question or error.
        if self.demo.is_none()
            && matches!(
                display.kind,
                model::StatusKind::AwaitingInput | model::StatusKind::Error
            )
            && self.behavior.settling()
            && self
                .assets
                .animations
                .get("dragged")
                .is_some_and(|a| a.timing.is_some())
        {
            self.behavior.clear_transients();
        }
        // Reaction demos (blush/dragged) keep the live emotion; they only
        // drive the behavior layer and the demo label.
        let reaction_demo = matches!(self.demo.as_deref(), Some("blush") | Some("dragged"));
        if let Some(name) = self.demo.clone() {
            if !reaction_demo {
                let emo = parse_demo_emotion(&name).unwrap_or(model::Emotion::Idle);
                display.emotion = emo;
            }
            display.badge = format!("demo: {name} · {}", display.badge);
        }
        if reaction_demo {
            match self.demo.as_deref() {
                Some("blush") => self.behavior.force_reaction(behavior::Reaction::Blush),
                Some("dragged") => self.behavior.force_reaction(behavior::Reaction::Dragged),
                _ => {}
            }
        }

        let vis = self.visibility();
        let hidden = vis != hyprland::Visibility::Visible;
        // Stationary pet: advance() only clamps the (possibly dragged)
        // position into the allowed bounds; automatic roaming is absent.
        // V2's transparent inset lets the window rest past the usable edge.
        let ab = allowed_bounds(self);
        self.motion.advance(0.0, ab, false);
        // One visual-playing predicate for frame/ambient/focus/joy and
        // reaction clocks: paused or hidden freezes them. Click-through
        // only disables input — visuals keep running.
        let playing = self.visual_playing();
        let dragging = self.behavior.reaction == Some(behavior::Reaction::Dragged);
        // Remember the rendered source before tick can end a short settle.
        // Held ticks keep the same phase even after the dragged art appears.
        if playing
            && dragging
            && self.demo.is_none()
            && display.emotion == model::Emotion::Idle
            && self.drag_idle.is_none()
        {
            self.drag_idle = self.timed_drag_source();
        }
        if playing {
            self.behavior.tick(dt);
        } else {
            self.behavior.cancel();
        }
        if self.click_through {
            // Input path is empty: drop any captured press, keep visuals.
            self.behavior.cancel_capture();
        }
        if hidden {
            // Fullscreen/monitor loss: drop capture and transients but
            // keep the established support for the re-anchor on return.
            self.behavior.cancel_all();
        }
        if display.emotion == model::Emotion::Focus && playing {
            self.focus_elapsed += dt;
        } else if display.emotion != model::Emotion::Focus {
            self.focus_elapsed = Duration::ZERO;
        }
        if display.emotion == model::Emotion::Idle && playing {
            let posture_bridge = self.bridge.as_ref().is_some_and(|b| {
                matches!(
                    b.route.as_str(),
                    "standing_idle-to-floor_idle" | "floor_idle-to-standing_idle"
                ) && self
                    .assets
                    .animations
                    .get(&b.source)
                    .is_some_and(|a| a.timing.is_some())
            });
            let timed_drag = dragging
                && self
                    .assets
                    .animations
                    .get("dragged")
                    .is_some_and(|a| a.timing.is_some());
            if self.demo.is_none() && (self.drag_idle.is_some() || timed_drag || posture_bridge) {
                self.ambient_elapsed = Duration::ZERO;
            } else {
                self.ambient_elapsed += dt;
            }
        } else if display.emotion != model::Emotion::Idle {
            self.ambient_elapsed = Duration::ZERO;
        }
        // Joy budget: reset only on a NEW completion episode; demo/cycle
        // entry into Joy resets in apply_cli. Consumed budget survives
        // higher-priority interruptions and resumes on return.
        self.joy_elapsed = behavior::joy_elapsed_next(
            self.joy_elapsed,
            display.completion_episode,
            display.emotion == model::Emotion::Joy,
            playing,
            dt,
        );

        let anim = pick_animation(self, &display);
        self.last_counts = Some(display.counts.clone());
        self.last_emotion = display.emotion;
        self.last_kind = display.kind;
        if hidden || self.demo.is_some() || display.emotion != model::Emotion::Idle {
            self.drag_idle = None;
        }
        self.reconcile_visual(anim);
        (display, dt, vis)
    }

    /// Transition-aware visual switching. An active bridge whose target
    /// is no longer wanted is cancelled immediately — an urgent drag or
    /// a fresh semantic state is honored now, never after a stale cel
    /// sequence. A declared route holds the source loop (clock untouched)
    /// until its exit frame. Timed same-pose loops can hand off at a nearby cel boundary.
    pub(crate) fn reconcile_visual(&mut self, wanted: String) {
        // Drop stale state when the target changed OR the route data is
        // no longer present/valid — a hot reload that removes the route
        // (or leaves V3) must never pin the source loop forever.
        if self.bridge.as_ref().is_some_and(|b| {
            wanted != b.target
                || self.assets.version != 3
                || !self.assets.transitions.contains_key(&b.route)
                || !self.assets.animations.contains_key(&b.route)
        }) {
            self.bridge = None;
        }
        if self
            .handoff
            .as_ref()
            .is_some_and(|(target, _)| target != &wanted)
        {
            self.handoff = None;
        }
        if let Some((source, elapsed)) = self.drag_idle.take_if(|_| wanted != "dragged") {
            if matches!(wanted.as_str(), "standing_idle" | "floor_idle")
                && next_visual(&source, &wanted, &self.assets.transitions).is_some()
            {
                self.current_anim = source;
                self.anim_elapsed = elapsed;
            }
        }
        if self.bridge.is_some() || wanted == self.current_anim {
            return;
        }
        let route = if self.assets.version == 3 {
            next_visual(&self.current_anim, &wanted, &self.assets.transitions)
                .filter(|r| self.assets.animations.contains_key(r))
        } else {
            None
        };
        match route {
            Some(route) => {
                self.bridge = Some(BridgeState {
                    route,
                    source: self.current_anim.clone(),
                    target: wanted,
                    waiting: true,
                });
            }
            None => {
                if let Some(delay) = self.handoff_delay(&wanted) {
                    self.handoff
                        .get_or_insert((wanted, self.anim_elapsed + delay));
                    return;
                }
                self.handoff = None;
                self.current_anim = wanted;
                self.anim_elapsed = Duration::ZERO;
            }
        }
    }

    fn timed_drag_source(&self) -> Option<(String, Duration)> {
        let (source, phase) = match self.current_anim.as_str() {
            "standing_idle" | "floor_idle" => (self.current_anim.as_str(), self.anim_elapsed),
            // Dance and recline have their own timelines. Re-enter the
            // authored idle source on cel zero before waiting for its exit.
            "standing_dance_back" => ("standing_idle", Duration::ZERO),
            "floor_dance_back" | "floor_recline" => ("floor_idle", Duration::ZERO),
            _ => return None,
        };
        self.assets.animations.get(source)?.timing.as_ref()?;
        Some((source.to_string(), phase))
    }

    fn handoff_delay(&self, wanted: &str) -> Option<Duration> {
        let priority = matches!(
            self.last_kind,
            model::StatusKind::AwaitingInput
                | model::StatusKind::Error
                | model::StatusKind::Disconnected
        );
        if priority || self.demo.is_some() || self.behavior.reaction.is_some() {
            return None;
        }
        let pose = effective_placement(self).prefix();
        let same_pose = |key: &str| key.strip_prefix(pose).is_some_and(|s| s.starts_with('_'));
        if !same_pose(&self.current_anim) || !same_pose(wanted) {
            return None;
        }
        let timing = self
            .assets
            .animations
            .get(&self.current_anim)?
            .timing
            .as_ref()?;
        Some(Duration::from_millis(
            timing.handoff_delay(self.anim_elapsed.as_millis() as u64, 180),
        ))
    }

    /// The frame clock follows the same visual-playing predicate as the
    /// ambient/focus/joy clocks: paused or hidden freezes animation.
    pub(crate) fn advance_frame_clock(&mut self, dt: Duration) {
        if !self.visual_playing() {
            // Paused or hidden: the transition countdown freezes with
            // every other visual clock and resumes verbatim.
            return;
        }
        let t0 = self.anim_elapsed;
        self.anim_elapsed += dt;
        if let Some((target, _)) = self
            .handoff
            .take_if(|(_, deadline)| self.anim_elapsed >= *deadline)
        {
            self.current_anim = target;
            self.anim_elapsed = Duration::ZERO;
            return;
        }
        let Some(mut b) = self.bridge.clone() else {
            return;
        };
        if b.waiting {
            // Waiting on the source loop: crossing into the exit frame
            // inside this tick's interval starts the bridge at phase
            // zero — the first cel is never skipped by leftover time.
            let crossing = self
                .assets
                .animations
                .get(&b.source)
                .zip(self.assets.transitions.get(&b.route))
                .is_some_and(|(src, spec)| {
                    if let Some(timing) = &src.timing {
                        let from = t0.as_millis() as u64;
                        return timing.frame(from) == spec.exit_frame
                            || timing.crossed(
                                spec.exit_frame,
                                from,
                                self.anim_elapsed.as_millis() as u64,
                            );
                    }
                    crossed_exit_frame(
                        spec.exit_frame,
                        if src.frames.is_empty() {
                            // Empty frame vecs exist only in headless
                            // fixtures for legacy eight-frame V3 loops.
                            crate::assets::V3_FRAMES_PER_ANIM
                        } else {
                            src.frames.len()
                        },
                        src.frame_ms.max(1),
                        t0.as_millis() as u64,
                        self.anim_elapsed.as_millis() as u64,
                    )
                });
            if crossing {
                self.current_anim = b.route.clone();
                self.anim_elapsed = Duration::ZERO;
                b.waiting = false;
                self.bridge = Some(b);
            }
        } else if self.current_anim == b.route {
            // Playing: completion lands on the target loop at phase
            // zero (its first frame), never mid-cycle.
            let total = self
                .assets
                .transitions
                .get(&b.route)
                .map(|spec| bridge_total_ms(&spec.durations_ms))
                .unwrap_or(0);
            if self.anim_elapsed.as_millis() as u64 >= total {
                self.current_anim = b.target.clone();
                self.anim_elapsed = Duration::ZERO;
                self.bridge = None;
            }
        }
    }

    /// Index into the current animation's frame list for anim_elapsed.
    /// Actual frame count from the loaded animation (V1=4, V2=8), never %4.
    pub(crate) fn frame_index(&self) -> usize {
        if let Some(spec) = self.assets.transitions.get(&self.current_anim) {
            return bridge_frame_index(&spec.durations_ms, self.anim_elapsed.as_millis() as u64);
        }
        let anim = self.assets.animations.get(&self.current_anim);
        if let Some(timing) = anim.and_then(|a| a.timing.as_ref()) {
            return timing.frame(self.anim_elapsed.as_millis() as u64);
        }
        let frame_ms = anim.map(|a| a.frame_ms).unwrap_or(160).max(1);
        let n = anim.map(|a| a.frames.len()).unwrap_or(1).max(1);
        ((self.anim_elapsed.as_millis() as u64 / frame_ms) as usize) % n
    }

    /// The frame to show this tick, if the animation has any.
    pub(crate) fn current_frame(&self) -> Option<assets::Frame> {
        self.assets
            .animations
            .get(&self.current_anim)
            .and_then(|a| a.frames.get(self.frame_index()).cloned())
    }

    /// Secondary badge line: expendable detail — counts, selected title,
    /// a `Демо:` marker for any active visual demo and an artwork-pending
    /// note — it may ellipsize. Semantic status is never affected by
    /// demo/pose.
    pub(crate) fn badge_secondary(&self, display: &model::DisplayState) -> String {
        let mut secondary = display.kind.detail(&display.counts);
        if let Some(t) = &display.selected_title {
            secondary = if secondary.is_empty() {
                t.clone()
            } else {
                format!("{secondary} · {t}")
            };
        }
        if self.assets.pending() {
            secondary = if secondary.is_empty() {
                "artwork pending".to_string()
            } else {
                format!("{secondary} · artwork pending")
            };
        }
        if let Some(d) = &self.demo {
            secondary = if secondary.is_empty() {
                format!("Демо: {d}")
            } else {
                format!("Демо: {d} · {secondary}")
            };
        }
        secondary
    }

    /// Asset hot-reload every ASSET_POLL_EVERY ticks; the last valid set
    /// is kept on failure. Some(_) means the set was applied — callers
    /// recompute their input region, and when `resized` also resize the
    /// surface (window, picture, overlay, default size on GTK).
    pub(crate) fn poll_assets(&mut self) -> Option<AssetPoll> {
        self.tick_count += 1;
        if !self.tick_count.is_multiple_of(ASSET_POLL_EVERY) {
            return None;
        }
        let m = assets::manifest_mtime(&self.asset_root);
        if m.is_none() || m == self.assets.manifest_mtime {
            return None;
        }
        let new = assets::load(&self.asset_root, self.cli.scale);
        if new.pending() && !self.assets.pending() {
            return None;
        }
        for e in &new.errors {
            log::warn!("assets reload: {e}");
        }
        let resized = new.version != self.assets.version
            || new.logical_w != self.assets.logical_w
            || new.logical_h != self.assets.logical_h;
        if resized {
            self.win_w = new.logical_w as i32 * self.cli.scale as i32;
            self.win_h = new.logical_h as i32 * self.cli.scale as i32;
            if let Some(name) = self.monitor_name.clone() {
                if let Some(mon) = self.monitors.iter().find(|m| m.name == name) {
                    self.bounds = hyprland::usable_bounds(mon, self.win_w, self.win_h);
                }
            }
        }
        if let Some(bridge) = self
            .bridge
            .take_if(|b| self.assets.transitions.get(&b.route) != new.transitions.get(&b.route))
        {
            self.current_anim = bridge.target;
            self.anim_elapsed = Duration::ZERO;
        }
        self.handoff = None;
        self.drag_idle = None;
        if !new.animations.contains_key(&self.current_anim) {
            self.current_anim = if new.version >= 2 {
                "standing_idle"
            } else {
                "idle"
            }
            .into();
            self.anim_elapsed = Duration::ZERO;
        }
        self.assets = new;
        if resized && !self.behavior.is_pressing() {
            let pos = (self.motion.x.round() as i32, self.motion.y.round() as i32);
            let geo = current_geometry(self);
            if let Some((tx, ty)) = self.behavior.reanchor(pos, geo) {
                self.motion.x = tx as f64;
                self.motion.y = ty as f64;
            }
        }
        Some(AssetPoll { resized })
    }

    /// Control-flag application shared by both backends: pause/resume,
    /// click-through, live/demo/cycle and --pose. Platform side effects
    /// (input region, margins) are reapplied by the caller — they
    /// recompute the same values when nothing changed.
    pub(crate) fn apply_cli(&mut self, cli: &Cli) {
        if cli.pause {
            self.motion.enabled = false;
        }
        if cli.resume {
            // Resume only re-enables motion; a manually pinned position
            // and its support anchor must survive pause/resume.
            self.motion.enabled = true;
        }
        if let Some(ct) = cli.click_through {
            self.click_through = ct;
        }
        if cli.live {
            self.demo = None;
            self.demo_forced_dance = false;
            self.cycle_demo = None;
            self.behavior.clear_pose();
            // --live also drops a forced transient reaction (e.g. a stuck
            // demo `dragged`) while keeping support and placement.
            self.behavior.clear_transients();
        }
        if let Some(d) = &cli.demo {
            // Switching demos clears the previous forced reaction first;
            // reaction demos re-apply below, emotion demos stay clean.
            self.behavior.clear_transients();
            self.demo = Some(d.clone());
            self.demo_forced_dance = d == "dance_back";
            self.cycle_demo = None;
            match d.as_str() {
                "blush" => self.behavior.force_reaction(behavior::Reaction::Blush),
                "dragged" => self.behavior.force_reaction(behavior::Reaction::Dragged),
                _ => {}
            }
            if d == "joy" {
                // An explicit --demo joy is a deliberate restart even when
                // Joy is already showing with a spent budget.
                self.joy_elapsed = Duration::ZERO;
            }
        }
        if cli.cycle_demo {
            self.behavior.clear_transients();
            self.demo = Some("idle".into());
            self.demo_forced_dance = false;
            self.cycle_demo = Some(Instant::now());
        }
        // --pose: display-only placement override, snapped through the same
        // contact/edge path as a real drag release.
        if let Some(p) = &cli.pose {
            if let Some(pl) = behavior::Placement::parse(p) {
                let pos = (self.motion.x.round() as i32, self.motion.y.round() as i32);
                let geo = current_geometry(self);
                if let Some((tx, ty)) = self.behavior.apply_pose(pl, pos, geo) {
                    self.motion.x = tx as f64;
                    self.motion.y = ty as f64;
                    self.motion.pinned = true;
                }
            }
        }
    }
}
