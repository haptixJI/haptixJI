import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mylauncher import config as cfg, launch, runtimes, schema, settings_ini  # noqa: E402

OPTIONS = schema.load()


def make_install(tmp_path, with_scripts=False):
    engine = tmp_path / "engine"
    (engine / "shader-replace").mkdir(parents=True)
    (engine / "vodka.exe").write_text("x")
    game = tmp_path / "game"
    game.mkdir()
    (game / "game_scarlett_master.exe").write_text("x")
    if with_scripts:
        (engine / "scripts").mkdir()
        (engine / "scripts" / "get-runtimes.ps1").write_text("x")
    return cfg.Config(
        game_dir=str(game), engine_dir=str(engine),
        data_dir=str(tmp_path / "data"), cache_dir=str(tmp_path / "cache"),
    )


def test_schema_shape():
    assert len(OPTIONS) == 41
    by = schema.by_key(OPTIONS)
    assert by["resolution"].at_launch
    assert all(o.label and o.description for o in OPTIONS)
    assert by["resolution"].values[0] == "default"


def test_ini_preserves_and_sets(tmp_path):
    p = tmp_path / "s.ini"
    p.write_bytes(b"\xef\xbb\xbf; hi\r\n[picture]\r\nunknown_key = 5\r\n")
    ini = settings_ini.IniFile.load(p)
    opt = next(o for o in OPTIONS if not o.at_launch and len(o.choices) > 0)
    changed = settings_ini.apply_values(ini, OPTIONS, {opt.key: opt.choices[0]})
    assert changed == [opt.key]
    ini.save(p)
    raw = p.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw and b"unknown_key = 5" in raw and b"; hi" in raw
    assert settings_ini.read_values(p, OPTIONS)[opt.key] == opt.choices[0]


def test_ini_default_not_written_and_bad_value(tmp_path):
    ini = settings_ini.IniFile("")
    opt = next(o for o in OPTIONS if not o.at_launch)
    assert settings_ini.apply_values(ini, OPTIONS, {opt.key: "default"}) == []
    with pytest.raises(ValueError):
        settings_ini.apply_values(ini, OPTIONS, {opt.key: "not-a-value"})


def test_config_roundtrip_and_tolerance(tmp_path):
    c = cfg.Config(console="series-x", vsync=True, stream_budget_mb=2048)
    p = tmp_path / "c.json"
    cfg.save(c, p)
    assert cfg.load(p) == c
    p.write_text('{"vsync": "yes", "console": 3, "nope": 1}')
    assert cfg.load(p) == cfg.Config()
    p.write_text("garbage")
    assert cfg.load(p) == cfg.Config()


def test_play_command(tmp_path):
    c = make_install(tmp_path)
    c.console = "series-x"
    c.stream_budget_mb = 4096
    c.vsync = True
    c.allow_tearing = False
    c.async_compute = False
    cmd = launch.play_command(c, OPTIONS, base={"LARP_VSYNC": "stale", "PATH": "p"})
    a = cmd.argv
    assert a[1] == "run" and a[2].endswith("game_scarlett_master.exe")
    assert a[3:6] == ["--execute", "--console", "series-x"]
    assert "--stream-budget" in a and "--card-budget" not in a and a[-1] == "--"
    e = cmd.env
    assert e["LARP_VSYNC"] == "1" and e["LARP_NO_TEARING"] == "1" and e["LARP_ASYNC_COMPUTE"] == "0"
    assert e["LARP_SHADER_REPLACE"].endswith("shader-replace") and e["PATH"] == "p"


def test_play_and_prepare_share_env(tmp_path):
    c = make_install(tmp_path)
    base = {"PATH": "p"}
    assert launch.play_command(c, OPTIONS, base).env == launch.prepare_shaders_command(c, OPTIONS, base).env


@pytest.mark.parametrize("mode,tail", [("fast", []), ("balanced", ["--prepare-mode", "balanced"]), ("full", ["--pipelines"])])
def test_prepare_modes(tmp_path, mode, tail):
    c = make_install(tmp_path)
    c.prepare_mode = mode
    assert launch.prepare_shaders_command(c, OPTIONS, {}).argv[2:] == [c.game_dir, *tail]


def test_resolution_and_extras(tmp_path):
    c = make_install(tmp_path)
    res = schema.by_key(OPTIONS)["resolution"]
    c.resolution = res.choices[0]
    c.extra_env = "# c\nFOO=bar\n\nBAZ=1=2"
    c.extra_args = '--a "b c"'
    cmd = launch.play_command(c, OPTIONS, {})
    assert cmd.env[res.env] == res.choices[0]
    assert cmd.env["FOO"] == "bar" and cmd.env["BAZ"] == "1=2"
    assert cmd.argv[-2:] == ["--a", "b c"]
    c.resolution = "nonsense"
    with pytest.raises(launch.LaunchError):
        launch.play_command(c, OPTIONS, {})


def test_errors(tmp_path):
    c = make_install(tmp_path)
    c.extra_env = "bad line"
    with pytest.raises(launch.LaunchError):
        launch.play_command(c, OPTIONS, {})
    c.extra_env = ""
    (Path(c.engine_dir) / "shader-replace").rmdir()
    with pytest.raises(launch.LaunchError, match="shader-replace"):
        launch.play_command(c, OPTIONS, {})
    with pytest.raises(launch.LaunchError):
        launch.play_command(cfg.Config(), OPTIONS, {})


def test_runtimes(tmp_path):
    c = make_install(tmp_path, with_scripts=True)
    assert not any(ok for _, ok in runtimes.status(c.engine_dir))
    d = Path(c.engine_dir) / "dlss"
    d.mkdir()
    (d / "nvngx_dlss.dll").write_text("x")
    assert dict((r.component, ok) for r, ok in runtimes.status(c.engine_dir))["DLSS"]
    cmd = runtimes.install_command(c.engine_dir, base={})
    assert cmd.argv[-2:] == ["-Components", ",".join(runtimes.DEFAULT_COMPONENTS)]
    with pytest.raises(launch.LaunchError):
        runtimes.install_command(c.engine_dir, ("Bogus",))


def test_profile_run_sets_log_env(tmp_path):
    c = make_install(tmp_path)
    c.profile_run = True
    env = launch.play_command(c, OPTIONS, base={"LARP_CARD_TIMES": "0"}).env
    assert env["LARP_CARD_TIMES"] == "1"
    assert env["LARP_LOG"] == "info"
    assert Path(env["LARP_LOG_FILE"]).is_absolute()
    assert env["LARP_LOG_FILE"] == str(launch.profile_log_path(c))
    c.profile_detail = True
    assert launch.play_command(c, OPTIONS, base={}).env["LARP_LOG"] == "info,larp=debug"


def test_profile_off_removes_stale_env(tmp_path):
    c = make_install(tmp_path)
    env = launch.play_command(c, OPTIONS, base={"LARP_CARD_TIMES": "1", "LARP_LOG_FILE": "x"}).env
    assert "LARP_CARD_TIMES" not in env and "LARP_LOG_FILE" not in env


def test_extra_env_can_override_profile(tmp_path):
    c = make_install(tmp_path)
    c.profile_run = True
    c.extra_env = "LARP_LOG_FILE=C:\\mine.txt"
    assert launch.play_command(c, OPTIONS, base={}).env["LARP_LOG_FILE"] == "C:\\mine.txt"


def test_nvprofile_commands(tmp_path):
    c = make_install(tmp_path)
    plain = launch.nvprofile_command(c, base={})
    assert plain.argv[1:] == ["nvprofile"]
    admin = launch.nvprofile_elevated_command(c)
    assert admin.argv[0] == "powershell.exe"
    assert "-Verb RunAs" in admin.argv[-1] and "nvprofile" in admin.argv[-1]
    c.engine_dir = ""
    with pytest.raises(launch.LaunchError):
        launch.nvprofile_command(c)
    assert set(launch.NVPROFILE_MEANINGS) == {0, 1, 2, 3}


def test_installed_copy_finds_its_engine(tmp_path, monkeypatch):
    from mylauncher import paths
    (tmp_path / "vodka.exe").write_text("x")
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys.executable", str(tmp_path / "MyLauncher.exe"))
    assert paths.bundled_engine_dir() == tmp_path.resolve()
    assert cfg.load(tmp_path / "none.json").engine_dir == str(tmp_path.resolve())
    # A saved choice that works wins; one that cannot work is replaced.
    other = tmp_path / "other"
    other.mkdir()
    (other / "vodka.exe").write_text("x")
    saved = tmp_path / "c.json"
    saved.write_text('{"engine_dir": %s}' % __import__("json").dumps(str(other)))
    assert cfg.load(saved).engine_dir == str(other)
    saved.write_text('{"engine_dir": "D:/gone"}')
    assert cfg.load(saved).engine_dir == str(tmp_path.resolve())


def test_not_installed_has_no_bundled_engine(tmp_path, monkeypatch):
    from mylauncher import paths
    monkeypatch.setattr("sys.frozen", False, raising=False)
    assert paths.bundled_engine_dir() is None


def test_find_game_dir_looks_inside(tmp_path):
    inner = tmp_path / "Title" / "game"
    inner.mkdir(parents=True)
    (inner / "game_scarlett_master.exe").write_text("x")
    assert cfg.find_game_dir(str(tmp_path / "Title")) == inner
    assert cfg.find_game_dir(str(inner)) == inner
    assert cfg.find_game_dir(str(tmp_path / "nope")) is None
    assert cfg.find_game_dir("") is None


def test_heal_fixes_game_and_engine(tmp_path, monkeypatch):
    from mylauncher import paths
    inner = tmp_path / "Title" / "game"
    inner.mkdir(parents=True)
    (inner / "game_scarlett_master.exe").write_text("x")
    eng = tmp_path / "app"
    eng.mkdir()
    (eng / "vodka.exe").write_text("x")
    monkeypatch.setattr(paths, "bundled_engine_dir", lambda: eng)
    c = cfg.Config(game_dir=str(tmp_path / "Title"), engine_dir=str(tmp_path / "Title" / "game"))
    notes = cfg.heal(c)
    assert c.game_dir == str(inner) and c.engine_dir == str(eng)
    assert len(notes) == 2
    assert cfg.heal(c) == []


def test_status_checks(tmp_path):
    from mylauncher import status
    c = make_install(tmp_path)
    shown = status.checks(c)
    assert [c.name for c in shown] == ['Game', 'Engine', 'Runtimes']
    assert shown[0].ok and shown[1].ok and not shown[2].ok
    assert not status.checks(cfg.Config())[0].ok


# ---- graphics and hardware -------------------------------------------------

from mylauncher import graphics, hardware  # noqa: E402


def test_render_dimensions_match_the_original_launcher():
    # 1440p output at Ultra Quality renders at about 1100p.
    assert graphics.render_dimensions("series-s", "2560x1440", "ultra quality", "dlss", True) == "1968\u00d71104"
    assert graphics.render_dimensions("series-s", "default", "quality", "default", True) == "1280\u00d7720"
    assert graphics.render_dimensions("series-x", "default", "native", "dlss", True) == "3840\u00d72160"
    assert graphics.render_dimensions("series-s", "default", "quality", "off", True) == ""


def test_labels():
    assert graphics.label("2560x1440") == "2560\u00d71440"
    assert graphics.label("2x") == "2\u00d7"
    assert graphics.label("dlss") == "DLSS"
    assert graphics.label("xess") == "XeSS"
    assert graphics.label("ultra quality") == "Ultra quality"


def test_default_output():
    assert graphics.output_size("series-s", "default") == "1920x1080"
    assert graphics.output_size("series-x", "default") == "3840x2160"
    assert graphics.output_size("series-x", "2560x1440") == "2560x1440"


def test_fit_estimate_and_trim():
    card = graphics.Hardware("RTX 3080", 10.0)
    values = {"upscaler": "dlss", "upscaler_mode": "ultra quality", "frame_generation": "4x"}
    fit = graphics.evaluate(card, "series-s", "2560x1440", values)
    assert fit.verdict == "fits"
    assert fit.budget_gb == 8.8
    assert fit.estimated_gb == pytest.approx(8.15)  # 6.95 modelled + 1.2 measured open-world peaks
    # A real run on a 10 GB card: Series X, 1440p, Ultra Quality, 4x frame generation held
    # up to 8.48 GB of 8.8 GB and thinned textures. It must not read as comfortably fitting.
    crash = graphics.evaluate(card, "series-x", "2560x1440", values)
    assert crash.estimated_gb == pytest.approx(8.45) and crash.verdict == "tight"
    assert any(seg.id == "world" for seg in crash.segments)
    assert graphics.evaluate(None, "series-x", "2560x1440", values).estimated_gb == pytest.approx(7.25)
    # Series X at 4K with everything on is over budget and trims neural rendering first.
    heavy = dict(values, ray_reconstruction="on", neural_rendering="on")
    over = graphics.evaluate(card, "series-x", "3840x2160", heavy)
    assert over.verdict == "over"
    assert over.trims and over.trims[0] == ("neural_rendering", "off")
    # No card, no budget, nothing to warn about.
    assert graphics.evaluate(None, "series-x", "3840x2160", heavy).verdict == "fits"


def test_presets_match_and_differ():
    options = graphics.presets(True)
    assert [p.id for p in options] == ["performance", "balanced", "quality"]
    balanced = options[1]
    assert graphics.matching_preset(options, balanced.console, True, dict(balanced.settings)) == "balanced"
    changed = dict(balanced.settings, frame_generation="4x")
    assert graphics.matching_preset(options, balanced.console, True, changed) is None


def test_every_preset_value_is_a_real_choice():
    by = schema.by_key(OPTIONS)
    for preset in graphics.presets(True) + graphics.presets(False):
        for key, value in preset.settings.items():
            assert by[key].accepts(value), (preset.id, key, value)


def test_parse_nvidia_smi():
    hw = hardware.parse("NVIDIA GeForce RTX 3080, 10240\n")
    assert hw.name == "NVIDIA GeForce RTX 3080"
    assert hw.vram_gb == 10.0 and hw.arch == "ampere"
    assert hardware.parse("NVIDIA GeForce RTX 4070 Ti, 12282") .arch == "ada"
    assert hardware.parse("garbage") is None
    assert hardware.manual(0) is None and hardware.manual(8).vram_gb == 8.0


# ---- speed switches, streaming suggestion, graphics preference -------------

from mylauncher import gpupref  # noqa: E402


def test_switches_set_env_and_strip_stale(tmp_path):
    c = make_install(tmp_path)
    plain = launch.play_command(c, OPTIONS, base={"LARP_SUBMIT_AHEAD": "1", "LARP_KEPT_MIPS_MB": "9"}).env
    assert "LARP_SUBMIT_AHEAD" not in plain and "LARP_KEPT_MIPS_MB" not in plain
    c.exp_submit_ahead = c.exp_scoped_barriers = c.exp_adaptive_mips = c.exp_storage_priority = c.small_texture_cache = True
    env = launch.play_command(c, OPTIONS, base={}).env
    assert env["LARP_SUBMIT_AHEAD"] == "1"
    assert env["VODKA_SCOPED_BARRIERS"] == "1"
    assert env["LARP_ADAPTIVE_MIP_LIMITS"] == "1"
    assert env["LARP_DSTORAGE_PRIORITY"] == "match"
    assert env["LARP_KEPT_MIPS_MB"] == "128"


def test_engine_081_switches_set_env_and_strip_stale(tmp_path):
    c = make_install(tmp_path)
    keys = ("LARP_THIN_TUNE", "LARP_THIN_BOOST", "LARP_FAST_CPU_JOBS", "LARP_LOAD_BOOST", "LARP_STREAM_LOOKAHEAD", "LARP_STREAM_REACH")
    plain = launch.play_command(c, OPTIONS, base={k: "9" for k in keys}).env
    assert not any(k in plain for k in keys)
    c.exp_auto_tune = c.exp_helpers_first = c.exp_fast_cpu_jobs = c.exp_load_boost = c.exp_textures_ahead = c.exp_textures_reach = True
    env = launch.play_command(c, OPTIONS, base={}).env
    assert [env[k] for k in keys] == ["1", "2", "1", "1", "1.5", "1.5"]


def test_stream_suggestion_only_for_cards_the_engine_leaves_alone():
    assert graphics.suggest_stream_budget(graphics.Hardware("3080", 10.0)) == 3000
    assert graphics.suggest_stream_budget(graphics.Hardware("3080 12", 12.0)) == 3000
    assert graphics.suggest_stream_budget(graphics.Hardware("3070", 8.0)) == 0
    assert graphics.suggest_stream_budget(graphics.Hardware("4090", 24.0)) == 0
    assert graphics.suggest_stream_budget(None) == 0


def test_gpu_preference_value():
    assert gpupref.high_performance_value("") == "GpuPreference=2;"
    assert (
        gpupref.high_performance_value("AutoHDREnable=1;GpuPreference=1;Other=x;GpuPreference=1;")
        == "GpuPreference=2;AutoHDREnable=1;Other=x;"
    )
    assert gpupref.is_high("GpuPreference=2;") and not gpupref.is_high("GpuPreference=1;")
    assert not gpupref.is_high("OtherGpuPreference=2;")


# ---- updates -----------------------------------------------------------

from mylauncher import updates  # noqa: E402

_BASE = updates.DOWNLOAD_PREFIX


def _release(tag, build_assets=True, **extra):
    assets = (
        [
            {"name": updates.SETUP_NAME, "browser_download_url": f"{_BASE}{tag}/{updates.SETUP_NAME}"},
            {"name": updates.SUMS_NAME, "browser_download_url": f"{_BASE}{tag}/{updates.SUMS_NAME}"},
        ]
        if build_assets
        else []
    )
    return {"tag_name": tag, "name": f"My Launcher 3.0 ({tag})", "assets": assets, **extra}


def test_tags_are_read_and_ordered():
    assert updates.parse_tag("launcher-3.0.0-build20") == (3, 0, 0, 20)
    assert updates.parse_tag("v0.7.7") is None
    assert updates.parse_tag("launcher-3.0.0-build9") < updates.parse_tag("launcher-3.0.0-build20")


def test_newest_skips_drafts_prereleases_and_releases_without_the_installer():
    listing = [
        _release("launcher-3.0.0-build22", draft=True),
        _release("launcher-3.0.0-build21", prerelease=True),
        _release("launcher-3.0.0-build23", build_assets=False),
        _release("launcher-3.0.0-build20"),
        _release("launcher-3.0.0-build19"),
        _release("some-other-tag"),
    ]
    assert updates.newest(listing).build == 20


def test_newest_refuses_files_from_other_places():
    bad = _release("launcher-3.0.0-build30")
    bad["assets"][0]["browser_download_url"] = "https://example.com/MyLauncher-Setup.exe"
    assert updates.newest([bad]) is None


def test_only_a_higher_build_counts_as_newer():
    latest = updates.newest([_release("launcher-3.0.0-build20")])
    assert updates.is_newer(latest, (3, 0, 0, 19))
    assert not updates.is_newer(latest, (3, 0, 0, 20))
    assert not updates.is_newer(latest, (3, 0, 0, 21))
    assert not updates.is_newer(latest, None)  # a copy run from source never asks


def test_check_reports_a_newer_release_and_not_an_older_one(monkeypatch):
    import json

    listing = json.dumps([_release("launcher-3.0.0-build20")]).encode()
    monkeypatch.setattr(updates, "_get", lambda url, timeout: listing)
    monkeypatch.setattr(updates, "current_version", lambda: (3, 0, 0, 19))
    assert updates.check().build == 20
    monkeypatch.setattr(updates, "current_version", lambda: (3, 0, 0, 20))
    assert updates.check() is None


def test_check_says_so_when_github_cannot_be_reached(monkeypatch):
    def boom(url, timeout):
        raise OSError("offline")

    monkeypatch.setattr(updates, "_get", boom)
    with pytest.raises(updates.UpdateError):
        updates.check()


def test_hash_lines_are_found_by_file_name():
    good = "a" * 64
    text = f"{'b' * 64}  other.zip\n{good} *{updates.SETUP_NAME}\n"
    assert updates.expected_hash(text, updates.SETUP_NAME) == good
    assert updates.expected_hash("nothing here", updates.SETUP_NAME) is None


def test_download_deletes_an_installer_that_does_not_match(monkeypatch, tmp_path):
    release = updates.newest([_release("launcher-3.0.0-build20")])
    data = b"installer bytes"

    class Reply:
        headers = {"Content-Length": str(len(data))}

        def __init__(self):
            self._left = data

        def read(self, n=-1):
            out, self._left = self._left, b""
            return out

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(updates.urllib.request, "urlopen", lambda *a, **k: Reply())
    import hashlib

    monkeypatch.setattr(updates, "_get", lambda url, timeout: f"{hashlib.sha256(data).hexdigest()}  {updates.SETUP_NAME}".encode())
    path = updates.download(release, folder=tmp_path)
    assert path.read_bytes() == data

    monkeypatch.setattr(updates, "_get", lambda url, timeout: f"{'0' * 64}  {updates.SETUP_NAME}".encode())
    with pytest.raises(updates.UpdateError):
        updates.download(release, folder=tmp_path)
    assert not (tmp_path / updates.SETUP_NAME).exists()


def test_download_refuses_when_the_release_lists_no_checksum(monkeypatch, tmp_path):
    release = updates.newest([_release("launcher-3.0.0-build20")])
    monkeypatch.setattr(updates, "_get", lambda url, timeout: b"")
    with pytest.raises(updates.UpdateError):
        updates.download(release, folder=tmp_path)


# ---- memory report -------------------------------------------------------

from mylauncher import memreport  # noqa: E402


def _stamp(seconds):
    total = 13 * 3600 + 27 * 60 + int(seconds)
    return f"2026-12-17T{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}.068590Z"


def _summary(seconds, card=7986, budget=8594, textures=1402, pipelines=90000, kept=300, headroom=589):
    # The shape of the engine's line (cardmem.rs), as it appears in a real run's log.
    return (
        f"{_stamp(seconds)}  INFO larp_gpu::cardmem: card memory summary pools=Textures {textures}, Streamed 1281, "
        f"Geometry 1032, AliasPool 1030, Copies 754, RayTracing 393, FedHeap 174, Bind 113, Sharpen 63 ram_mb=11381 "
        f"committed_mb=21460 pc_ram_free_mb=8003 pc_commit_free_mb=4416 free_in_layer_heaps_mb=695 card_mb={card} "
        f"budget_mb={budget} target_mb=8325 budget_samples=900 over_target_samples=0 at_budget_samples=0 "
        f"min_headroom_mb={headroom} window_refused=0 heaps_mb=1560 taken_mb=900 kept_mb={kept} moved=0 "
        f"pipelines={pipelines} level=0"
    )


def test_a_real_looking_summary_line_is_read():
    samples, _ = memreport.parse(_summary(0))
    s = samples[0]
    assert (s.card_mb, s.budget_mb, s.headroom_mb, s.pipelines, s.kept_mb) == (7986, 8594, 589, 90000, 300)
    assert s.pools["Textures"] == 1402 and s.pools["RayTracing"] == 393 and len(s.pools) == 9


def test_other_lines_are_skipped_and_pressure_changes_counted():
    text = "\n".join(
        [
            f"{_stamp(0)}  INFO larp_gpu::host: times between presents over 155 frames",
            f"{_stamp(5)}  INFO larp_gpu::cardmem: streaming pressure: far streamed textures thinned to level 1 of 4",
            _summary(10),
        ]
    )
    samples, pressure = memreport.parse(text)
    assert len(samples) == 1 and pressure == 1


def test_a_climbing_run_is_called_climbing_and_names_what_grows():
    lines = [_summary(t, card=6000 + t // 6, textures=1400 + t // 6) for t in range(0, 1200, 30)]
    samples, p = memreport.parse("\n".join(lines))
    out = "\n".join(memreport.report(samples, p))
    assert "It does climb" in out and "Textures" in out


def test_a_flat_run_is_called_steady():
    samples, p = memreport.parse("\n".join(_summary(t) for t in range(0, 1200, 30)))
    assert "steady" in "\n".join(memreport.report(samples, p))


def test_a_short_run_does_not_claim_a_trend_and_an_empty_one_says_what_to_do():
    samples, p = memreport.parse("\n".join(_summary(t) for t in range(0, 60, 30)))
    assert "Too short" in "\n".join(memreport.report(samples, p))
    assert "Press Play" in "\n".join(memreport.report([]))


def test_going_over_the_budget_is_reported():
    lines = [_summary(t, card=9000 if t > 60 else 6000) for t in range(0, 300, 30)]
    samples, p = memreport.parse("\n".join(lines))
    assert "over the budget" in "\n".join(memreport.report(samples, p))


def test_report_warns_when_windows_commit_space_runs_low():
    def line(t, free):
        return (
            f"2026-12-17T18:{t // 60:02d}:{t % 60:02d}.000000Z  INFO larp_gpu::cardmem: card memory summary "
            f"pools=Textures 100 ram_mb=11000 committed_mb=22000 pc_ram_free_mb=6000 pc_commit_free_mb={free} "
            "card_mb=7000 budget_mb=8000 min_headroom_mb=900 pipelines=100 kept_mb=0"
        )

    samples, p = memreport.parse("\n".join([line(0, 9000), line(30, 1100)]))
    out = "\n".join(memreport.report(samples, p))
    assert "1100 MB at the lowest" in out
    assert "committed up to 22000 MB" in out
    assert "page file" in out and "likely cause" in out

    samples, p = memreport.parse("\n".join([line(0, 9000), line(30, 8000)]))
    assert "likely cause" not in "\n".join(memreport.report(samples, p))


def test_winmem_advises_only_when_the_game_may_not_fit():
    from mylauncher import winmem

    plenty = winmem.Memory(ram_mb=31 * 1024, ram_free_mb=18 * 1024, commit_limit_mb=60 * 1024, commit_free_mb=40 * 1024)
    assert winmem.advice(plenty) == ""
    assert winmem.advice(None) == ""
    tight = winmem.Memory(ram_mb=31 * 1024, ram_free_mb=9 * 1024, commit_limit_mb=34 * 1024, commit_free_mb=12 * 1024)
    text = winmem.advice(tight)
    assert "12 GB" in text and "22 GB" in text and "page file" in text
    full = winmem.Memory(ram_mb=31 * 1024, ram_free_mb=9 * 1024, commit_limit_mb=64 * 1024, commit_free_mb=12 * 1024)
    assert "Close browsers" in winmem.advice(full)


def test_winmem_read_is_none_off_windows():
    import os
    from mylauncher import winmem

    if os.name != "nt":
        assert winmem.read() is None
