# Engine on VODKA 0.8.1 (branch `engine-0.8.1`)

What is in this branch, and what is not proven.

## Base

The engine source is VODKA 0.8.1. Upstream could not be reached from where this
was prepared, so the copy comes from the first commit of
[20ktoolie/20kVI](https://github.com/20ktoolie/20kVI), which says it imports
0.8.1. A coarse scan against 0.7.7 found no network code or unusual
dependencies (see `COMPARE-PENGVIN.md`). It is not a full audit.

## Our changes, carried over

| Change | State in 0.8.1 |
|---|---|
| Wait 30 frames, not 8, before thinning textures on a spike (`RAISE_FRAMES`) | applied |
| Five in-world pipeline workers on a 12-thread CPU; ten workers on a 32 GiB PC | applied (merged cleanly) |
| Lift delay 240 frames, bounce 160, "card clear below target" rule | **not carried over.** 0.8.1 rewrote this logic (`cardmem/observed.rs`, a different `Sample`), and already lowers the lift delay to 150 itself. |
| PGO flush path (`pgo-flush` feature) | merged |

## New, off by default

Both are plain environment variables, set in the launcher's Advanced, Extra box
(one `KEY=VALUE` per line). Unset means nothing changes. They are listed in
`RUNTIME_ONLY` in the pipeline manifest, so switching them does not rebuild
pipelines.

| Variable | What it does | Cost / risk |
|---|---|---|
| `LARP_FAST_CPU_JOBS=1` | Four hot game functions run as AVX2 versions. Only for the exact game build `b99f876b...`; each site's bytes are checked before it is written, otherwise the game's own function stays. | Untested in play, here or by its author. A wrong replacement could crash or corrupt the game state. |
| `LARP_STREAM_LOOKAHEAD=1.5` | Textures are asked for as if the camera were 1.5 s further along its way. | More card memory and CPU while moving. Untested. |
| `LARP_STREAM_REACH=1.5` (1 to 2) | Finer texture levels are asked for from further out, also standing. | The same. On a 10 GB card this may bring the memory pressure back. |

Credit: PengVIn (GPL-3.0), ported by 20ktoolie in 20kVI (GPL-3.0). Code is
copied with the notices kept; see `NOTICE.md`.

Left out on purpose: sun shadows, colour filter, tree LOD, draw scale up to
300 %, load boost, read-ahead, victory.exe. Those are not what we were testing.

## Not measured

Nothing here was run on a PC. CI compiles and runs the unit tests only. Before
anyone changes a default, compare it against build 38 as in
`docs/development/performance.md`, with matched scenes and visual checks.

## What CI did (2026-12-24)

- Unit tests for the card memory, pipeline manifest, lookahead, hook table, and the new job and band
  tests: passed. Four warm-start worker tests from 0.8.1 assumed eight workers on a 32 GiB PC; they
  were changed to follow our ten.
- Full build (fat LTO): passed. Pre-release **build 44** bundles it.
- The replacement shaders are compiled in CI with the Windows SDK's dxc from the same source, because
  the loader reads them from beside `vodka.exe` and 0.8.1 changed them. Their combined fingerprint
  does **not** equal the one the official launcher pins (compiler version differences are the likely
  cause; not checked). Whether the game renders correctly with them is untested.
