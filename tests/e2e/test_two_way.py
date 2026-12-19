"""Two-way models (basal.json "two_way"; Engine 3.0) load as trained: basal-ui adds the reading each mode needs, and
the modes that would read such a model one way say so."""

import os

import pytest

from basal_ui import engine
from tests.e2e import test_pages
from tests.e2e.support import CHOICE
from tests.e2e.test_load_options import options_of, restore_model

LLAMA = ("BASAL_E2E_TWO_WAY_LLAMA", "Remek/basal-3.0-mini-MLX-8bit")  # the MLX Metal forward on Apple Silicon
GEMMA = ("BASAL_E2E_TWO_WAY_GEMMA", "Remek/basal-omni-2.0-nano")  # the Engine's own forward

pytestmark = pytest.mark.skipif(
    not engine.feature("two_way"), reason="the installed Engine reads no two-way models (needs 3.0)"
)

browser = test_pages.browser  # pytest fixtures shared with test_pages
page = test_pages.page


def two_way_model(ui, env, default):
    """The two-way variant named by `env` (by default `default`) when it is on disk."""
    model_id = os.environ.get(env, default)
    row = next((m for m in ui.get("/api/models")["models"] if m["id"] == model_id), None)
    if row is None or not row["downloaded"]:
        pytest.skip(f"{model_id} is not downloaded: download it or set {env}")
    return row


def assert_answers_two_ways(ui, model_id, mode):
    """The plain load runs in `mode`, the child reports the model's two-way reading with no calibration warning, and
    a Decision comes back certified. -> the loaded model row."""
    m = ui.load(model_id)
    command = m["command"]
    assert command[command.index("--mode") + 1] == mode
    assert m["entry"].get("two_way") and not m["entry"].get("calibration_warning")
    answer = ui.decide(model_id, CHOICE)["answers"]["dept"]
    assert answer["choice"] in CHOICE["questions"]["dept"]["criteria"]
    assert answer.get("calibration") != "unvalidated"
    return m


def test_a_two_way_llama_port_is_read_by_the_mlx_metal_forward(ui, hardware):
    if hardware["platform"] != "apple" or "mlx" not in hardware["engines"]:
        pytest.skip("--mode mlx with the Metal forward needs Apple Silicon with basal-engine[mlx]")
    model_id = two_way_model(ui, *LLAMA)["id"]
    modes = {m["mode"]: m for m in options_of(ui, model_id)["modes"]}
    assert modes["mlx"]["available"] and modes["mlx"]["default"]
    assert not modes["mps"]["available"] and not modes["eager"]["available"]  # the MLX port in another format
    assert options_of(ui, model_id)["options"]["mlx_forward"] == "metal"  # the dialog shows what the load uses
    with restore_model(ui, model_id):
        loaded = assert_answers_two_ways(ui, model_id, "mlx")
        assert loaded["command"][loaded["command"].index("--mlx-forward") + 1] == "metal"
        shipped = ui.get("/api/calibrations", params={"id": model_id})["shipped"]  # the Metal engine's own file
        assert shipped["file"].endswith("CALIBRATION.mlx.metal.json") and shipped["thresholds"], shipped
        # the user's one-way forward is refused by name before a child starts; the running child stays as it is
        refused = ui.detail("POST", "/api/restart", {"id": model_id, "options": {"mlx_forward": "mlx-lm"}}, 400)
        assert "a two-way Llama model is read as trained with --mlx-forward metal" in refused
        assert ui.model(model_id)["command"] == loaded["command"]


def test_a_two_way_gemma_model_is_read_by_the_engines_own_forward(ui, hardware):
    if hardware["platform"] != "apple":
        pytest.skip("checked on Apple Silicon, where the Engine's default mode would read it one way")
    model_id = two_way_model(ui, *GEMMA)["id"]
    modes = {m["mode"]: m for m in options_of(ui, model_id)["modes"]}
    assert modes["eager"]["available"] and modes["eager"]["default"]
    assert modes["mlx"]["reason_code"] == modes["mps"]["reason_code"] == "two_way_gemma"
    with restore_model(ui, model_id):
        loaded = assert_answers_two_ways(ui, model_id, "eager")
        assert loaded["entry"]["device"] == "mps"  # the Engine's own choice: basal-ui passes no --device
        for mode in ("mlx", "mps"):  # basal-ui refuses them before a child starts: each reads the model one way
            refused = ui.detail("POST", "/api/load", {"id": model_id, "options": {"mode": mode}}, 400)
            assert "a two-way Gemma 4 model is read as trained by --mode eager" in refused


def test_the_load_dialog_shows_the_reading_a_two_way_model_loads_with(page, ui, hardware):
    """The Load options dialog opens on the default mode with the option the load will use, so that Load sends it."""
    if hardware["platform"] != "apple" or "mlx" not in hardware["engines"]:
        pytest.skip("--mode mlx with the Metal forward needs Apple Silicon with basal-engine[mlx]")
    model_id = two_way_model(ui, *LLAMA)["id"]
    page.evaluate("id => openLoadOptions(id)", model_id)
    test_pages.sync_api.expect(page.locator("#opt-mlx_forward")).to_have_value("metal")
