//! Headless release gate, using the platform's real decoder, not fixture PNGs.
use std::path::Path;
use zeron_pet::{assets, cli};

#[test]
#[ignore = "release gate: exercise all shipped native packs"]
fn every_selectable_outfit_decodes() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("assets/wardrobe");
    for look in cli::OUTFITS {
        let pack = assets::load(&root.join(look), 1);
        assert!(pack.errors.is_empty(), "{look}: {:?}", pack.errors);
        assert_eq!(pack.version, 3, "{look}");
        assert_eq!(pack.animations.len() - pack.transitions.len(), 43, "{look}");
        assert!(
            pack.transitions.contains_key("standing_idle-to-floor_idle")
                && pack.transitions.contains_key("floor_idle-to-standing_idle"),
            "{look}: missing authored floor transition"
        );
    }
}
