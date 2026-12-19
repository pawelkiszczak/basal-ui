"""The Engine basal-ui runs on (rkinas/basal): version gate, feature probes, experimental-engine identity."""

import ast
import functools
import importlib.metadata
import importlib.util
import inspect
import json
import os

from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

ENGINE_REPO = "rkinas/basal"
# every release basal-ui is tested with; CI runs each; the last is the pin
TESTED_RELEASES = ("2.4.1", "2.5.0", "2.5.1", "2.6.0", "2.8.0", "3.0.3")
SUPPORTED_RANGE = ">=2.4.1,<3.0.5"  # bump with TESTED_RELEASES; 3.0.5 removed basal.facts and task types
SUPPORTED = SpecifierSet(SUPPORTED_RANGE)
UNCHECKED_ENV = "BASAL_UI_ENGINE_UNCHECKED"
PINNED_RELEASE = TESTED_RELEASES[-1]
ENGINE_URL = f"https://github.com/{ENGINE_REPO}/archive/refs/tags/v{PINNED_RELEASE}.tar.gz"
# Engine 3.x is published as basal-engine, 2.x as basal. Both hold the same basal/ package: installed together they
# overwrite each other's files (rkinas/basal docs/UPGRADING.md). The pin is 3.x.
ENGINE_DISTRIBUTIONS = ("basal-engine", "basal")
ENGINE_REQUIREMENT = f"{ENGINE_DISTRIBUTIONS[0]} @ {ENGINE_URL}"
# --reinstall-package also repairs an Engine whose files another Engine package overwrote
INSTALL_HINT = f'uv pip install --reinstall-package {ENGINE_DISTRIBUTIONS[0]} "{ENGINE_REQUIREMENT}"'


def _spec(name):
    """importlib's spec of a module, None when it is missing or its package fails to import (the unrelated PyPI
    "basal" imports packages of its own)."""
    try:
        return importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return None


def distribution():
    """importlib.metadata's Distribution of the installed Engine (basal-engine or basal), None for a source checkout
    on sys.path; ValueError when both packages are installed."""
    found = []
    for name in ENGINE_DISTRIBUTIONS:
        try:
            found.append(importlib.metadata.distribution(name))
        except importlib.metadata.PackageNotFoundError:
            continue
    if len(found) > 1:
        names = " and ".join(dist.metadata["Name"] for dist in found)
        raise ValueError(
            f"two Engine packages are installed ({names}); they share the basal/ package, so neither can be trusted. "
            f"Remove both and install one: uv pip uninstall basal basal-engine, then {INSTALL_HINT}"
        )
    return found[0] if found else None


def installed():
    """(version, commit or None) of the Engine; SystemExit with the install command when it is missing or is the
    unrelated PyPI "basal" (no basal.server), and when two Engine packages are installed."""
    if _spec("basal") is None or _spec("basal.server") is None:
        raise SystemExit(f"basal-ui needs the basal engine (rkinas/basal), not found. Install it: {INSTALL_HINT}")
    import basal

    try:
        dist = distribution()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    commit = None
    if dist is not None:
        direct = json.loads(dist.read_text("direct_url.json") or "{}")
        commit = (direct.get("vcs_info") or {}).get("commit_id")
    return getattr(basal, "__version__", "0"), commit


def _in_range(version):
    try:
        return Version(version) in SUPPORTED
    except InvalidVersion:
        return False


def status():
    """The installed Engine as the UI shows it: version, commit (an install from a git branch), the supported range,
    and whether it is an experimental engine (outside the range, or from a branch rather than a release)."""
    version, commit = installed()
    return {
        "version": version,
        "commit": commit,
        "supported": SUPPORTED_RANGE,
        "experimental": not _in_range(version) or commit is not None,
    }


def check():
    """status(); SystemExit for an Engine outside SUPPORTED unless BASAL_UI_ENGINE_UNCHECKED=1."""
    out = status()
    if not _in_range(out["version"]) and os.environ.get(UNCHECKED_ENV) != "1":
        raise SystemExit(
            f"basal-ui supports engine {SUPPORTED_RANGE}, found {out['version']}. Install a supported "
            f"release ({INSTALL_HINT}) or set {UNCHECKED_ENV}=1 to run anyway."
        )
    return out


def _parameter(module, attribute, name):
    """Whether the callable `attribute` of the Engine module `module` (dotted path inside it) takes parameter `name`;
    False when the module cannot be imported here (an optional dependency of the Engine is missing)."""
    try:
        target = importlib.import_module(module)
        for part in attribute.split("."):
            target = getattr(target, part)
        if not callable(target):
            return False
        return name in inspect.signature(target).parameters
    except (ImportError, AttributeError, TypeError, ValueError):
        return False


FEATURES = {
    "answer_sets": lambda: (
        _parameter("basal.server", "limits", "q") and _parameter("basal.server", "plain_limits", "cal")
    ),
    "conditional_questions": lambda: _parameter("basal.server", "ask_gates", "questions"),
    "rank": lambda: _spec("basal.rank") is not None,
    "calibrate_layout": lambda: any(
        "--layout" in a.option_strings for a in importlib.import_module("basal.calibrate").parser()._actions
    ),
    "adapter": lambda: _spec("basal.adapter") is not None,  # --adapter (rkinas/basal#52, 2.5.0)
    # basal-viz reads Gemma 4 basal-omni (rkinas/basal#75); basal_ui.inspect imports basal.viz anyway
    "viz_gemma4": lambda: hasattr(importlib.import_module("basal.viz"), "is_gemma4"),
    # MCP tools with a `model` argument and list_models (rkinas/basal#66, 2.5.0: basal.mcp_server.http(models=))
    "mcp_models": lambda: _parameter("basal.mcp_server", "http", "models"),
    # --mode mlx serves Qwen3.5 (basal-omni-pico) from bf16 weights (2.5.0: MLXBackend(compute=), --mlx-compute)
    "mlx_recurrent": lambda: _parameter("basal.engine", "MLXBackend.__init__", "compute"),
    # --mode int8: block-scaled int8 in the CUDA graph engine (2.5.0: basal/server.py MODES, basal/int8block.py)
    "int8": lambda: "int8" in importlib.import_module("basal.server").MODES,
    # basal-viz --mode mlx / mlx-q8 reads the MLX engine's layers (2.5.0: basal/viz.py mlx_lens)
    "viz_mlx": lambda: hasattr(importlib.import_module("basal.viz"), "mlx_lens"),
    # --mode mlx reads a two-way model (basal.json "two_way") as trained with --mlx-forward metal (3.0)
    "two_way": lambda: "metal" in (serve_option("--mlx-forward") or ((), None))[0],
    # the LlamaGraph engine and the MLX Metal forward load a calibration file of their own, CALIBRATION.llamagraph.json
    # and CALIBRATION.mlx.metal.json (3.0.1, 3.0.2: basal/server.py calibration_file(llama_graph=, mlx_metal=))
    "engine_calibration": lambda: _parameter("basal.server", "calibration_file", "llama_graph"),
    "router": lambda: _spec("basal.router") is not None,
    "attach": lambda: _spec("basal.attach") is not None,
    "finetune": lambda: _spec("basal.finetune") is not None,
    "presets": lambda: _spec("basal.presets") is not None,
    "order_check": lambda: _spec("basal.ordercheck") is not None,
    # Request interfaces are probed from Engine APIs, not release numbers.
    "trace": lambda: _spec("basal.trace") is not None and _parameter("basal.server", "Server.respond", "body"),
    "per_question_errors": lambda: _parameter("basal.server", "Server.decide_each", "body"),
    "capabilities": lambda: callable(getattr(importlib.import_module("basal.server"), "capabilities_payload", None)),
    "multipart": lambda: (
        _spec("basal.request") is not None
        and callable(getattr(importlib.import_module("basal.request"), "multipart_body", None))
        and callable(getattr(importlib.import_module("basal.request"), "read_multipart", None))
    ),
}


def _flags(module):
    """Long options declared by an Engine console script's parser."""
    parser = importlib.import_module(module).parser()
    return frozenset(s for action in parser._actions for s in action.option_strings if s.startswith("--")) - {"--help"}


@functools.cache
def serve_flags():
    """Long options declared by basal-serve."""
    return _flags("basal.server")


@functools.cache
def calibrate_flags():
    """Long options declared by basal-calibrate."""
    return _flags("basal.calibrate")


def serve_modes():
    """Execution modes declared by basal-serve."""
    return frozenset(importlib.import_module("basal.server").MODES)


def feature(name):
    """Whether the installed Engine provides capability `name` (a key of FEATURES)."""
    return FEATURES[name]()


def supported(version):
    """Whether an Engine release (e.g. the latest on GitHub) is in this basal-ui's supported range."""
    return _in_range(version)


@functools.cache
def serve_option(flag):
    """Choices and default declared for a basal-serve flag, or None."""
    parser = importlib.import_module("basal.server").parser()
    return next(((tuple(a.choices or ()), a.default) for a in parser._actions if flag in a.option_strings), None)


@functools.cache
def bench_flags():
    """Long options declared by the installed basal-bench parser."""
    try:
        bench = importlib.import_module("basal.bench")
        if callable(getattr(bench, "parser", None)):
            return _flags("basal.bench")
        tree = ast.parse(inspect.getsource(bench.main))
    except (ImportError, AttributeError, OSError, TypeError, SyntaxError):
        return frozenset()
    return frozenset(
        arg.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument"
        for arg in node.args
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("--")
    )
