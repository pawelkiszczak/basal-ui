"""basal-ui runs on a supported engine release; anything else is refused with the install command, unless the user
opts in to an experimental engine."""

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

from basal_ui import engine

ROOT = Path(__file__).parents[1]


def fake_engine(monkeypatch, version, commit=None):
    monkeypatch.setattr(engine, "installed", lambda: (version, commit))


def test_a_supported_release_runs_as_is(monkeypatch):
    fake_engine(monkeypatch, engine.PINNED_RELEASE)
    monkeypatch.delenv(engine.UNCHECKED_ENV, raising=False)
    assert engine.check() == {
        "version": engine.PINNED_RELEASE,
        "commit": None,
        "supported": engine.SUPPORTED_RANGE,
        "experimental": False,
    }


@pytest.mark.parametrize("version", ["3.0.5", "3.1.0", "2.4.0", "not-a-version"])
def test_an_engine_outside_the_range_is_refused_unless_unchecked(monkeypatch, version):
    fake_engine(monkeypatch, version)
    monkeypatch.delenv(engine.UNCHECKED_ENV, raising=False)
    with pytest.raises(SystemExit, match=f"found {version}.*BASAL_UI_ENGINE_UNCHECKED=1"):
        engine.check()
    monkeypatch.setenv(engine.UNCHECKED_ENV, "1")
    assert engine.check()["experimental"] is True


def test_a_branch_install_in_the_range_is_experimental(monkeypatch):
    fake_engine(monkeypatch, engine.PINNED_RELEASE, "0123456789abcdef")
    assert engine.check() == {
        "version": engine.PINNED_RELEASE,
        "commit": "0123456789abcdef",
        "supported": engine.SUPPORTED_RANGE,
        "experimental": True,
    }


def test_a_missing_engine_or_the_unrelated_pypi_basal_names_the_install(monkeypatch):
    real = importlib.util.find_spec
    monkeypatch.setattr(engine.importlib.util, "find_spec", lambda name: None if name == "basal.server" else real(name))
    with pytest.raises(SystemExit, match=re.escape(engine.ENGINE_URL)):
        engine.check()


def installed_packages(monkeypatch, **packages):
    """importlib.metadata.distribution that knows only these Engine packages: name -> (version, direct_url.json)."""
    real = importlib.metadata.distribution

    def lookup(name):
        if name not in engine.ENGINE_DISTRIBUTIONS:
            return real(name)
        if name not in packages:
            raise importlib.metadata.PackageNotFoundError(name)
        version, direct = packages[name]
        return SimpleNamespace(metadata={"Name": name}, version=version, read_text=lambda file: direct)

    monkeypatch.setattr(engine.importlib.metadata, "distribution", lookup)


def test_the_engine_package_is_found_under_either_name(monkeypatch):
    """Engine 3.x is published as basal-engine (also from a package index, without direct_url.json), 2.x as basal."""
    installed_packages(monkeypatch, **{"basal-engine": ("3.0.3", None)})
    assert engine.distribution().version == "3.0.3" and engine.installed()[1] is None
    branch = json.dumps({"vcs_info": {"commit_id": "a" * 40}})
    installed_packages(monkeypatch, **{"basal-engine": ("3.0.3", branch)})
    assert engine.installed()[1] == "a" * 40
    installed_packages(monkeypatch)
    assert engine.distribution() is None  # a source checkout on sys.path


def test_two_engine_packages_are_refused_with_the_removal(monkeypatch):
    """basal and basal-engine hold the same basal/ files: neither can be trusted over the other."""
    installed_packages(monkeypatch, basal=("2.8.0", None), **{"basal-engine": ("3.0.3", None)})
    with pytest.raises(SystemExit, match="two Engine packages are installed.*uv pip uninstall basal basal-engine"):
        engine.check()


def test_the_command_refuses_before_importing_the_engine(tmp_path):
    """`basal-ui` (basal_ui.__main__) checks first: an unsupported engine never gets as far as basal_ui.app."""
    fake = tmp_path / "basal"
    (fake / "server.py").parent.mkdir()
    (fake / "__init__.py").write_text('__version__ = "9.0.0"\n')
    (fake / "server.py").write_text("raise RuntimeError('basal_ui.app imported the engine')\n")
    result = subprocess.run(
        [sys.executable, "-m", "basal_ui"],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": f"{tmp_path}:{engine.__file__.rsplit('/basal_ui/', 1)[0]}", "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode == 1
    assert f"basal-ui supports engine {engine.SUPPORTED_RANGE}, found 9.0.0" in result.stderr


@pytest.mark.parametrize("choices,default", [(["on", "off"], "off"), (["auto", "on", "off"], "auto")])
def test_serve_option_reads_parser_declaration(monkeypatch, choices, default):
    import argparse
    from types import SimpleNamespace

    parser = argparse.ArgumentParser()
    parser.add_argument("--long-lane", choices=choices, default=default)
    monkeypatch.setattr(engine.importlib, "import_module", lambda name: SimpleNamespace(parser=lambda: parser))
    engine.serve_option.cache_clear()
    try:
        assert engine.serve_option("--long-lane") == (tuple(choices), default)
        assert engine.serve_option("--not-declared") is None
    finally:
        engine.serve_option.cache_clear()


def test_every_pin_names_the_tested_release():
    """basal_ui/engine.py holds the engine release; uv's source, the install lines and CI must name the same one
    (bumping it: CONTRIBUTING.md, "Bumping the engine")."""
    assert engine.TESTED_RELEASES == ("2.4.1", "2.5.0", "2.5.1", "2.6.0", "2.8.0", "3.0.3")
    assert engine.SUPPORTED_RANGE == ">=2.4.1,<3.0.5"
    assert engine.PINNED_RELEASE in engine.SUPPORTED
    lock = (ROOT / "uv.lock").read_text()
    assert (
        f'name = "basal-engine"\nversion = "{engine.PINNED_RELEASE}"\nsource = {{ url = "{engine.ENGINE_URL}" }}'
        in lock
    )
    source = re.search(r'^basal-engine = \{ url = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
    assert source == engine.ENGINE_URL, "pyproject.toml [tool.uv.sources] basal-engine names another release"
    for doc in ("README.md", "docs/E2E.md", "CONTRIBUTING.md"):
        text = unquote((ROOT / doc).read_text())
        tag_pattern = r"archive/refs/tags/v(\S+?)\.tar\.gz"
        if doc == "README.md":
            before, _, stable = text.partition("### PyPI package")
            stable, _, after = stable.partition("## Supported engine range")
            assert set(re.findall(tag_pattern, stable)) == {"2.4.1"}
            text = before + after
        tags = set(re.findall(tag_pattern, text))
        assert tags <= {engine.PINNED_RELEASE}, f"{doc} installs engine {tags}"
        assert tags or doc == "CONTRIBUTING.md", f"{doc} lost its install line"
        current = text.split("## Stage gate", 1)[0] if doc == "docs/E2E.md" else text
        ranges = set(re.findall(r">=\d[\d.]*,<\d[\d.]*", current))
        assert ranges <= {engine.SUPPORTED_RANGE}, f"{doc} names range {ranges}"
    # The vX.Y.Z comments pin Actions. The matrix derives its Engine releases.
    ci = (ROOT / ".github/workflows/release-ci.yml").read_text()
    assert not re.search(r"rkinas/basal\S*?v\d+\.\d+\.\d+", ci), (
        "release-ci.yml names an engine tag; its matrix comes from TESTED_RELEASES"
    )


def test_every_tested_release_is_in_the_range():
    """CI runs every TESTED_RELEASES entry: each must start without BASAL_UI_ENGINE_UNCHECKED."""
    for version in engine.TESTED_RELEASES:
        assert engine.supported(version), version


@pytest.mark.parametrize("available", [False, True])
def test_public_probes_follow_an_isolated_engine_package(tmp_path, available):
    package = tmp_path / "basal"
    package.mkdir()
    (package / "__init__.py").write_text("")
    for module in ("adapter", "router", "attach", "finetune", "presets", "ordercheck"):
        if available:
            (package / f"{module}.py").write_text("")
    (package / "viz.py").write_text("mlx_lens = is_gemma4 = True\n" if available else "")
    (package / "engine.py").write_text(
        "class MLXBackend:\n    def __init__(self, compute): pass\n" if available else "class MLXBackend: pass\n"
    )
    if available:
        (package / "mcp_server.py").write_text("def http(server, host, models=None): pass\n")
    parser = (
        "import argparse\n"
        "def parser():\n"
        "    p = argparse.ArgumentParser(description='mentions --imaginary and --layout')\n"
        "    p.add_argument('--real')\n"
        "    return p\n"
    )
    (package / "server.py").write_text(parser + f"MODES = {('eager', 'int8') if available else ('eager',)!r}\n")
    (package / "calibrate.py").write_text(parser)
    script = """\
import json
from basal_ui import engine
names = ('adapter', 'viz_gemma4', 'mcp_models', 'mlx_recurrent', 'int8', 'viz_mlx',
         'router', 'attach', 'finetune', 'presets', 'order_check')
print(json.dumps({'features': {name: engine.feature(name) for name in names},
                  'serve': sorted(engine.serve_flags()), 'calibrate': sorted(engine.calibrate_flags()),
                  'modes': sorted(engine.serve_modes())}))
"""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(tmp_path), str(ROOT)))}
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, check=True
    )
    observed = json.loads(result.stdout)
    assert all(value is available for value in observed["features"].values())
    for command in ("serve", "calibrate"):
        assert "--real" in observed[command]
        assert "--imaginary" not in observed[command] and "--layout" not in observed[command]
    assert "eager" in observed["modes"] and ("int8" in observed["modes"]) is available


def test_installed_console_capabilities_include_common_options():
    assert "--model" in engine.serve_flags()
    assert "--model" in engine.calibrate_flags()
    assert "eager" in engine.serve_modes()


@pytest.mark.parametrize(
    "name",
    [
        "adapter",
        "viz_gemma4",
        "mcp_models",
        "mlx_recurrent",
        "int8",
        "viz_mlx",
        "router",
        "attach",
        "finetune",
        "presets",
        "order_check",
    ],
)
def test_installed_release_capability(name):
    version, _ = engine.installed()
    if version not in engine.TESTED_RELEASES:
        pytest.skip(f"no capability expectation for Engine {version}")
    if name == "mcp_models":
        pytest.importorskip("mcp.server.mcpserver", reason="MCP dependency is not installed")
    assert engine.feature(name) is (version != "2.4.1")


def test_calibrate_layout_probe_detects_cli_option(monkeypatch):
    import argparse

    from basal import calibrate

    parser = argparse.ArgumentParser()
    monkeypatch.setattr(calibrate, "parser", lambda: parser)
    assert engine.feature("calibrate_layout") is False
    parser.add_argument("--layout")
    assert engine.feature("calibrate_layout") is True
