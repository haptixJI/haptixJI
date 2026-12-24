//! Streaming lookahead (`stream_lookahead`): streamed textures are asked for
//! as if the camera were already a moment further along its way.
//!
//! The title picks a streamed texture's levels by its distance from the
//! camera (`apps/larp` `hooks.rs` `stream_band`), one level a band, and asks
//! for the finer levels only once the texture is near. Driving fast, the
//! camera reaches a road before its finer levels are read, and the road
//! shows its coarsest level, near one colour.
//!
//! Here the camera's speed is followed from its position once a frame
//! ([`note_camera`], from the thread that records the upscaler's dispatch),
//! and every distance the title picks a band by is shortened by the way the
//! camera goes in the asked time ([`predicted_d2`]): at 50 m/s and 1.5 s, by
//! 75 m. A texture is then asked for its finer levels that much earlier.
//! Standing or walking, or with the option off, nothing changes. Textures
//! behind the camera are asked for finer levels too, for as long as it
//! moves; the streaming pressure still thins them (`crate::cardmem`).
//!
//! The streaming reach (`stream_reach`) works without motion: every
//! distance is divided by it ([`reached_d2`]), so at 2x a texture is asked
//! for the level the title gives it at half the distance, twice as far out.
//! When the title asks late (its streaming jobs run behind on a busy CPU),
//! the finer levels are then already on their way while the texture is
//! still that much further off, standing, walking or turning a corner.

//!
//! haptixJI: both step aside for a full card ([`note_room`]). Finer levels
//! asked for earlier take card memory, and a 10 GB card played with some
//! 470 MB under its target; without this the options would fill the card,
//! the streaming pressure would thin the same textures again, and the CPU
//! would load them twice. They fade out as the room under the target goes
//! from [`FULL_ROOM`] to [`NO_ROOM`], quickly, and come back slowly.
//!
//! From PengVIn's idea, as written by 20ktoolie for 20kVI (GPL-3.0),
//! <https://github.com/20ktoolie/20kVI>.

use std::sync::Mutex;
use std::sync::atomic::{AtomicU32, AtomicU64, Ordering::Relaxed};
use std::time::Instant;

/// The way ahead is at most this, in metres.
pub const MOST_AHEAD: f32 = 120.0;
/// Below this speed (m/s, a run) nothing is asked earlier.
const LEAST_SPEED: f32 = 5.0;
/// A step faster than this (m/s) is a camera cut.
const CUT_SPEED: f32 = 150.0;
/// Samples closer than this (ms) are one frame's.
const LEAST_STEP_MS: u64 = 8;
/// A gap longer than this (ms) is a load or a pause.
const PAUSE_MS: u64 = 500;
/// Each frame's share of the smoothed speed.
const SMOOTHING: f32 = 0.25;

/// The asked time, seconds (f32 bits); 0 off.
static ASKED: AtomicU32 = AtomicU32::new(0);
/// The way ahead now, metres (f32 bits): read at every band the title picks.
static AHEAD: AtomicU32 = AtomicU32::new(0);
/// Camera samples taken, for the log.
static SAMPLES: AtomicU64 = AtomicU64::new(0);
/// The most streaming reach the option gives.
pub const MOST_REACH: f32 = 2.0;
/// The streaming reach (f32 bits): 1 the title's own.
static REACH: AtomicU32 = AtomicU32::new(0x3f80_0000);
/// The room (bytes under the card's target) from which both options act whole,
/// and at which they no longer act.
const FULL_ROOM: i64 = 384 << 20;
const NO_ROOM: i64 = 128 << 20;
/// The most the share changes in a frame: gone in half a second at 60 frames
/// a second, whole again in ten, so a card near the limit does not have the
/// same textures dropped and loaded in turn.
const FADE_OUT: f32 = 1.0 / 30.0;
const FADE_IN: f32 = 1.0 / 600.0;
/// Frames between the log's lines while an option is on.
const REPORT_FRAMES: u64 = 900;
/// The share of both options the card has room for (f32 bits), 0 to 1.
static SHARE: AtomicU32 = AtomicU32::new(0x3f80_0000);
/// The camera's smoothed speed, m/s (f32 bits), for the log.
static SPEED_NOW: AtomicU32 = AtomicU32::new(0);
static SPEED: Mutex<Speed> = Mutex::new(Speed { last: None, speed: 0.0 });

/// The option: how many seconds ahead textures are asked for; 0 off.
pub fn ask(seconds: f32) {
    let seconds = if seconds.is_finite() { seconds.clamp(0.0, 4.0) } else { 0.0 };
    if ASKED.swap(seconds.to_bits(), Relaxed) != seconds.to_bits() {
        tracing::info!(seconds, "streaming lookahead");
    }
    if seconds == 0.0 {
        AHEAD.store(0, Relaxed);
    }
}

/// Whether the option is on (the camera is then sampled).
pub fn asked() -> bool {
    f32::from_bits(ASKED.load(Relaxed)) > 0.0
}

/// The camera's position in the world for the frame being drawn.
pub fn note_camera(position: [f32; 3]) {
    let seconds = f32::from_bits(ASKED.load(Relaxed));
    if seconds <= 0.0 || position.iter().any(|v| !v.is_finite()) {
        return;
    }
    static START: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();
    let now = START.get_or_init(Instant::now).elapsed().as_millis() as u64;
    let speed = SPEED.lock().unwrap_or_else(|e| e.into_inner()).step(position, now);
    SPEED_NOW.store(speed.to_bits(), Relaxed);
    AHEAD.store(ahead(speed, seconds).to_bits(), Relaxed);
    let n = SAMPLES.fetch_add(1, Relaxed);
    if n == 0 {
        tracing::info!("streaming lookahead: the camera is followed");
    }
}

/// The way ahead now, metres (0 standing or off).
pub fn ahead_now() -> f32 {
    // Off reads none, even if a camera sample that read the old setting
    // stored its way ahead after `ask(0)` cleared it.
    if !asked() {
        return 0.0;
    }
    f32::from_bits(AHEAD.load(Relaxed)) * share()
}

fn share() -> f32 {
    f32::from_bits(SHARE.load(Relaxed))
}

/// The card's room this frame: `room` bytes under its target (negative over
/// it, `None` without a usable budget, which changes nothing) at the streaming
/// pressure's `level`. Called once a frame (`crate::cardmem`).
pub(crate) fn note_room(frame: u64, level: u32, room: Option<i64>) {
    let reach = f32::from_bits(REACH.load(Relaxed));
    if !asked() && reach <= 1.0 {
        return;
    }
    if let Some(room) = room {
        SHARE.store(next_share(share(), level, room).to_bits(), Relaxed);
    }
    if frame.is_multiple_of(REPORT_FRAMES) {
        tracing::info!(
            share = share(),
            speed_m_s = f32::from_bits(SPEED_NOW.load(Relaxed)),
            ahead_m = ahead_now(),
            reach = reach_now(),
            room_mb = room.map(|r| r >> 20),
            level,
            "streaming lookahead: what the card has room for"
        );
    }
}

/// The share a frame later: towards what `room` allows, none under pressure.
fn next_share(now: f32, level: u32, room: i64) -> f32 {
    let asked = if level > 0 {
        0.0
    } else {
        ((room - NO_ROOM) as f32 / (FULL_ROOM - NO_ROOM) as f32).clamp(0.0, 1.0)
    };
    now + (asked - now).clamp(-FADE_OUT, FADE_IN)
}

/// The option: how many times further out streamed textures are asked for
/// their finer levels (1 the title's own, at most [`MOST_REACH`]).
pub fn set_reach(factor: f32) {
    let factor = if factor.is_finite() { factor.clamp(1.0, MOST_REACH) } else { 1.0 };
    if REACH.swap(factor.to_bits(), Relaxed) != factor.to_bits() {
        tracing::info!(factor, "streaming reach");
    }
}

/// The streaming reach now: read at every band the title picks.
pub fn reach_now() -> f32 {
    let reach = f32::from_bits(REACH.load(Relaxed));
    // Bit for bit the title's own at 1.
    if reach <= 1.0 { 1.0 } else { 1.0 + (reach - 1.0) * share() }
}

/// The squared distance `d2` as it reads with `reach`: divided by its
/// square. Unchanged (bit for bit) at 1, and for anything not above 1.
pub fn reached_d2(d2: f32, reach: f32) -> f32 {
    if !(reach > 1.0) || !reach.is_finite() {
        return d2;
    }
    d2 / (reach * reach)
}

/// The camera samples taken since the start.
pub fn samples() -> u64 {
    SAMPLES.load(Relaxed)
}

/// The way the camera goes at `speed` (m/s) in `seconds`, at most
/// [`MOST_AHEAD`]; none below a run.
pub fn ahead(speed: f32, seconds: f32) -> f32 {
    if !(speed >= LEAST_SPEED) || !(seconds > 0.0) {
        return 0.0;
    }
    (speed * seconds).min(MOST_AHEAD)
}

/// The squared distance `d2` the title picks a band by, as it is once the
/// camera has gone `ahead` metres nearer, at least 0. Unchanged (bit for
/// bit) with nothing ahead.
pub fn predicted_d2(d2: f32, ahead: f32) -> f32 {
    if !(ahead > 0.0) || !(d2 >= 0.0) {
        return d2;
    }
    let near = (d2.sqrt() - ahead).max(0.0);
    near * near
}

/// The camera's smoothed speed from its positions.
#[derive(Default)]
struct Speed {
    /// The last position and its time (ms).
    last: Option<([f32; 3], u64)>,
    /// Metres a second.
    speed: f32,
}

impl Speed {
    /// Takes a position at `now` (ms): the speed then.
    fn step(&mut self, position: [f32; 3], now: u64) -> f32 {
        let Some((last, at)) = self.last else {
            self.last = Some((position, now));
            return self.speed;
        };
        let dt = now.saturating_sub(at);
        if dt < LEAST_STEP_MS {
            return self.speed;
        }
        self.last = Some((position, now));
        let d = ((position[0] - last[0]).powi(2) + (position[1] - last[1]).powi(2) + (position[2] - last[2]).powi(2)).sqrt();
        let v = d / (dt as f32 / 1000.0);
        if dt > PAUSE_MS || !(v <= CUT_SPEED) {
            self.speed = 0.0;
            return 0.0;
        }
        self.speed += (v - self.speed) * SMOOTHING;
        self.speed
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn turned_off_it_reads_no_way_ahead_even_after_a_late_camera_sample() {
        ask(1.5);
        AHEAD.store(40.0_f32.to_bits(), Relaxed);
        ask(0.0);
        // A camera sample that read the old setting stores after the switch.
        AHEAD.store(40.0_f32.to_bits(), Relaxed);
        assert_eq!(ahead_now(), 0.0);
        ask(0.0);
    }

    #[test]
    fn off_or_standing_still_leaves_the_distance_as_it_is() {
        assert_eq!(predicted_d2(2500.0, 0.0).to_bits(), 2500.0f32.to_bits());
        assert_eq!(predicted_d2(0.0, 30.0), 0.0);
    }

    #[test]
    fn the_distance_shrinks_by_the_way_ahead_and_not_below_zero() {
        assert_eq!(predicted_d2(100.0 * 100.0, 40.0), 60.0 * 60.0);
        assert_eq!(predicted_d2(30.0 * 30.0, 40.0), 0.0);
        assert_eq!(predicted_d2(f32::NAN, 40.0).to_bits(), f32::NAN.to_bits());
    }

    #[test]
    fn speed_follows_the_camera_and_smooths_its_steps() {
        let mut s = Speed::default();
        assert_eq!(s.step([0.0, 0.0, 0.0], 0), 0.0, "a first sample has no speed");
        // 50 m/s for a second of 60 frames.
        let mut v = 0.0;
        for i in 1..=60u64 {
            v = s.step([50.0 * i as f32 / 60.0, 0.0, 0.0], i * 1000 / 60);
        }
        assert!((v - 50.0).abs() < 1.0, "{v}");
    }

    #[test]
    fn samples_too_close_in_time_are_skipped() {
        let mut s = Speed::default();
        s.step([0.0; 3], 0);
        s.step([1.0, 0.0, 0.0], 20);
        let before = s.speed;
        assert_eq!(s.step([5.0, 0.0, 0.0], 21), before);
    }

    #[test]
    fn a_camera_cut_or_a_pause_starts_again_from_standing() {
        let mut s = Speed::default();
        s.step([0.0; 3], 0);
        s.step([1.0, 0.0, 0.0], 20);
        assert!(s.speed > 0.0);
        // 1 km in a frame: a cut, not a drive.
        assert_eq!(s.step([1000.0, 0.0, 0.0], 36), 0.0);
        s.step([1001.0, 0.0, 0.0], 52);
        assert!(s.speed > 0.0);
        // Two seconds without a frame: a load or a pause.
        assert_eq!(s.step([1002.0, 0.0, 0.0], 2100), 0.0);
    }

    #[test]
    fn the_reach_divides_the_distance_and_one_leaves_it_bit_for_bit() {
        assert_eq!(reached_d2(2500.0, 1.0).to_bits(), 2500.0f32.to_bits());
        assert_eq!(reached_d2(100.0 * 100.0, 2.0), 50.0 * 50.0);
        assert_eq!(reached_d2(90.0 * 90.0, 1.5), 60.0 * 60.0);
        // Nothing below one, and nothing odd from a bad factor.
        assert_eq!(reached_d2(2500.0, 0.5).to_bits(), 2500.0f32.to_bits());
        assert_eq!(reached_d2(2500.0, f32::NAN).to_bits(), 2500.0f32.to_bits());
    }

    #[test]
    fn the_reach_option_is_kept_between_one_and_the_most() {
        set_reach(2.0);
        assert_eq!(reach_now(), 2.0);
        set_reach(50.0);
        assert_eq!(reach_now(), MOST_REACH);
        set_reach(f32::NAN);
        assert_eq!(reach_now(), 1.0);
        set_reach(1.0);
        assert_eq!(reach_now(), 1.0);
    }

    #[test]
    fn a_full_card_fades_the_options_out_quickly_and_back_slowly() {
        const MB: i64 = 1 << 20;
        let after = |mut share: f32, frames: u32, level, room| {
            for _ in 0..frames {
                share = next_share(share, level, room);
            }
            share
        };
        assert_eq!(after(1.0, 100, 0, 470 * MB), 1.0, "room enough: whole");
        assert!(after(1.0, 31, 0, 100 * MB) < 1e-5, "near the target: gone in half a second");
        assert!(after(1.0, 31, 0, -50 * MB) < 1e-5, "over it too");
        assert!(after(1.0, 31, 1, 2000 * MB) < 1e-5, "and under the streaming pressure, whatever the room");
        assert!(after(0.0, 60, 0, 470 * MB) < 0.11, "back slowly");
        assert!(after(0.0, 601, 0, 470 * MB) > 0.999);
        // Half the room, half the share, from either side.
        assert!((after(1.0, 700, 0, 256 * MB) - 0.5).abs() < 1e-3);
        assert!((after(0.0, 700, 0, 256 * MB) - 0.5).abs() < 1e-3);
    }

    #[test]
    fn the_way_ahead_is_speed_times_time_and_capped() {
        assert_eq!(ahead(0.0, 1.5), 0.0);
        assert_eq!(ahead(50.0, 1.5), 75.0);
        assert_eq!(ahead(50.0, 0.0), 0.0);
        assert_eq!(ahead(500.0, 2.0), MOST_AHEAD);
        // Walking pace asks for nothing more.
        assert_eq!(ahead(2.0, 1.5), 0.0);
    }
}
