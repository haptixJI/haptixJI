//! `LARP_THIN_TUNE=1` (haptixJI, off when unset): how many threads of ours
//! translate the lists written down, found by trying while the title runs.
//!
//! Why: the count is fixed at half the processor's threads, six on a 6-core
//! CPU with twelve. In a recorded run on such a CPU, the submission's wait for
//! the translation (`thin_wait_ms`) was half of a typical long frame, and
//! frames came long and short in turn, the pattern [`super::adapt`] describes
//! where our threads compete with the title's for full cores. More threads
//! could shorten that wait or lengthen it. Only that PC's own frames can say.
//!
//! How: as [`super::adapt`] (its windows, score and pairs of like load), but
//! between several [`Arm`]s: the first is what the engine does untuned, each
//! other is compared with it in [`PAIRS`] pairs of windows, side by side in
//! time. Every second pair runs in the other order, so a load that rises or
//! falls through the trial favours neither. The best arm that wins by
//! [`MARGIN`] in most of its pairs is kept for [`HOLD`]; with none, the first
//! stays. Pairs the title's load made unlike, and menus, are tried again.
//! Every result is logged with its frame times, so a run is a measurement too.

use super::adapt::{FEW_DRAWS, LIKE_DRAWS, SETTLE, WINDOW, Window};
use std::time::{Duration, Instant};

/// Pairs of windows for each arm in a trial.
pub(super) const PAIRS: usize = 6;
/// Pairs tried for an arm at most, those of unlike load included.
const MOST_TRIED: usize = 12;
/// Usable pairs an arm needs to be judged.
const LEAST_PAIRS: usize = 4;
/// The share by which an arm must score better to count as winning a pair, and
/// over all.
const MARGIN: f64 = 0.03;
/// How long the choice is kept before the next trial.
pub(super) const HOLD: Duration = Duration::from_secs(240);

/// One way to translate.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Arm {
    /// Threads of ours at work at most.
    pub(super) workers: usize,
    /// Whether they translate, or the title's own threads do.
    pub(super) defer: bool,
    /// Whether those a submission waits for run above the title's own threads
    /// (`super::boost_level`).
    pub(super) first: bool,
}

/// The arms for a processor whose count untuned is `usual`: that first, two
/// fewer, two more, the title's own threads, and `first` the other way.
pub(super) fn arms(usual: usize, most: usize, first: bool) -> Vec<Arm> {
    let mut arms = vec![Arm { workers: usual, defer: true, first }];
    for workers in [usual.saturating_sub(2).max(2), (usual + 2).min(most)] {
        let arm = Arm { workers, defer: true, first };
        if !arms.contains(&arm) {
            arms.push(arm);
        }
    }
    arms.push(Arm { workers: usual, defer: false, first });
    arms.push(Arm { workers: usual, defer: true, first: !first });
    arms
}

/// What a trial found of one arm against the first.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(super) struct Found {
    pub(super) arm: Arm,
    pub(super) pairs: usize,
    pub(super) wins: usize,
    /// Median over the pairs of its score over the first's (below 1: better).
    pub(super) ratio: f64,
    /// Mean frame time over the usable pairs, ms: the first's and its own.
    pub(super) usual_ms: f64,
    pub(super) arm_ms: f64,
}

impl Found {
    fn of(arm: Arm, pairs: &[(Window, Window)]) -> Self {
        let mut ratios: Vec<f64> = pairs.iter().filter_map(|(usual, own)| ratio(usual, own)).collect();
        let wins = ratios.iter().filter(|&&r| r < 1.0 - MARGIN).count();
        ratios.sort_by(f64::total_cmp);
        let n = ratios.len();
        let ratio = match n {
            0 => 1.0,
            _ if n % 2 == 1 => ratios[n / 2],
            _ => (ratios[n / 2 - 1] + ratios[n / 2]) / 2.0,
        };
        let mean = |of: fn(&(Window, Window)) -> &Window| {
            pairs.iter().map(|p| of(p).mean_ms()).sum::<f64>() / pairs.len().max(1) as f64
        };
        Found { arm, pairs: n, wins, ratio, usual_ms: mean(|p| &p.0), arm_ms: mean(|p| &p.1) }
    }

    fn better(&self) -> bool {
        self.pairs >= LEAST_PAIRS && self.wins * 2 > self.pairs && self.ratio < 1.0 - MARGIN
    }
}

/// The score of `own` over that of `usual`, if the two can be compared.
fn ratio(usual: &Window, own: &Window) -> Option<f64> {
    let (a, b) = (usual.score()?, own.score()?);
    let (da, db) = (usual.draws(), own.draws());
    ((da - db).abs() <= LIKE_DRAWS * da.max(db)).then_some(b / a)
}

/// The end of a trial.
#[derive(Clone, Debug, PartialEq)]
pub(super) struct Report {
    pub(super) found: Vec<Found>,
    pub(super) chosen: Arm,
}

#[derive(Debug)]
struct Trial {
    /// The arm compared with the first, its usable pairs, and the pairs tried.
    arm: usize,
    pairs: Vec<(Window, Window)>,
    tried: usize,
    /// The first window of the pair under way once it is done, and the window
    /// now running with its start.
    done: Option<Window>,
    window: Window,
    since: Instant,
    found: Vec<Found>,
}

impl Trial {
    fn new(now: Instant) -> Self {
        Trial {
            arm: 1,
            pairs: Vec::new(),
            tried: 0,
            done: None,
            window: Window::default(),
            since: now,
            found: Vec::new(),
        }
    }

    /// The arm of the window now running: the first arm leads the even pairs.
    fn running(&self) -> usize {
        if self.tried.is_multiple_of(2) == self.done.is_none() { 0 } else { self.arm }
    }
}

#[derive(Debug)]
enum Phase {
    Trying(Trial),
    Keeping { until: Instant },
}

/// Told of each presented frame, says how to translate.
#[derive(Debug)]
pub(super) struct Tune {
    arms: Vec<Arm>,
    chosen: usize,
    phase: Phase,
    last: Option<Instant>,
    drawn: Option<u64>,
}

impl Tune {
    pub(super) fn new(now: Instant, arms: Vec<Arm>) -> Self {
        debug_assert!(!arms.is_empty());
        Tune { arms, chosen: 0, phase: Phase::Trying(Trial::new(now)), last: None, drawn: None }
    }

    /// How to translate now.
    pub(super) fn arm(&self) -> Arm {
        match &self.phase {
            Phase::Trying(t) if t.arm < self.arms.len() => self.arms[t.running()],
            _ => self.arms[self.chosen],
        }
    }

    /// A frame presented at `now`, with `drawn` draws counted so far. A report
    /// when a trial ends.
    pub(super) fn frame(&mut self, now: Instant, drawn: u64) -> Option<Report> {
        let last = self.last.replace(now);
        let draws = self.drawn.replace(drawn).map(|d| drawn.saturating_sub(d) as f64);
        let trial = match &mut self.phase {
            Phase::Keeping { until } => {
                if now >= *until {
                    self.phase = Phase::Trying(Trial::new(now));
                }
                return None;
            }
            Phase::Trying(trial) => trial,
        };
        if trial.arm >= self.arms.len() {
            return None;
        }
        let into = now.saturating_duration_since(trial.since);
        if let (Some(last), Some(draws)) = (last, draws)
            && last.saturating_duration_since(trial.since) >= SETTLE
            && last <= now
            && into <= WINDOW
        {
            trial.window.add(now.saturating_duration_since(last).as_secs_f64() * 1000.0, draws);
        }
        if into < WINDOW {
            return None;
        }
        let window = std::mem::take(&mut trial.window);
        trial.since = now;
        // A menu, a load or a stall says nothing: the pair begins again, and
        // is not counted as tried.
        if window.draws() < FEW_DRAWS || window.score().is_none() {
            trial.done = None;
            return None;
        }
        let Some(first) = trial.done.take() else {
            trial.done = Some(window);
            return None;
        };
        let pair = if trial.tried.is_multiple_of(2) { (first, window) } else { (window, first) };
        trial.tried += 1;
        if ratio(&pair.0, &pair.1).is_some() {
            trial.pairs.push(pair);
        }
        if trial.pairs.len() < PAIRS && trial.tried < MOST_TRIED {
            return None;
        }
        trial.found.push(Found::of(self.arms[trial.arm], &std::mem::take(&mut trial.pairs)));
        trial.tried = 0;
        trial.arm += 1;
        if trial.arm < self.arms.len() {
            return None;
        }
        let found = std::mem::take(&mut trial.found);
        self.chosen = found
            .iter()
            .enumerate()
            .filter(|(_, f)| f.better())
            .min_by(|(_, a), (_, b)| a.ratio.total_cmp(&b.ratio))
            .map_or(0, |(i, _)| i + 1);
        self.phase = Phase::Keeping { until: now + HOLD };
        Some(Report { found, chosen: self.arms[self.chosen] })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const SIX: Arm = Arm { workers: 6, defer: true, first: false };
    const FOUR: Arm = Arm { workers: 4, ..SIX };
    const EIGHT: Arm = Arm { workers: 8, ..SIX };
    const TITLE: Arm = Arm { defer: false, ..SIX };
    const FIRST: Arm = Arm { first: true, ..SIX };

    /// Plays `secs` seconds of frames as `frame` gives them (ms, draws) for
    /// the arm in effect and the second since the start.
    fn play(t: &mut Tune, at: &mut Instant, drawn: &mut u64, secs: f64, frame: impl Fn(Arm, f64) -> (f64, u64)) -> Vec<Report> {
        let start = *at;
        let mut out = Vec::new();
        while at.duration_since(start).as_secs_f64() < secs {
            let (ms, draws) = frame(t.arm(), at.duration_since(start).as_secs_f64());
            *at += Duration::from_secs_f64(ms / 1000.0);
            *drawn += draws;
            out.extend(t.frame(*at, *drawn));
        }
        out
    }

    fn tune() -> (Tune, Instant, u64) {
        let at = Instant::now();
        (Tune::new(at, arms(6, 32, false)), at, 0)
    }

    #[test]
    fn the_arms_are_the_usual_two_fewer_two_more_and_the_titles_threads() {
        assert_eq!(arms(6, 32, false), [SIX, FOUR, EIGHT, TITLE, FIRST]);
        // Asked for by hand, running first is the untuned way.
        assert_eq!((arms(6, 32, true)[0], arms(6, 32, true)[4]), (FIRST, SIX));
        // A small pool has no fewer to try, and none goes past the most.
        assert_eq!(arms(2, 32, false).iter().map(|a| a.workers).collect::<Vec<_>>(), [2, 4, 2, 2]);
        assert_eq!(arms(8, 8, false).iter().map(|a| a.workers).collect::<Vec<_>>(), [8, 6, 8, 8]);
    }

    #[test]
    fn the_fastest_arm_is_kept_and_the_untuned_one_runs_first() {
        let (mut t, mut at, mut drawn) = tune();
        assert_eq!(t.arm(), SIX);
        let r = play(&mut t, &mut at, &mut drawn, 75.0, |arm, _| {
            (if arm == EIGHT { 34.0 } else if arm == FOUR { 45.0 } else if arm == TITLE { 38.0 } else { 41.0 }, 8000)
        });
        assert_eq!(r.len(), 1, "{r:?}");
        assert_eq!(r[0].chosen, EIGHT);
        assert_eq!(r[0].found.len(), 4);
        assert!(r[0].found.iter().all(|f| f.pairs == PAIRS && (f.usual_ms - 41.0).abs() < 0.5), "{r:?}");
        assert_eq!(t.arm(), EIGHT);
    }

    #[test]
    fn with_nothing_clearly_better_the_untuned_arm_stays() {
        let (mut t, mut at, mut drawn) = tune();
        // Two percent better is inside the margin.
        let r = play(&mut t, &mut at, &mut drawn, 75.0, |arm, _| (if arm == EIGHT { 40.2 } else { 41.0 }, 8000));
        assert_eq!(r[0].chosen, SIX, "{r:?}");
        assert_eq!(t.arm(), SIX);
    }

    #[test]
    fn a_shorter_mean_with_uneven_frames_loses() {
        let (mut t, mut at, mut drawn) = tune();
        let r = play(&mut t, &mut at, &mut drawn, 100.0, |arm, s| {
            let long = ((s * 1000.0) as u64 / 40).is_multiple_of(2);
            (if arm == EIGHT { if long { 60.0 } else { 18.0 } } else { 41.0 }, 8000)
        });
        assert_eq!(r[0].chosen, SIX, "{r:?}");
    }

    #[test]
    fn a_load_that_rises_through_the_trial_favours_no_arm() {
        let (mut t, mut at, mut drawn) = tune();
        // Every arm the same; frames 40% longer by the end.
        let r = play(&mut t, &mut at, &mut drawn, 75.0, |_, s| (36.0 + s * 0.25, 7000 + (s * 40.0) as u64));
        assert_eq!(r[0].chosen, SIX, "{r:?}");
        assert!(r[0].found.iter().all(|f| (f.ratio - 1.0).abs() < 0.02), "{r:?}");
    }

    #[test]
    fn menus_are_waited_out_and_do_not_use_up_the_trial() {
        let (mut t, mut at, mut drawn) = tune();
        let menu = play(&mut t, &mut at, &mut drawn, 90.0, |_, _| (16.7, 16));
        assert!(menu.is_empty(), "{menu:?}");
        let r = play(&mut t, &mut at, &mut drawn, 75.0, |arm, _| (if arm == FOUR { 30.0 } else { 41.0 }, 8000));
        assert_eq!(r[0].chosen, FOUR, "{r:?}");
    }

    #[test]
    fn unlike_pairs_are_tried_again_and_too_few_decide_nothing() {
        let (mut t, mut at, mut drawn) = tune();
        // The load doubles and halves every second: hardly a pair compares.
        let r = play(&mut t, &mut at, &mut drawn, 130.0, |arm, s| {
            let heavy = (s as u64).is_multiple_of(2);
            (if arm == EIGHT { 20.0 } else { 41.0 }, if heavy { 12_000 } else { 4000 })
        });
        assert_eq!(r.len(), 1, "{r:?}");
        for f in &r[0].found {
            assert!(f.pairs >= LEAST_PAIRS || r[0].chosen != f.arm, "{r:?}");
        }
    }

    #[test]
    fn the_choice_is_held_then_tried_again() {
        let (mut t, mut at, mut drawn) = tune();
        let fast_eight = |arm: Arm, _| (if arm == EIGHT { 34.0 } else { 41.0 }, 8000);
        assert_eq!(play(&mut t, &mut at, &mut drawn, 75.0, fast_eight).len(), 1);
        // Later the load changes and four is best: found at the next trial.
        let r = play(&mut t, &mut at, &mut drawn, HOLD.as_secs_f64() + 75.0, |arm, _| (if arm == FOUR { 30.0 } else { 41.0 }, 8000));
        assert_eq!(r.len(), 1, "{r:?}");
        assert_eq!(t.arm(), FOUR);
    }
}
