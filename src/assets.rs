//! Runtime asset loading and validation.
//!
//! Manifest schema (assets/manifest.json):
//! {"version":1,"frame_width":96,"frame_height":128,"animations":{
//!   "idle":{"frames":["frames/idle/00.png",...],"frame_ms":240}, ...}}
//!
//! All paths are relative to the asset directory. Frames must be 96x128
//! RGBA PNGs with nonempty alpha; malformed or outside-root paths are
//! rejected per-animation while valid art is kept.

#[cfg(unix)]
use gdk_pixbuf::{InterpType, Pixbuf};
#[cfg(unix)]
use gtk4::gdk;
use serde_json::Value;
use std::collections::HashMap;
use std::path::{Component, Path, PathBuf};
use std::time::SystemTime;

/// One decoded, display-scaled animation frame.
/// Unix keeps it as a GDK paintable texture; Windows stores premultiplied
/// BGRA ready for `UpdateLayeredWindow` / a 32bpp DIB section.
#[cfg(unix)]
pub type Frame = gdk::Texture;

/// One decoded, display-scaled animation frame as premultiplied BGRA
/// (color channels already multiplied by alpha, byte order B,G,R,A).
#[cfg(windows)]
#[derive(Debug, Clone)]
pub struct Frame {
    pub w: i32,
    pub h: i32,
    pub bgra: std::sync::Arc<[u8]>,
}

pub const FRAME_W: u32 = 96;
pub const FRAME_H: u32 = 128;

/// V2 (iskra-v6) profile: 256px source cells presented on a 160x160 logical
/// surface — ~25% larger character than V1, smooth bilinear upscale.
pub const V2_FRAME: u32 = 256;
pub const V2_LOGICAL_W: u32 = 160;
pub const V2_LOGICAL_H: u32 = 160;
pub const V2_PROFILE: &str = "iskra-v6";
pub const V2_FRAMES_PER_ANIM: usize = 8;
/// Smooth (interpolated) packs double the frames at half frame_ms; the
/// player is count-agnostic, so both densities are valid V2.
pub const V2_FRAMES_PER_ANIM_SMOOTH: usize = 16;
pub const V2_MIN_FRAME_MS: u64 = 30;
pub const V2_MAX_FRAME_MS: u64 = 2000;

/// V3 (iskra-wardrobe-320) profile: native 320x320 RGBA masters presented
/// on a 320x320 logical surface — the 1.0.0 wardrobe camera. Exactly the
/// 38 V2 scene keys plus five edge/corner extension keys,
/// canonical ordered paths frames/<key>/NN.png.
pub const V3_FRAME: u32 = 320;
pub const V3_LOGICAL: u32 = 320;
pub const V3_PROFILE: &str = "iskra-wardrobe-320";
pub const V3_FRAMES_PER_ANIM: usize = 8;
pub use crate::loop_timing::V3_TIMED_FRAMES;
const V3_COUNTS: &[usize] = &[V3_FRAMES_PER_ANIM, V3_TIMED_FRAMES];
pub const V3_EXTRA: [&str; 5] = [
    "top_edge_idle",
    "corner_top_left_idle",
    "corner_top_right_idle",
    "corner_bottom_left_idle",
    "corner_bottom_right_idle",
];

/// All 43 mandatory V3 animation names: the 38 V2 keys plus the five
/// edge/corner extensions.
pub fn v3_names() -> Vec<String> {
    let mut v = v2_names();
    for e in V3_EXTRA {
        v.push(e.to_string());
    }
    v
}

/// The exact ordered canonical frame paths of a V3 animation.
fn v3_canonical_frames(key: &str, count: usize) -> Vec<String> {
    (0..count)
        .map(|i| format!("frames/{key}/{i:02}.png"))
        .collect()
}

const V2_PREFIXES: [&str; 4] = ["standing", "floor", "wall_left", "wall_right"];
const V2_SUFFIXES: [&str; 9] = [
    "idle",
    "focus_laptop",
    "focus_solder",
    "question",
    "joy",
    "anger",
    "sadness",
    "blush",
    "dance_back",
];

/// All 38 mandatory V2 animation names (36 prefixed + dragged +
/// floor_recline), built at runtime since const concat cannot loop.
pub fn v2_names() -> Vec<String> {
    let mut v = Vec::with_capacity(38);
    for p in V2_PREFIXES {
        for s in V2_SUFFIXES {
            v.push(format!("{p}_{s}"));
        }
    }
    v.push("dragged".to_string());
    v.push("floor_recline".to_string());
    v
}

pub const ANIMATIONS: [&str; 8] = [
    "idle",
    "dance_back",
    "focus_laptop",
    "focus_solder",
    "joy",
    "anger",
    "sadness",
    "question",
];

pub fn frame_ms(name: &str) -> Option<u64> {
    Some(match name {
        "idle" | "sadness" => 240,
        "question" | "focus_laptop" | "focus_solder" => 180,
        "dance_back" => 180,
        "joy" | "anger" => 160,
        _ => return None,
    })
}

#[derive(Debug, Clone, PartialEq)]
pub struct ManifestEntry {
    pub frames: Vec<String>,
    pub frame_ms: u64,
    pub durations_ms: Option<[u64; V3_TIMED_FRAMES]>,
    /// V2 contact point in source pixels, normalized 0..1 at load.
    pub contact: Option<(u32, u32)>,
}

#[derive(Debug, Clone, PartialEq, Default)]
pub struct Manifest {
    pub animations: HashMap<String, ManifestEntry>,
    pub version: u32,
    pub profile: Option<String>,
    pub logical_w: u32,
    pub logical_h: u32,
    /// Declared one-shot transition routes (V3 only; empty for V1/V2).
    pub transitions: HashMap<String, BridgeSpec>,
}

/// One authored one-shot bridge between two loop keys: `frames` are the
/// canonical ordered cels, `durations_ms` the per-cel beats (same count),
/// `exit_frame` the source-loop frame index whose entry triggers the
/// bridge.
#[derive(Debug, Clone, PartialEq)]
pub struct BridgeSpec {
    pub frames: Vec<String>,
    pub durations_ms: Vec<u64>,
    pub exit_frame: usize,
}

/// The only bridge routes authored for the 1.0.0 wardrobe: exact idle
/// pairs plus the Workshop laptop focus pair. No reverse is fabricated
/// and no other combination exists.
pub const V3_BRIDGE_ROUTES: [&str; 4] = [
    "standing_idle-to-floor_idle",
    "floor_idle-to-standing_idle",
    "standing_idle-to-standing_focus_laptop",
    "standing_focus_laptop-to-standing_idle",
];

/// Parse and validate the optional `transitions` object of a V3
/// manifest. Any malformed declared transition rejects the whole
/// manifest; an absent object is valid and means zero routes.
fn parse_v3_transitions(
    v: &Value,
    animations: &HashMap<String, ManifestEntry>,
) -> Result<HashMap<String, BridgeSpec>, String> {
    let mut out = HashMap::new();
    let Some(t) = v.get("transitions") else {
        return Ok(out);
    };
    let obj = t
        .as_object()
        .ok_or("transitions is not an object".to_string())?;
    for (route, spec) in obj {
        if !V3_BRIDGE_ROUTES.contains(&route.as_str()) {
            return Err(format!("unknown transition route '{route}'"));
        }
        let frames: Vec<String> = spec
            .get("frames")
            .and_then(Value::as_array)
            .ok_or_else(|| format!("transition '{route}' has no frames array"))?
            .iter()
            .map(|f| {
                f.as_str()
                    .map(str::to_string)
                    .ok_or_else(|| format!("transition '{route}' frame is not a string"))
            })
            .collect::<Result<_, _>>()?;
        if frames.is_empty() || frames.len() > 16 {
            return Err(format!(
                "transition '{route}' needs 1..16 frames, got {}",
                frames.len()
            ));
        }
        // Canonical ordered paths: exactly transitions/<route>/NN.png.
        let canonical: Vec<String> = (0..frames.len())
            .map(|i| format!("transitions/{route}/{i:02}.png"))
            .collect();
        if frames != canonical {
            return Err(format!(
                "transition '{route}' frames are not the canonical ordered paths"
            ));
        }
        let durations_ms = parse_durations(route, spec, frames.len())?;
        // Only allow exits in the actual source loop. The native sit/stand
        // GIFs both leave at source cel 07 and contain nine one-shot cels.
        let (source, _) = route.split_once("-to-").ok_or("missing route source")?;
        let source_len = animations[source].frames.len();
        let exit_frame = spec
            .get("exit_frame")
            .and_then(Value::as_u64)
            .filter(|&e| e < source_len as u64)
            .ok_or_else(|| format!("transition '{route}' exit_frame outside source loop"))?
            as usize;
        if source_len == V3_TIMED_FRAMES
            && matches!(
                route.as_str(),
                "standing_idle-to-floor_idle" | "floor_idle-to-standing_idle"
            )
            && (frames.len() != V3_TIMED_FRAMES || exit_frame != 7)
        {
            return Err(format!(
                "transition '{route}' needs nine cels and exit_frame 7"
            ));
        }
        out.insert(
            route.clone(),
            BridgeSpec {
                frames,
                durations_ms,
                exit_frame,
            },
        );
    }
    Ok(out)
}

fn parse_durations(name: &str, entry: &Value, count: usize) -> Result<Vec<u64>, String> {
    let beats = entry
        .get("durations_ms")
        .and_then(Value::as_array)
        .filter(|beats| beats.len() == count)
        .ok_or_else(|| format!("'{name}': expected {count} durations_ms entries"))?;
    beats
        .iter()
        .map(|d| {
            d.as_u64()
                .filter(|d| (V2_MIN_FRAME_MS..=V2_MAX_FRAME_MS).contains(d))
                .ok_or_else(|| format!("'{name}': duration must be an integer in 30..2000 ms"))
        })
        .collect()
}

fn parse_v1_manifest(v: &Value) -> Result<Manifest, String> {
    if v.get("frame_width").and_then(Value::as_u64) != Some(FRAME_W as u64)
        || v.get("frame_height").and_then(Value::as_u64) != Some(FRAME_H as u64)
    {
        return Err("manifest frame size is not 96x128".into());
    }
    let anims = v
        .get("animations")
        .and_then(Value::as_object)
        .ok_or("manifest has no animations object")?;
    let mut animations = HashMap::new();
    for (name, a) in anims {
        let frames: Vec<String> = a
            .get("frames")
            .and_then(Value::as_array)
            .map(|f| {
                f.iter()
                    .filter_map(|p| p.as_str().map(str::to_string))
                    .collect()
            })
            .unwrap_or_default();
        let frame_ms = a.get("frame_ms").and_then(Value::as_u64).unwrap_or(0);
        animations.insert(
            name.clone(),
            ManifestEntry {
                frames,
                frame_ms,
                durations_ms: None,
                contact: None,
            },
        );
    }
    Ok(Manifest {
        animations,
        version: 1,
        profile: None,
        logical_w: FRAME_W,
        logical_h: FRAME_H,
        transitions: HashMap::new(),
    })
}

/// V2 entries must carry frame_ms, playback "loop" and an in-bounds
/// contact point; unknown names, unsafe paths, non-string frame entries
/// and malformed contacts fail the whole manifest.
/// Shared strict entry parser for the V2/V2-smooth/V3 families.
/// `counts` lists the accepted frame counts; `dim` bounds the contact;
/// `canonical` additionally requires the exact ordered
/// frames/<key>/NN.png sequence (V3).
fn parse_entry_dims(
    name: &str,
    a: &Value,
    dim: u32,
    counts: &[usize],
    canonical: bool,
) -> Result<ManifestEntry, String> {
    let raw = a
        .get("frames")
        .and_then(Value::as_array)
        .ok_or_else(|| format!("'{name}': missing frames"))?;
    // Raw length first: a non-string element must not be silently
    // dropped into an apparently-correct count.
    if !counts.contains(&raw.len()) {
        let want: Vec<String> = counts.iter().map(|c| c.to_string()).collect();
        return Err(format!(
            "'{name}' needs {} frames, got {}",
            want.join(" or "),
            raw.len()
        ));
    }
    let frames: Vec<String> = raw
        .iter()
        .map(|p| {
            p.as_str()
                .map(str::to_owned)
                .ok_or_else(|| format!("'{name}': non-string frame path"))
        })
        .collect::<Result<_, String>>()?;
    for rel in &frames {
        if resolve_rel(Path::new("."), rel).is_none() {
            return Err(format!("'{name}': unsafe frame path '{rel}'"));
        }
    }
    if canonical && frames != v3_canonical_frames(name, raw.len()) {
        return Err(format!(
            "'{name}': frame paths are not the canonical ordered frames/{name}/NN.png sequence"
        ));
    }
    let frame_ms = a.get("frame_ms").and_then(Value::as_u64).unwrap_or(0);
    if !(V2_MIN_FRAME_MS..=V2_MAX_FRAME_MS).contains(&frame_ms) {
        return Err(format!("'{name}': frame_ms {frame_ms} out of bounds"));
    }
    let playback = a.get("playback").and_then(Value::as_str).unwrap_or("");
    if playback != "loop" {
        return Err(format!("'{name}': playback '{playback}' != loop"));
    }
    let contact = a
        .get("contact")
        .and_then(Value::as_array)
        .ok_or_else(|| format!("'{name}': missing contact [x,y]"))?;
    // Exactly two numeric coordinates, bounds-checked as u64 BEFORE the
    // u32 cast (a huge value must not wrap into range).
    if contact.len() != 2 {
        return Err(format!("'{name}': contact must have exactly 2 entries"));
    }
    let cx = contact[0]
        .as_u64()
        .ok_or_else(|| format!("'{name}': non-numeric contact x"))?;
    let cy = contact[1]
        .as_u64()
        .ok_or_else(|| format!("'{name}': non-numeric contact y"))?;
    if cx >= dim as u64 || cy >= dim as u64 {
        return Err(format!("'{name}': contact [{cx},{cy}] out of bounds"));
    }
    let durations_ms = if canonical && frames.len() == V3_TIMED_FRAMES {
        let beats = parse_durations(name, a, V3_TIMED_FRAMES)?;
        let n = V3_TIMED_FRAMES as u64;
        if (beats.iter().sum::<u64>() + n / 2) / n != frame_ms {
            return Err(format!(
                "'{name}': frame_ms must equal the rounded mean duration"
            ));
        }
        Some(beats.try_into().map_err(|_| "invalid native frame count")?)
    } else {
        if canonical && a.get("durations_ms").is_some() {
            return Err(format!("'{name}': durations_ms requires a nine-frame loop"));
        }
        None
    };
    Ok(ManifestEntry {
        durations_ms,
        frames,
        frame_ms,
        contact: Some((cx as u32, cy as u32)),
    })
}

fn parse_v2_entry(name: &str, a: &Value) -> Result<ManifestEntry, String> {
    parse_entry_dims(
        name,
        a,
        V2_FRAME,
        &[V2_FRAMES_PER_ANIM, V2_FRAMES_PER_ANIM_SMOOTH],
        false,
    )
}

fn parse_v2_manifest(v: &Value) -> Result<Manifest, String> {
    if v.get("profile").and_then(Value::as_str) != Some(V2_PROFILE) {
        return Err(format!("manifest profile != {V2_PROFILE}"));
    }
    if v.get("frame_width").and_then(Value::as_u64) != Some(V2_FRAME as u64)
        || v.get("frame_height").and_then(Value::as_u64) != Some(V2_FRAME as u64)
    {
        return Err("manifest frame size is not 256x256".into());
    }
    if v.get("logical_width").and_then(Value::as_u64) != Some(V2_LOGICAL_W as u64)
        || v.get("logical_height").and_then(Value::as_u64) != Some(V2_LOGICAL_H as u64)
    {
        return Err("manifest logical size is not 160x160".into());
    }
    let anims = v
        .get("animations")
        .and_then(Value::as_object)
        .ok_or("manifest has no animations object")?;
    let known: std::collections::HashSet<String> = v2_names().into_iter().collect();
    let mut animations = HashMap::new();
    for (name, a) in anims {
        if !known.contains(name) {
            return Err(format!("unknown V2 animation '{name}'"));
        }
        animations.insert(name.clone(), parse_v2_entry(name, a)?);
    }
    // All 38 names mandatory: partial V2 is rejected as a whole.
    for name in v2_names() {
        if !animations.contains_key(&name) {
            return Err(format!("V2 animation '{name}' missing"));
        }
    }
    Ok(Manifest {
        animations,
        version: 2,
        profile: Some(V2_PROFILE.to_string()),
        logical_w: V2_LOGICAL_W,
        logical_h: V2_LOGICAL_H,
        transitions: HashMap::new(),
    })
}

/// V3 (iskra-wardrobe-320): exactly the 43 keys, each 8 or 9 canonical
/// ordered frames at the native 320px camera; anything else fails the
/// whole manifest.
fn parse_v3_manifest(v: &Value) -> Result<Manifest, String> {
    if v.get("profile").and_then(Value::as_str) != Some(V3_PROFILE) {
        return Err(format!("manifest profile != {V3_PROFILE}"));
    }
    if v.get("frame_width").and_then(Value::as_u64) != Some(V3_FRAME as u64)
        || v.get("frame_height").and_then(Value::as_u64) != Some(V3_FRAME as u64)
    {
        return Err("manifest frame size is not 320x320".into());
    }
    if v.get("logical_width").and_then(Value::as_u64) != Some(V3_LOGICAL as u64)
        || v.get("logical_height").and_then(Value::as_u64) != Some(V3_LOGICAL as u64)
    {
        return Err("manifest logical size is not 320x320".into());
    }
    let anims = v
        .get("animations")
        .and_then(Value::as_object)
        .ok_or("manifest has no animations object")?;
    let known: std::collections::HashSet<String> = v3_names().into_iter().collect();
    let mut animations = HashMap::new();
    for (name, a) in anims {
        if !known.contains(name) {
            return Err(format!("unknown V3 animation '{name}'"));
        }
        animations.insert(
            name.clone(),
            parse_entry_dims(name, a, V3_FRAME, V3_COUNTS, true)?,
        );
    }
    // All 43 names mandatory: partial V3 is rejected as a whole.
    for name in v3_names() {
        if !animations.contains_key(&name) {
            return Err(format!("V3 animation '{name}' missing"));
        }
    }
    let transitions = parse_v3_transitions(v, &animations)?;
    Ok(Manifest {
        animations,
        version: 3,
        profile: Some(V3_PROFILE.to_string()),
        logical_w: V3_LOGICAL,
        logical_h: V3_LOGICAL,
        transitions,
    })
}

pub fn parse_manifest(text: &str) -> Result<Manifest, String> {
    let v: Value = serde_json::from_str(text).map_err(|e| format!("manifest json: {e}"))?;
    match v.get("version").and_then(Value::as_u64) {
        Some(1) => parse_v1_manifest(&v),
        Some(2) => parse_v2_manifest(&v),
        Some(3) => parse_v3_manifest(&v),
        _ => Err("manifest version not 1, 2 or 3".into()),
    }
}

/// Just the manifest's version field, for scale decisions taken before
/// the full decode. None when the manifest is unreadable or unknown.
pub fn manifest_version(root: &Path) -> Option<u32> {
    let text = std::fs::read_to_string(root.join("manifest.json")).ok()?;
    let v: Value = serde_json::from_str(&text).ok()?;
    match v.get("version").and_then(Value::as_u64) {
        Some(n) => u32::try_from(n).ok(),
        None => None,
    }
}

/// Resolve a manifest-relative path; rejects absolute paths, `..`
/// traversal and anything escaping the asset root.
pub fn resolve_rel(root: &Path, rel: &str) -> Option<PathBuf> {
    let p = Path::new(rel);
    if p.is_absolute() {
        return None;
    }
    let mut out = root.to_path_buf();
    for c in p.components() {
        match c {
            Component::Normal(seg) => out.push(seg),
            Component::CurDir => {}
            _ => return None,
        }
    }
    Some(out)
}

/// Opaque (alpha > 0) bounding box of raw pixels; `None` when fully
/// transparent. `nch` is the channel count, alpha is the last channel.
fn alpha_bounds_px(
    w: usize,
    h: usize,
    stride: usize,
    nch: usize,
    data: &[u8],
) -> Option<(i32, i32, i32, i32)> {
    let mut min_x = w;
    let mut min_y = h;
    let mut max_x = 0usize;
    let mut max_y = 0usize;
    let mut any = false;
    for y in 0..h {
        for x in 0..w {
            let a = data[y * stride + x * nch + 3];
            if a > 0 {
                any = true;
                min_x = min_x.min(x);
                min_y = min_y.min(y);
                max_x = max_x.max(x);
                max_y = max_y.max(y);
            }
        }
    }
    any.then(|| {
        (
            min_x as i32,
            min_y as i32,
            (max_x + 1) as i32,
            (max_y + 1) as i32,
        )
    })
}

/// Opaque (alpha > 0) bounding box of a pixbuf; `None` when fully empty.
#[cfg(unix)]
pub fn alpha_bounds(pb: &Pixbuf) -> Option<(i32, i32, i32, i32)> {
    if !pb.has_alpha() {
        return Some((0, 0, pb.width(), pb.height()));
    }
    alpha_bounds_px(
        pb.width() as usize,
        pb.height() as usize,
        pb.rowstride() as usize,
        pb.n_channels() as usize,
        unsafe { pb.pixels() },
    )
}

/// Decode `path`, validate the source size and alpha channel, scale to
/// `out_w`x`out_h` (nearest for pixel art, smooth for the V2 profile) and
/// return the frame plus the *source* opaque bounds; callers rescale the
/// bounds into output pixels.
type DecodedFrame = (Frame, (i32, i32, i32, i32));

#[cfg(unix)]
fn decode_frame(
    path: &Path,
    src_w: i32,
    src_h: i32,
    out_w: i32,
    out_h: i32,
    smooth: bool,
) -> Result<DecodedFrame, String> {
    let rel = path.display();
    let pb = Pixbuf::from_file(path).map_err(|e| format!("{rel}: {e}"))?;
    if !pb.has_alpha() {
        return Err(format!("{rel}: RGB frame without alpha channel"));
    }
    if pb.width() != src_w || pb.height() != src_h {
        return Err(format!(
            "{rel}: {}x{} != {src_w}x{src_h}",
            pb.width(),
            pb.height()
        ));
    }
    let b = alpha_bounds(&pb).ok_or_else(|| format!("{rel}: fully transparent frame"))?;
    let scaled = pb
        .scale_simple(
            out_w,
            out_h,
            if smooth {
                InterpType::Bilinear
            } else {
                InterpType::Nearest
            },
        )
        .ok_or_else(|| format!("{rel}: scale failed"))?;
    Ok((gdk::Texture::for_pixbuf(&scaled), b))
}

#[cfg(windows)]
fn decode_frame(
    path: &Path,
    src_w: i32,
    src_h: i32,
    out_w: i32,
    out_h: i32,
    smooth: bool,
) -> Result<DecodedFrame, String> {
    let rel = path.display();
    let img = image::open(path).map_err(|e| format!("{rel}: {e}"))?;
    let rgba = img.to_rgba8();
    if img.color().channel_count() < 4 {
        return Err(format!("{rel}: RGB frame without alpha channel"));
    }
    if rgba.width() != src_w as u32 || rgba.height() != src_h as u32 {
        return Err(format!(
            "{rel}: {}x{} != {src_w}x{src_h}",
            rgba.width(),
            rgba.height()
        ));
    }
    let b = alpha_bounds_px(
        src_w as usize,
        src_h as usize,
        rgba.width() as usize * 4,
        4,
        rgba.as_raw(),
    )
    .ok_or_else(|| format!("{rel}: fully transparent frame"))?;
    let scaled = image::imageops::resize(
        &rgba,
        out_w.max(1) as u32,
        out_h.max(1) as u32,
        if smooth {
            image::imageops::FilterType::Triangle
        } else {
            image::imageops::FilterType::Nearest
        },
    );
    // RGBA -> premultiplied BGRA for UpdateLayeredWindow.
    let mut bgra = Vec::with_capacity(scaled.as_raw().len());
    for px in scaled.as_raw().chunks_exact(4) {
        let (r, g, bl, a) = (px[0] as u32, px[1] as u32, px[2] as u32, px[3] as u32);
        let pm = |c: u32| ((c * a + 127) / 255) as u8;
        bgra.extend_from_slice(&[pm(bl), pm(g), pm(r), a as u8]);
    }
    Ok((
        Frame {
            w: out_w,
            h: out_h,
            bgra: bgra.into(),
        },
        b,
    ))
}

fn union_bounds(a: Option<(i32, i32, i32, i32)>, b: (i32, i32, i32, i32)) -> (i32, i32, i32, i32) {
    match a {
        None => b,
        Some((x0, y0, x1, y1)) => (x0.min(b.0), y0.min(b.1), x1.max(b.2), y1.max(b.3)),
    }
}

#[derive(Debug)]
pub struct Animation {
    pub name: String,
    pub frame_ms: u64,
    pub(crate) timing: Option<crate::loop_timing::LoopTiming>,
    /// Frames already upscaled (nearest for V1, smooth for V2).
    pub frames: Vec<Frame>,
    /// Union opaque bounds across frames, in displayed (scaled) pixels.
    pub opaque_bounds: (i32, i32, i32, i32),
    /// Contact point normalized 0..1 within the frame (V2 only).
    pub contact: Option<(f64, f64)>,
}

#[derive(Debug, Default)]
pub struct AssetSet {
    pub animations: HashMap<String, Animation>,
    pub errors: Vec<String>,
    pub manifest_mtime: Option<SystemTime>,
    /// Logical (pre-scale) surface size; V1 = 96x128, V2 = 160x160.
    pub logical_w: u32,
    pub logical_h: u32,
    /// Manifest version actually loaded (0 when pending/failed).
    pub version: u32,
    /// Declared V3 bridge routes (empty for V1/V2 and on failure).
    pub transitions: HashMap<String, BridgeSpec>,
}

impl AssetSet {
    pub fn pending(&self) -> bool {
        self.animations.is_empty()
    }
}

fn load_animation(
    root: &Path,
    name: &str,
    entry: &ManifestEntry,
    scale: u32,
) -> Result<Animation, String> {
    if !ANIMATIONS.contains(&name) {
        return Err(format!("unknown animation '{name}'"));
    }
    if entry.frames.len() != 4 {
        return Err(format!(
            "'{name}' needs exactly 4 frames, got {}",
            entry.frames.len()
        ));
    }
    let expected_ms = frame_ms(name).unwrap_or(0);
    let mut frames = Vec::with_capacity(4);
    let mut ub: Option<(i32, i32, i32, i32)> = None;
    for rel in &entry.frames {
        let path =
            resolve_rel(root, rel).ok_or_else(|| format!("'{rel}' escapes the asset root"))?;
        let scale_i = scale as i32;
        let (frame, b) = decode_frame(
            &path,
            FRAME_W as i32,
            FRAME_H as i32,
            FRAME_W as i32 * scale_i,
            FRAME_H as i32 * scale_i,
            false,
        )?;
        ub = Some(union_bounds(
            ub,
            (b.0 * scale_i, b.1 * scale_i, b.2 * scale_i, b.3 * scale_i),
        ));
        frames.push(frame);
    }
    Ok(Animation {
        name: name.to_string(),
        timing: None,
        frame_ms: if entry.frame_ms > 0 {
            entry.frame_ms
        } else {
            expected_ms
        },
        frames,
        opaque_bounds: ub.unwrap_or((0, 0, 0, 0)),
        contact: None,
    })
}

/// V2 animation: 8 (or 16 smooth) RGBA 256x256 frames, bilinear upscale
/// to the 160x160 logical surface, per-animation contact normalized.
/// Frame/logical geometry of one strict asset family (V2 or V3).
struct Family {
    frame_dim: u32,
    logical_w: u32,
    logical_h: u32,
}

/// Shared loader for the V2/V3 families: strict count, bilinear upscale
/// to the logical surface, per-animation contact normalized.
fn load_animation_dims(
    root: &Path,
    name: &str,
    entry: &ManifestEntry,
    scale: u32,
    family: &Family,
    counts: &[usize],
) -> Result<Animation, String> {
    let frame_dim = family.frame_dim;
    let logical_w = family.logical_w;
    let logical_h = family.logical_h;
    if !counts.contains(&entry.frames.len()) {
        let want: Vec<String> = counts.iter().map(|c| c.to_string()).collect();
        return Err(format!(
            "'{name}' needs {} frames, got {}",
            want.join(" or "),
            entry.frames.len()
        ));
    }
    let out_w = logical_w as i32 * scale as i32;
    let out_h = logical_h as i32 * scale as i32;
    let mut frames = Vec::with_capacity(entry.frames.len());
    let mut ub: Option<(i32, i32, i32, i32)> = None;
    for rel in &entry.frames {
        let path =
            resolve_rel(root, rel).ok_or_else(|| format!("'{rel}' escapes the asset root"))?;
        let (frame, b) = decode_frame(
            &path,
            frame_dim as i32,
            frame_dim as i32,
            out_w,
            out_h,
            true,
        )?;
        // Bounds rescale: source bounds -> output pixels.
        let sx = out_w as f64 / frame_dim as f64;
        let sy = out_h as f64 / frame_dim as f64;
        ub = Some(union_bounds(
            ub,
            (
                (b.0 as f64 * sx) as i32,
                (b.1 as f64 * sy) as i32,
                (b.2 as f64 * sx) as i32,
                (b.3 as f64 * sy) as i32,
            ),
        ));
        frames.push(frame);
    }
    let contact = entry
        .contact
        .map(|(x, y)| (x as f64 / frame_dim as f64, y as f64 / frame_dim as f64));
    Ok(Animation {
        name: name.to_string(),
        frame_ms: entry.frame_ms,
        timing: entry
            .durations_ms
            .map(|beats| crate::loop_timing::LoopTiming::new(name, beats)),
        frames,
        opaque_bounds: ub.unwrap_or((0, 0, 0, 0)),
        contact,
    })
}

fn load_animation_v2(
    root: &Path,
    name: &str,
    entry: &ManifestEntry,
    scale: u32,
) -> Result<Animation, String> {
    load_animation_dims(
        root,
        name,
        entry,
        scale,
        &Family {
            frame_dim: V2_FRAME,
            logical_w: V2_LOGICAL_W,
            logical_h: V2_LOGICAL_H,
        },
        &[V2_FRAMES_PER_ANIM, V2_FRAMES_PER_ANIM_SMOOTH],
    )
}

/// Load and validate the whole asset directory.
/// V1: per-animation failures drop that animation only.
/// V2: all-or-nothing — any invalid/missing entry rejects the whole set so
/// a partial V6 can never activate (hot reload keeps the last valid set).
pub fn load(root: &Path, scale: u32) -> AssetSet {
    let mut set = AssetSet {
        logical_w: FRAME_W,
        logical_h: FRAME_H,
        ..AssetSet::default()
    };
    let manifest_path = root.join("manifest.json");
    set.manifest_mtime = std::fs::metadata(&manifest_path)
        .and_then(|m| m.modified())
        .ok();
    let text = match std::fs::read_to_string(&manifest_path) {
        Ok(t) => t,
        Err(e) => {
            set.errors.push(format!("manifest.json: {e}"));
            return set;
        }
    };
    let manifest = match parse_manifest(&text) {
        Ok(m) => m,
        Err(e) => {
            set.errors.push(e);
            return set;
        }
    };
    set.version = manifest.version;
    set.logical_w = manifest.logical_w;
    set.logical_h = manifest.logical_h;

    if manifest.version == 3 {
        // V3 memory is bounded strictly: 43 loops plus any declared
        // bridges at 320px never exceed scale 2, whatever the caller
        // passed — this covers both cold start and hot reload.
        let scale = scale.clamp(1, 2);
        for name in v3_names() {
            let Some(entry) = manifest.animations.get(&name) else {
                set.errors.push(format!("V3 animation '{name}' missing"));
                set.animations.clear();
                return set;
            };
            match load_animation_dims(
                root,
                &name,
                entry,
                scale,
                &Family {
                    frame_dim: V3_FRAME,
                    logical_w: V3_LOGICAL,
                    logical_h: V3_LOGICAL,
                },
                V3_COUNTS,
            ) {
                Ok(a) => {
                    set.animations.insert(name.clone(), a);
                }
                Err(e) => {
                    set.errors.push(e);
                    set.animations.clear();
                    return set; // reject whole V3
                }
            }
        }
        // Declared one-shot bridge cels decode as ordinary animations
        // stored under the literal route key, so the renderer, input
        // bounds and blit caches need no special case. Same union
        // bounds, 320px scaling and the floor contact line; a bad cel
        // rejects the whole set like any loop frame.
        set.transitions = manifest.transitions.clone();
        for (route, spec) in &manifest.transitions {
            let entry = ManifestEntry {
                frames: spec.frames.clone(),
                durations_ms: None,
                frame_ms: spec.durations_ms.first().copied().unwrap_or(150),
                contact: Some((160, 307)),
            };
            match load_animation_dims(
                root,
                route,
                &entry,
                scale,
                &Family {
                    frame_dim: V3_FRAME,
                    logical_w: V3_LOGICAL,
                    logical_h: V3_LOGICAL,
                },
                &[spec.frames.len()],
            ) {
                Ok(a) => {
                    set.animations.insert(route.clone(), a);
                }
                Err(e) => {
                    set.errors.push(e);
                    set.animations.clear();
                    set.transitions.clear();
                    return set; // reject whole V3
                }
            }
        }
        return set;
    }

    if manifest.version == 2 {
        for name in v2_names() {
            let Some(entry) = manifest.animations.get(&name) else {
                set.errors.push(format!("V2 animation '{name}' missing"));
                set.animations.clear();
                return set;
            };
            match load_animation_v2(root, &name, entry, scale) {
                Ok(a) => {
                    set.animations.insert(name.clone(), a);
                }
                Err(e) => {
                    set.errors.push(e);
                    set.animations.clear();
                    return set; // reject whole V2
                }
            }
        }
        return set;
    }

    for name in ANIMATIONS {
        match manifest.animations.get(name) {
            None => set
                .errors
                .push(format!("animation '{name}' missing from manifest")),
            Some(entry) => match load_animation(root, name, entry, scale) {
                Ok(a) => {
                    set.animations.insert(name.to_string(), a);
                }
                Err(e) => set.errors.push(e),
            },
        }
    }
    set
}

/// mtime of manifest.json, polled to detect regenerated assets.
pub fn manifest_mtime(root: &Path) -> Option<SystemTime> {
    std::fs::metadata(root.join("manifest.json"))
        .and_then(|m| m.modified())
        .ok()
}
