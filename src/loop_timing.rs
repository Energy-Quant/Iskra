//! Playback timetable for authored wardrobe loops. The first pass preserves
//! the GIF timing exactly. Later passes give sustained poses a little more
//! or less emphasis. Frame order and short blink beats stay intact.
pub const V3_TIMED_FRAMES: usize = 9;
const PASSES: usize = 4;
const BEATS: usize = V3_TIMED_FRAMES * PASSES;

#[derive(Debug)]
pub struct LoopTiming {
    ends: [u64; BEATS],
}

impl LoopTiming {
    pub fn new(name: &str, beats: [u64; V3_TIMED_FRAMES]) -> Self {
        let idle = name.ends_with("_idle") || name == "floor_recline";
        let mut ordered = beats;
        ordered.sort_unstable();
        let median = ordered[V3_TIMED_FRAMES / 2];
        let mut ends = [0; BEATS];
        let mut elapsed = 0;
        for (i, end) in ends.iter_mut().enumerate() {
            let frame = i % V3_TIMED_FRAMES;
            let pass = i / V3_TIMED_FRAMES;
            let base = beats[frame];
            // The idle seam can rest briefly. Relatively short accents
            // such as blinks retain their authored beat on every pass.
            let brief = base * 3 < median * 2;
            let duration = if brief || pass == 0 {
                base
            } else if idle && frame == 0 {
                let rest = [0, 100, 40, 160][pass];
                base + if base < 100 { rest / 4 } else { rest }
            } else {
                let accent = (base / 6).min(32);
                match (pass + frame) % 3 {
                    0 => base + accent,
                    1 => base - accent,
                    _ => base,
                }
            };
            elapsed += duration.clamp(30, 2000);
            *end = elapsed;
        }
        Self { ends }
    }

    /// Absolute cel number keeps interval checks correct over skipped ticks
    /// and timetable wraps, even when both sampled indices are identical.
    fn cel(&self, ms: u64) -> u64 {
        let period = self.ends[BEATS - 1];
        let phase = ms % period;
        ms / period * BEATS as u64 + self.ends.partition_point(|&end| end <= phase) as u64
    }

    pub fn frame(&self, ms: u64) -> usize {
        (self.cel(ms) % V3_TIMED_FRAMES as u64) as usize
    }

    pub fn crossed(&self, exit: usize, from: u64, to: u64) -> bool {
        let first = self.cel(from);
        let count = V3_TIMED_FRAMES as u64;
        let distance = (exit as u64 + count - 1 - first % count) % count + 1;
        self.cel(to).saturating_sub(first) >= distance
    }

    /// Prefer the seam if it is close. Otherwise hand off at the next
    /// cel boundary, with a firm upper bound even during long holds.
    pub fn handoff_delay(&self, ms: u64, limit: u64) -> u64 {
        let phase = ms % self.ends[BEATS - 1];
        let i = self.ends.partition_point(|&end| end <= phase);
        let seam = self.ends[(i / V3_TIMED_FRAMES + 1) * V3_TIMED_FRAMES - 1] - phase;
        if seam <= limit {
            seam
        } else {
            (self.ends[i] - phase).min(limit)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn authored_first_pass_then_bounded_variable_rests() {
        let beats = [140, 50, 110, 150, 100, 130, 170, 140, 190];
        let timing = LoopTiming::new("standing_idle", beats);
        let mut elapsed = 0;
        for (i, &duration) in beats.iter().enumerate() {
            assert_eq!(timing.frame(elapsed), i);
            elapsed += duration.clamp(30, 2000);
            assert_eq!(timing.frame(elapsed - 1), i);
        }
        let mut rests = Vec::new();
        for pass in 0..PASSES {
            let first = pass * V3_TIMED_FRAMES;
            let start = if first == 0 {
                0
            } else {
                timing.ends[first - 1]
            };
            rests.push(timing.ends[first] - start);
            assert_eq!(timing.ends[first + 1] - timing.ends[first], 50);
        }
        assert_eq!(rests, [140, 240, 180, 300]);
        assert_eq!(timing.frame(timing.ends[BEATS - 1]), 0);
    }

    #[test]
    fn fast_uniform_art_still_varies_without_a_long_hold() {
        let timing = LoopTiming::new("standing_idle", [70; 9]);
        let rest = timing.ends[9] - timing.ends[8];
        assert!(rest > 70 && rest <= 110);
        let focus = LoopTiming::new("standing_focus_laptop", [70; 9]);
        assert_ne!(focus.ends[11] - focus.ends[10], 70);
    }

    #[test]
    fn variable_exit_and_handoff_across_wraps_and_skipped_ticks() {
        let timing = LoopTiming::new("floor_idle", [200; 9]);
        for pass in 0..PASSES {
            let exit = timing.ends[pass * 9 + 6];
            assert!(!timing.crossed(7, exit - 50, exit - 1));
            assert!(timing.crossed(7, exit - 1, exit + 250));
            assert!(!timing.crossed(7, exit, exit + 1));
        }
        assert!(timing.crossed(7, 0, timing.ends[BEATS - 1]));
        assert_eq!(timing.handoff_delay(2, 180), 180);
        assert_eq!(timing.handoff_delay(185, 180), 15);
        assert_eq!(timing.handoff_delay(1750, 180), 50);
    }
}
