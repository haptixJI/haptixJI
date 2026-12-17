# FPS and VRAM notes (NVIDIA focus)

Written from reading the engine source (this repo is based on VODKA, GPL-3.0-or-later; see `NOTICE.md`).
**Nothing here has been measured on a real PC yet.** Treat every item as a lead to test, not a fact.
Line numbers are from the import commit and will drift.

## How to measure first

1. In the launcher, tick **Profile run** (add **Detailed** for the wait breakdown), play about 2 minutes in the city, quit.
2. The report is `profile-log.txt` in the launcher's data folder (path shown in the status line).
3. In game, F9/F10 shows a live `Limiter:` line: capped, GPU-bound, CPU-bound, VRAM/RAM-constrained, or waiting on shader compile.
4. The README benchmark (RTX 3070 8 GB, 1080p DLSS Quality, RT on) says the city is **GPU-bound** (about 30-33 fps median, CPU frame prep only 3-4 ms). So start with GPU-side items.

## Ranked FPS leads

| # | Lead | Where | Confidence | Safe first test |
|---|------|-------|------------|-----------------|
| 1 | GPU time the layer adds: global ALL->COPY barriers around owned copies, depth<->colour-twin copies, compare/copy-back passes | `barriers.rs` `Wait::global` (~1357), `list.rs` `copy_owned` (~1255, ~1281), `host.rs` `twin_copy` (~13320) | Medium that it exists, size unknown | `VODKA_SCOPED_BARRIERS=1` (experimental, off by default); compare the `LARP_CARD_TIMES` GPU stretches |
| 2 | Hardware ray tracing cost | `rt.rs`; TLAS-only fast-trace (`fast_trace_flags` ~4010) | High that RT is expensive; changing it alters stability or look | `LARP_RT=off` only to measure the cost, not to play |
| 3 | CPU waits during submission ("settles") | `host.rs` submit (~11440-12084), `late_line` (~7531) | Medium | `LARP_LOG=debug` shows the reasons; `LARP_SUBMIT_AHEAD=1` is opt-in and untested here |
| 4 | The title's own fork-join render structure | `list/thin.rs` | Medium | In-game `draw_scale`, `crowd_density`, `traffic_density` lower CPU load |
| 5 | Pipeline compile stutter | `pipeline/make.rs` (~2849 worker count) | High for hitches, not average fps | Use **Full** shader preparation, not Lazy |
| 6 | CPU texture detiling while streaming | `texevents.rs` (~1245, ~4050) | High, but load/pop-in only | none needed |

Practical fps lever above all of this: DLSS frame generation.

## Corrections to earlier claims

- The submit lock is held while preparing, not across every GPU wait. Waits are conditional.
- The "LDS barrier" cost was overstated: redundant ones are already elided.
- The 1.5 ms spin tail at the end of frame pacing is not an fps limiter.
- `VODKA_SCOPED_BARRIERS` covers copy waits and one twin-wait path, not all buffer copies.
- Early lists overweighted CPU; at 1080p the city is GPU-bound.

## VRAM

The engine already manages a card budget (`cardmem.rs`) and gives things up in this order: caches, then placeable copies (moved to PC memory), then streamed textures and geometry. Items that must stay resident are never given up. Over budget it does not refuse: it spills to system RAM and frames can take seconds.

Already automatic on cards under 10 GiB: streaming budget set to a third of the card budget (`pager.rs` `auto_category_target`), smaller texture heap blocks (`texheap.rs`), shared alias pool (`cardmem.rs` `share_pool`), Super Resolution released while Ray Reconstruction runs (`dlss.rs`).

### Levers that keep quality (or nearly)
- Turn off optional features you do not need. Launcher estimate (GB, from `launcher/src/budget.ts`): Frame Warp +0.25; frame generation +0.45 / +0.60 / +0.75 for 2x/3x/4x; DLSS Quality +0.15, Ultra Quality +0.30, Native +0.45. These do not soften the base image.
- `LARP_KEPT_MIPS_MB=128`: shrinks the kept-mips cache (default about target/24, clamped 128-512 MB). Costs re-streaming, not image quality. Saves at most a few hundred MB.
- Close other programs using VRAM (browsers, overlays). Often the biggest free win on 8 GB.
- Stream/card budget (`--stream-budget`, `--card-budget`): the engine thins far texture bands first and near ones last, so the cost is distant pop-in, not near detail. Already automatic on <10 GiB, so only worth lowering if you still see stalls.

### Levers that cost visible quality
- Ray Reconstruction (+0.9) and Neural Rendering (+0.8): they change the ray-traced look.
- `texture_detail` down: about 3/4 off the nearest textures' memory per step.
- Lower output resolution.

### Not recommended
- Lowering `LARP_RT_POSITIONS_MB`: the 512 MB pool is reserved address space mapped only as used, so lowering it saves little and risks ray tracing failing to start.
- Raising budgets above the card: the system spills to RAM and hitches badly.

### Ideas for a code change (not done)
- A launcher "Low VRAM" preset that sets the safe items above and shows the estimated VRAM live.
- Log the per-pool VRAM line during a Profile run so the real biggest pool is known before cutting anything.

## NVIDIA setup
`vodka.exe nvprofile` raises the driver's shader heap; without it 8 GB cards can hit device resets (0x887A0005). The launcher has an **NVIDIA driver setup** button. Exit codes: 0 set, 1 failed, 2 needs administrator, 3 not applicable.

## Candidate changes for the next session
`LARP_SUBMIT_AHEAD` default, scoped barriers default, in-world pipeline worker cap, low-VRAM preset. Each should be a small separate commit so it can be reverted.

## Launcher-level changes added in 3.0 (green build)
- **10 GiB gap:** the engine only lowers texture streaming automatically for cards under 10 GiB, so a 10 GB RTX 3080 gets no limit. The launcher now suggests `--stream-budget` (about a third of usable memory, capped at 3000 MB) for 9.5-12.5 GB NVIDIA cards.
- **Speed experiments (all off by default, Advanced page):** `LARP_SUBMIT_AHEAD`, `VODKA_SCOPED_BARRIERS`, `LARP_ADAPTIVE_MIP_LIMITS`, `LARP_DSTORAGE_PRIORITY=match`, `LARP_KEPT_MIPS_MB=128`. Test one at a time with Profile run.
- **Windows high-performance GPU setting** for PCs with two GPUs.
- Untested on a real Windows PC. The VRAM bar under-reports for 4x frame generation, so rely on Profile run numbers.

## Real run on a 10 GB RTX 3080 (2026-12-17, launcher build 27)
Series X, 1440p output, DLSS Ultra Quality, 4x frame generation, no streaming limit. About 20 minutes from the opening cutscenes into the open world:
- Video memory held: 1.7 GB at the menu, 7.0-8.5 GB in play, **8,484 MB at most of an 8.8 GB budget (96%)**, 35 MB of headroom at the closest point. No out-of-memory crash.
- The engine thinned far textures **8 times** (the first at about 7 minutes in) to stay inside its budget, each for about 15 seconds. That is the blocky look: it is designed behaviour under memory pressure, not a bug.
- Memory did not climb steadily. It swung with the scene. The lowest points rose from 6.7 to 7.6 GB, mostly Geometry (+0.5 GB) and RayTracing (+0.2 GB), but that run also moved from cutscenes into the open world, so it cannot separate a leak from the world loading in. A controlled test (return to the same place) is still needed.
- The launcher's model was 1.2 GB too low in both runs checked (4K DLSS Performance, no frame generation: 6.8 modelled vs 8.0 held; 1440p Ultra Quality, 4x: 7.25 vs 8.48). It now adds a 1.2 GB "open-world peaks" part.
- Frame rate in the city was about 20-30 fps at about 9,600 draws per frame, with many 65-240 ms hitches.
