# PengVIn and 20kVI compared with ours (2026-12-24)

## What was read, and what was not

- **PengVIn itself** is a Linux-only compatibility layer for the same kind of game, written in Rust on Vulkan, GPL-3.0.
  Its GitHub page no longer exists, and its home is now another code host. Its own source was **not read**:
  nothing in this workspace reaches that host, and unofficial mirrors of a removed repository were not used.
  Everything said about PengVIn below comes from other projects' notes about it and from news pages.
- **20kVI** (`github.com/20ktoolie/20kVI`, GPL-3.0) was read. It is VODKA 0.8.1 with parts of PengVIn ported to
  Windows. Its first commit says it imports VODKA 0.8.1 as the base ("Import Vodka 0.8.1 as base"). The next 36
  commits, all from 2026-12-19, add about 5,000 lines in 33 files (without docs and lock files). Its own roadmap lists every one of
  them as **not tested in the game**.
- **Ours** is VODKA 0.7.7 plus our changes (two engine files, CI, the launcher, docs).

## Why PengVIn is said to be faster, and why that does not carry over

20kVI's notes (`docs/combined/performance.md`, written from reading both code bases, not measured) put most of
PengVIn's lead on a patched AMD graphics driver (Mesa, 13,000+ lines) that runs the console's shader code almost as
it is. NVIDIA has no such path, and PengVIn's Vulkan code is for Linux and AMD. This was not checked against
PengVIn's source. A news page of 2026-12-13 says DLSS is not available in its branch.

## What 20kVI has that ours does not

| Feature (setting) | What it does | Fits our case | Carried over to |
| --- | --- | --- | --- |
| VODKA 0.8.1 base | about 20,000 lines added and 6,700 removed in `larp-gpu` since 0.7.7, in the command-list, draw, memory and streaming files | CPU limit, memory build-up, stale textures | whole base |
| Fast CPU jobs (`fast_cpu_jobs`) | AVX2 versions of four of the game's busiest CPU functions, patched in only if the game's bytes match | the CPU limit | table has our game build |
| Streaming lookahead and reach (`stream_lookahead`, `stream_reach`) | asks for finer texture levels earlier (by speed, or by distance) | road and car pop-in | the hook it uses exists in ours |
| Load boost (`load_boost`) | more unpack threads while the game loads | load times only | none in play (it stops once the game runs) |
| Read-ahead (`read_ahead`) | reads queued data into the Windows file cache early | cold cache, slow disk | small on a fast disk with a warm cache, by its own notes |
| Draw distance up to 300 percent, tree distance, sun shadows high, underwater glass, colour filter | quality | not the CPU limit, they cost more | not needed |

The hook table of 20kVI holds one game build, `b99f876b...` (Series X 1.0.2.1). That is the build in our log, so
these patches would apply to it.

## What 0.8.1 does with our two engine changes

Upstream 0.8.1 kept the old values (`RAISE_FRAMES` 8, `LOWER_FRAMES` 150, `BOUNCE_FRAMES` 300, in-world pipeline
workers `logical / 3` capped at 3) and has no `CLEAR_BELOW_TARGET`. Our changes would have to be applied again on
top of it. They are small (`cardmem.rs`, `pipeline/make.rs`).

## Trust check of the 0.8.1 import (coarse, not an audit)

Compared with our 0.7.7 tree: new crates are only font and JSON libraries (`ab_glyph`, `ttf-parser`, `serde`,
`serde_json`, `itoa`, `owned_ttf_parser`, `zmij`) and the new `larp-overlay` crate. No network crates, no web
addresses, no git dependencies, no change to the root `Cargo.toml` or `.cargo/config.toml`. 20kVI's own additions
have no network or injection code (a small `victory.exe` wrapper starts `vodka.exe` beside it). The import could
not be compared with upstream, because upstream's repository cannot be reached from here or from our builds.

## Not measured

Nothing here was run on a PC. The size of any gain from 0.8.1 or from the ported features is unknown. A fair test
follows `docs/development/performance.md`: same save, same route, same settings, official exe, our current exe and
the candidate, with matched frames.
