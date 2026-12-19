from itertools import product

import pytest

from scripts import ci_plan

REPO = "owner/basal-ui"
COMMIT = "a" * 40
TREE = "b" * 40


def _run(**changes):
    return {
        "id": 1,
        "head_sha": COMMIT,
        "head_branch": "stage",
        "event": "push",
        "head_repository": {"full_name": REPO},
        "head_commit": {"tree_id": TREE},
        "status": "completed",
        "conclusion": "success",
        "updated_at": "2026-12-12T00:00:00Z",
        "run_attempt": 1,
        "html_url": "https://github.com/owner/basal-ui/actions/runs/1",
        **changes,
    }


def test_routine_matrix_covers_both_platforms_python_boundaries_and_engine_boundaries():
    plan = ci_plan.matrix(["v2.4.1", "v2.8.0", "v3.0.3"], exhaustive=False)
    cells = {(cell["os"], cell["python"], cell["engine"]) for cell in plan["include"]}
    assert cells == {
        ("ubuntu-latest", "3.10", "v2.4.1"),
        ("ubuntu-latest", "3.13", "v3.0.3"),
        ("macos-latest", "3.10", "v3.0.3"),
        ("macos-latest", "3.13", "v2.4.1"),
    }


def test_release_matrix_preserves_every_supported_engine_platform_and_python():
    releases = ci_plan.tested_releases()
    plan = ci_plan.matrix(releases, exhaustive=True)
    cells = {(cell["os"], cell["python"], cell["engine"]) for cell in plan["include"]}
    assert cells == set(product(("ubuntu-latest", "macos-latest"), ("3.10", "3.13"), releases))


def test_successful_stage_push_can_qualify_an_identical_tree():
    run = _run()
    assert ci_plan.reusable_run([run], REPO, COMMIT, TREE) == run


@pytest.mark.parametrize(
    "changes",
    [
        {"head_sha": "c" * 40},
        {"head_branch": "dev"},
        {"event": "pull_request"},
        {"head_repository": {"full_name": "fork/basal-ui"}},
        {"head_commit": {"tree_id": "d" * 40}},
        {"status": "queued", "conclusion": None},
        {"status": "in_progress", "conclusion": None},
        {"conclusion": "failure"},
        {"conclusion": "cancelled"},
        {"conclusion": "skipped"},
        {"conclusion": "timed_out"},
    ],
)
def test_incomplete_failed_or_unrelated_evidence_cannot_skip_release_validation(changes):
    assert ci_plan.reusable_run([_run(**changes)], REPO, COMMIT, TREE) is None


def test_newer_failed_rerun_revokes_an_older_success():
    old = _run()
    newer = _run(run_attempt=2, conclusion="failure", updated_at="2026-12-12T01:00:00Z")
    assert ci_plan.reusable_run([newer, old], REPO, COMMIT, TREE) is None


def test_missing_release_evidence_requires_full_validation():
    assert ci_plan.reusable_run([], REPO, COMMIT, TREE) is None


def test_changed_stage_tree_cannot_be_reused(monkeypatch):
    monkeypatch.setattr(ci_plan, "_gh", lambda endpoint: {"sha": COMMIT, "commit": {"tree": {"sha": "c" * 40}}})
    assert ci_plan.stage_evidence(REPO, TREE) is None


def test_newer_receipt_without_tree_identity_revokes_an_older_success():
    old = _run()
    newer = _run(run_attempt=2, head_commit={}, updated_at="2026-12-12T01:00:00Z")
    assert ci_plan.reusable_run([newer, old], REPO, COMMIT, TREE) is None


@pytest.mark.parametrize("exhaustive", [False, True])
def test_application_suite_runs_once_without_dropping_compatibility_cells(exhaustive):
    cells = ci_plan.matrix(ci_plan.tested_releases(), exhaustive)["include"]
    full = [cell for cell in cells if cell["suite"] == "full"]
    assert full == [{"os": "ubuntu-latest", "python": "3.13", "engine": ci_plan.tested_releases()[-1], "suite": "full"}]
    assert all(cell["suite"] == "compatibility" for cell in cells if cell not in full)


def test_unknown_suite_cannot_silently_run_a_smaller_test_set():
    with pytest.raises(ValueError, match="unknown CI suite"):
        ci_plan.test_arguments("misspelled")
