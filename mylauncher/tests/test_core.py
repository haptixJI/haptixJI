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
    assert shown[0].ok and shown[1].ok and not shown[2].ok
    assert not status.checks(cfg.Config())[0].ok
