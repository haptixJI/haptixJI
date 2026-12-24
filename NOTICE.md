# Notice

This repository is a copy of **VODKA** by **skuza**
(<https://github.com/skuza-oss/vodka>), taken from commit `6a4f304` (release v0.7.7) on the
`main` branch, and is maintained here by **haptixJI** with further changes.

- VODKA is licensed under **GPL-3.0-or-later**. This repository keeps the
  original `LICENSE` file, and changes made here are released under the same
  license.
- The original copyright notices in the source files and the credits section
  of `README.md` are kept as they are. They name the upstream projects whose
  work VODKA builds on.
- This repository is independent. It is not affiliated with, or endorsed by,
  the original author or the upstream projects.
- This repository contains no game files, game code or game assets. A copy of
  the game must be supplied by the user, as described in `README.md`.

- The branch `engine-0.8.1` carries opt-in features that come from
  **PengVIn** through **20ktoolie/20kVI** (<https://github.com/20ktoolie/20kVI>,
  GPL-3.0): the fast CPU jobs (`apps/larp/src/native_jobs.rs`), the load boost
  (`crates/larp-hle/src/modules/dstorage.rs`), and the streaming lookahead and
  reach (`crates/larp-gpu/src/lookahead.rs`), the last two changed here. The engine source
  of that branch is the copy 20kVI imports as VODKA 0.8.1.

Anyone who distributes a build of this code must also make the matching
source available under the same license, as the GPL requires.
