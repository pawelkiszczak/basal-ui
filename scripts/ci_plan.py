"""Choose routine coverage, exhaustive release coverage, or verified stage-tree reuse."""

import argparse
import ast
import json
import os
import subprocess
import sys
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Repeat actual Engine/CLI, host process and filesystem contracts, not the whole application suite.
# Explicit node IDs fail collection if a contract is renamed; there is no heuristic deselection fallback.
COMPATIBILITY_TARGETS = (
    "tests/test_engine_gate.py",
    "tests/test_ui_engine_features.py",
    "tests/test_ui_options.py",
    "tests/test_ui_backends.py",
    "tests/test_ui_addons.py",
    "tests/test_ui_hardware.py",
    "tests/test_ui_jobs.py",
    "tests/test_ui_settings.py",
    "tests/test_ui_gateway.py",
    "tests/test_ui_batch.py::test_batch_answers_every_line_and_serves_the_rows_and_the_file",
    "tests/test_ui_batch.py::test_cancelling_a_batch_stops_basal_run_and_writes_no_output",
    "tests/test_ui_batch.py::test_installed_engine_resumes_after_cancel",
    "tests/test_ui_batch.py::test_batch_presets_api_lists_engine_names",
    "tests/test_ui_batch.py::test_preset_materializes_native_requests_and_preserves_source",
    "tests/test_ui_batch.py::test_deep_batch_reaches_fake_child_via_native_cli",
    "tests/test_ui_bench.py::test_load_test_and_determinism_check_against_the_model",
    "tests/test_ui_bench.py::test_identity_arguments_pass_native_parser",
    "tests/test_ui_bench.py::test_bench_flag_probe_reads_installed_parser_declarations",
    "tests/test_ui_calibration.py::test_shipped_calibration_resolution_uses_preset_and_layout",
    "tests/test_ui_calibration.py::test_a_two_way_model_reads_the_calibration_file_of_the_engine_that_reads_it",
    "tests/test_ui_calibration.py::test_keep_options_checks_file_identity_orders_and_engine",
    "tests/test_ui_calibration.py::test_a_file_fitted_on_a_cache_snapshot_belongs_to_the_served_repo",
    "tests/test_ui_finetune.py::test_native_input_validation_and_immutable_snapshot",
    "tests/test_ui_app.py::test_real_subprocess_answers_through_the_playground_and_records_the_decision",
    "tests/test_ui_schedules.py::test_route_to_real_batch_history_and_usage",
    "tests/test_ui_comparison.py::test_batch_real_subprocess_preflight_and_accounting",
    "tests/test_ui_runtimes.py::test_provider_import_before_memory_does_not_cycle",
    "tests/test_ui_runtimes.py::test_sglang_module_can_be_imported_before_memory",
    "tests/test_ui_runtimes.py::test_provider_can_import_before_memory",
)


def test_arguments(suite):
    if suite == "full":
        return ["tests", "--ignore=tests/e2e"]
    if suite == "compatibility":
        return list(COMPATIBILITY_TARGETS)
    raise ValueError(f"unknown CI suite: {suite}")


def tested_releases():
    module = ast.parse((ROOT / "basal_ui/engine.py").read_text())
    for node in module.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "TESTED_RELEASES" for target in node.targets
        ):
            releases = ast.literal_eval(node.value)
            if not releases or not all(isinstance(release, str) for release in releases):
                break
            return ["v" + release for release in releases]
    raise ValueError("Engine TESTED_RELEASES must be a nonempty sequence of versions")


def matrix(releases, exhaustive):
    if exhaustive:
        cells = product(("ubuntu-latest", "macos-latest"), ("3.10", "3.13"), releases)
    else:
        cells = (
            ("ubuntu-latest", "3.10", releases[0]),
            ("ubuntu-latest", "3.13", releases[-1]),
            ("macos-latest", "3.10", releases[-1]),
            ("macos-latest", "3.13", releases[0]),
        )
    primary = ("ubuntu-latest", "3.13", releases[-1])
    return {
        "include": [
            {
                **dict(zip(("os", "python", "engine"), cell, strict=True)),
                "suite": "full" if cell == primary else "compatibility",
            }
            for cell in cells
        ]
    }


def reusable_run(runs, repo, commit, tree):
    """A newer failed/pending rerun revokes reuse of an older success."""
    exact = [
        run
        for run in runs
        if run.get("head_sha") == commit
        and run.get("head_branch") == "stage"
        and run.get("event") == "push"
        and run.get("head_repository", {}).get("full_name") == repo
    ]
    if not exact:
        return None
    latest = max(
        exact,
        key=lambda run: (run.get("updated_at", ""), run.get("run_attempt", 0), run.get("id", 0)),
    )
    if (
        latest.get("status") != "completed"
        or latest.get("conclusion") != "success"
        or latest.get("head_commit", {}).get("tree_id") != tree
    ):
        return None
    return latest


def _gh(endpoint):
    result = subprocess.run(["gh", "api", endpoint], text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def stage_evidence(repo, tree):
    stage = _gh(f"repos/{repo}/commits/stage")
    if stage["commit"]["tree"]["sha"] != tree:
        return None
    commit = stage["sha"]
    endpoint = (
        f"repos/{repo}/actions/workflows/release-ci.yml/runs?head_sha={commit}&branch=stage&event=push&per_page=100"
    )
    runs = []
    page = 1
    while True:
        part = _gh(f"{endpoint}&page={page}")["workflow_runs"]
        runs.extend(part)
        if len(part) < 100:
            return reusable_run(runs, repo, commit, tree)
        page += 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("full", "compatibility"))
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.suite:
        extra = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] else args.pytest_args
        return subprocess.call([sys.executable, "-m", "pytest", "-q", *test_arguments(args.suite), *extra], cwd=ROOT)
    if args.pytest_args:
        parser.error("pytest arguments require --suite")
    event, branch = os.environ["GITHUB_EVENT_NAME"], os.environ["GITHUB_REF_NAME"]
    reuse = None
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], text=True, cwd=ROOT).strip()
    if event == "push" and branch == "main":
        reuse = stage_evidence(os.environ["GITHUB_REPOSITORY"], tree)
    exhaustive = event == "push" and branch in ("stage", "main")
    releases = tested_releases()
    plan = matrix(releases, exhaustive)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print("matrix=" + json.dumps(plan), file=output)
        print("reused=" + str(bool(reuse)).lower(), file=output)
        print("pinned=" + releases[-1], file=output)
        print("tree=" + tree, file=output)
        print("source_run_id=" + (str(reuse["id"]) if reuse else ""), file=output)
    summary = (
        f"Reusing stage compatibility and qualified artifacts for the identical Git tree: {reuse['html_url']}"
        if reuse
        else ("Running exhaustive release compatibility." if exhaustive else "Running representative PR compatibility.")
    )
    print(summary)
    if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary_path, "a") as output:
            print(summary, file=output)


if __name__ == "__main__":
    raise SystemExit(main())
