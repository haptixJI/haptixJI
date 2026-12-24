# PGO training for our own engine build

PGO (profile-guided optimisation) lets the compiler see which parts of the code run most in the real game, and
then lays the code out and inlines it for that. The official VODKA release is built this way. Our own engine build
(`build-engine.yml`, mode `build`) is not, so it may be a few percent slower on the CPU than the official one. How
many percent for our build has not been measured: upstream's 0.3.0 notes report about +4 fps median for fat LTO
plus PGO together against thin LTO without PGO, on another PC (`CHANGELOG.md`), and ours already has fat LTO.

This needs one training session on the PC that has the game. Nothing here changes the default build.

**Shorter for 0.8.1:** its first launch compiled everything in under 90 seconds on the PC this is for, so one launch is
enough there: play ten minutes, quit, zip. Skip the separate warm-up run in step 2.

## 1. Build the training exe (the compile took about 12 minutes in CI)

1. GitHub, **Actions**, **Build engine**, **Run workflow**, branch `experiments`, mode `pgo-instrument`.
2. When it is green, open the run and copy the long number at the end of its web address (the run id).
3. **Actions**, **Build launcher**, **Run workflow**, same branch, paste the run id into `engine_run`.
4. The result is a pre-release called "... PGO TRAINING engine, slower, not for everyday play". It is never offered by
   the launcher's "Update available" button.

The training exe is slower than a normal one because it counts what runs. It writes its counts to
`%LOCALAPPDATA%\larp\cache\pgo` (inside the cache folder set in the launcher, under `pgo`), one file per run, about
every 30 seconds. The run log says `pgo: profile data goes here`.

## 2. Play it (on the PC)

Install the training pre-release yourself, with the game closed. A new `vodka.exe` always rebuilds the pipeline cache.

1. **First launch, warm-up.** Press Play, wait until the "Compiling pipelines" banner is gone and you are in the
   game, then quit. This run is mostly shader translation, which is not what we want to speed up. Delete the files
   in the `pgo` folder afterwards.
2. **Second launch, the real one.** Play about ten minutes: walk and drive through busy streets, go indoors, a bit
   of everything that is slow for you. Do not pause or sit in menus. Quit.
3. The folder now holds one `vodka_<number>.profraw` file for that run (about 8 MB: CI measured 8.2 MB for a run
   that does almost nothing, so expect a little more). Zip it.

Then install a normal build again for everyday play.

## 3. Hand the data to CI

1. GitHub, **Releases**, **Draft a new release**, tag `pgo-data`, attach the zip, tick **pre-release**, **Publish**.
   A branch named `pgo-data` that holds only the zip works too. Never put the files in a source branch.
2. **Actions**, **Build engine**, **Run workflow**, mode `pgo-use` (`pgo_tag` stays `pgo-data`).
   CI merges the files with `llvm-profdata` and builds `vodka.exe` with `-C profile-use`. It also keeps the merged
   profile as the artifact `pgo-merged-profile` (small), so a later build can reuse it.
3. Run **Build launcher** with the new run id in `engine_run`.

If the source changed a little between step 1 and step 3, functions that did not change keep their profile and the
changed ones simply get none. If a lot changed, train again.

## 4. Decide with a matched comparison

`docs/development/performance.md` applies. Compare, on the same save, the same route and the same settings:

- the official exe (build 38), our exe without PGO (build 33) and our exe with PGO,
- frame time median and tails, hitches per minute, CPU and GPU busy,
- matched screenshots and a short motion clip of each, so a speed win cannot hide a missing effect.

Make it the default only when it is both faster and looks the same. Untested hardware must be named in the result.

## Known limits

- The profile comes from one PC and one play style. Another CPU can see a smaller gain.
- A new exe means a full pipeline recompile on first launch (about 8 to 12 minutes). Code the training run did not
  touch is optimised for size, so that first recompile may take somewhat longer than with the official exe.
- Checked so far, in CI: the `pgo-instrument` job compiles and links (12 minutes, 51 MB exe); the training exe starts,
  writes a profile when it ends normally (8.2 MB, 24,220 functions in the merged profile) and `llvm-profdata` of the
  same toolchain reads and merges it; the `pgo-use` job downloads and unpacks a release zip and stops with a clear
  message when it holds no `.profraw`. Not checked yet: a real play session, the first flush after 30 seconds
  (CI cannot run the game), the final `pgo-use` build with real data, and whether the result is faster.
