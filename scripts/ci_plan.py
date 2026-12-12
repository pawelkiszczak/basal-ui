"""Choose routine coverage, exhaustive release coverage, or verified stage-tree reuse."""

import ast
import json
import os
import subprocess
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
    return {"include": [dict(zip(("os", "python", "engine"), cell, strict=True)) for cell in cells]}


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
    return latest["html_url"]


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


def main():
    event, branch = os.environ["GITHUB_EVENT_NAME"], os.environ["GITHUB_REF_NAME"]
    reuse = None
    if event == "push" and branch == "main":
        tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], text=True, cwd=ROOT).strip()
        reuse = stage_evidence(os.environ["GITHUB_REPOSITORY"], tree)
    exhaustive = event == "push" and branch in ("stage", "main")
    releases = tested_releases()
    plan = matrix(releases, exhaustive)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print("matrix=" + json.dumps(plan), file=output)
        print("reused=" + str(bool(reuse)).lower(), file=output)
        print("pinned=" + releases[-1], file=output)
    summary = (
        f"Reusing exhaustive stage validation of the identical Git tree: {reuse}"
        if reuse
        else ("Running exhaustive release compatibility." if exhaustive else "Running representative PR compatibility.")
    )
    print(summary)
    if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary_path, "a") as output:
            print(summary, file=output)


if __name__ == "__main__":
    main()
