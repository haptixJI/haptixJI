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

Each has a box in the launcher (Advanced, Speed experiments) and is an environment
variable underneath. Unset means nothing changes. They are listed in
`RUNTIME_ONLY` in the pipeline manifest, so switching them does not rebuild
pipelines.

| Variable | What it does | Cost / risk |
|---|---|---|
| `LARP_FAST_CPU_JOBS=1` | Four hot game functions run as AVX2 versions. Only for the exact game build `b99f876b...`; each site's bytes are checked before it is written, otherwise the game's own function stays. | Untested in play, here or by its author. A wrong replacement could crash or corrupt the game state. |
| `LARP_STREAM_LOOKAHEAD=1.5` | Textures are asked for as if the camera were 1.5 s further along its way. | More card memory and CPU while moving. Untested. |
| `LARP_LOAD_BOOST=1` | More threads unpack data while the game loads (six more on 6 cores / 12 threads). Loading means no game tick for 250 ms. | Off if `LARP_DSTORAGE_WORKERS` is set or the tick hook is missing. Untested in play. |
| `LARP_STREAM_REACH=1.5` (1 to 2) | Finer texture levels are asked for from further out, also standing. | The same. On a 10 GB card this may bring the memory pressure back. |

### Our own: self-tuning (`LARP_THIN_TUNE=1`, off by default)

Written here, not ported. In a recorded run on a 6-core CPU with twelve threads
(engine 0.7.7), a stutter took a median 75 ms, and 35 ms of that was the frame's
submission waiting for the threads that translate the draw lists. The engine
fixes their count at half the CPU's threads, six there. The tuner compares six
with four, with eight, and with the game's own threads doing the work, in
one-second turns of like load, and keeps what is at least 3 % better in most
pairs. If nothing is, it keeps six. A trial takes about 40 seconds of play and
repeats after four minutes. The log lists every option's frame time
(`deferred lists (tune)`), so one run measures the PC.

It also tries `LARP_THIN_BOOST=2` (a box of its own, off by default): the thread
a submission waits for runs at the highest normal priority class step instead of
one below it. On a CPU of twelve threads or fewer the engine lets the game's own
threads go up to that same lower step, so a frame could wait for a translator
that is itself waiting for a core. Every 300 frames the log also says how long
submissions waited a frame, asleep or translating themselves.

Not known: whether any option beats six. A result of "six stays" is possible.

### What we changed in the ported code

- **Lookahead and reach step aside for a full card.** They act whole with 384 MB
  or more under the card's target, not at all with 128 MB or less or under any
  streaming pressure, fading out in half a second and back in ten. Reason: a
  recorded run on a 10 GB card sat about 470 MB under its target, so the options
  as written could fill the card, have the same textures thinned, and load them
  twice. The log says every 900 frames what share is in effect, with the camera
  speed, which also shows whether the game's distances are metres.
- **Load boost helpers stay off the workers' lock during play.** As written they
  slept on the shared condition, which every submission wakes. Now they only
  sleep and look every 100 ms.

Credit: PengVIn (GPL-3.0), ported by 20ktoolie in 20kVI (GPL-3.0). Code is
copied with the notices kept; see `NOTICE.md`.

Left out on purpose: sun shadows, colour filter, tree LOD, draw scale up to
300 %, read-ahead, victory.exe. The picture options cost card or CPU time we do
not have. Read-ahead prefetches compressed data; its gain on an SSD with a filled
decoded-data store is likely small.

## First run on a PC (2026-12-24, build 44: 0.8.1 with every switch off)

One PC only: 6 cores with twelve threads, RTX 3080 10 GB. It started, compiled its pipelines in under 90 seconds,
loaded a save and ran about 70 seconds in the city until it was closed. 24 to 27 rendered frames a second at
8,000 to 9,300 draws. The wait for list translation was a median 29 of 80 ms in a stutter. Not a matched comparison
with 0.7.7, and the picture was not checked.

## Not measured

The switches above were not run on a PC. CI compiles and runs the unit tests only. Before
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
