import json

import pytest

from scripts import release_gate as gate

COMMIT = "a" * 40
TREE = "b" * 40


def _report(profile="cpu", outcome="PASS", proof=True):
    proof_data = {
        "profile": profile,
        "mode": {"cpu": "eager", "mlx": "mlx", "cuda": "eager"}[profile],
        "device": profile,
        "model": "cached/model",
        "revision": "c" * 40,
        "decisions": 1,
        "child_processes_after_shutdown": [],
    }
    return {
        "schema": 2,
        "kind": "hardware",
        "repo": "owner/repo",
        "commit": COMMIT,
        "tree": TREE,
        "engine": gate.engine.PINNED_RELEASE,
        "profile": profile,
        "python": "3.13",
        "platform": "Darwin test-host",
        "common": {"commit": "d" * 40, "sha256": "e" * 64},
        "suites": {
            "e2e": {
                "cases": {
                    gate.NATIVE: {"outcome": outcome},
                    gate.ATTACHED: {"outcome": "PASS"},
                    gate.FINETUNE: {"outcome": "PASS"},
                    "tests/e2e/test_sample.py::test_hardware": {"outcome": "PASS"},
                },
                "counts": {
                    "pass": 4 if outcome == "PASS" else 3,
                    "skip": 0,
                    "fail": 1 if outcome == "FAIL" else 0,
                },
            },
        },
        "waivers": {},
        "native_proof": proof_data if proof else None,
        "commands": [{"returncode": 0}],
        "result": "PASS",
    }


def _common_report(result="PASS"):
    return {
        "schema": 2,
        "kind": "common",
        "repo": "owner/repo",
        "commit": "d" * 40,
        "tree": TREE,
        "engine": gate.engine.PINNED_RELEASE,
        "result": result,
        "suites": {
            "unit": {
                "cases": {"tests/test_sample.py::test_pass": {"outcome": "PASS"}},
                "counts": {"pass": 1, "skip": 0, "fail": 0},
            },
            "e2e": {
                "cases": {f"{path}::test_pass": {"outcome": "PASS"} for path in gate.COMMON_E2E},
                "counts": {"pass": 2, "skip": 0, "fail": 0},
            },
        },
        "commands": [{"returncode": 0} for _ in range(5)],
        "package": {
            "status": "passed",
            "engine": gate.engine.PINNED_RELEASE,
            "artifacts": ["basal_ui-1.0.0-py3-none-any.whl", "basal_ui-1.0.0.tar.gz"],
            "installs": {
                "basal_ui-1.0.0-py3-none-any.whl": "wheel",
                "basal_ui-1.0.0.tar.gz": "sdist",
            },
            "checks": ["wheel-sdist-install"],
        },
        "manifest": {
            "schema": 1,
            "repo": "owner/repo",
            "commit": "d" * 40,
            "tree": TREE,
            "engine": gate.engine.PINNED_RELEASE,
            "version": "1.0.0",
            "files": {"basal_ui-1.0.0-py3-none-any.whl": "a" * 64, "basal_ui-1.0.0.tar.gz": "b" * 64},
        },
    }


def _raises(report, **kwargs):
    with pytest.raises(ValueError):
        gate.validate_report(report, **kwargs)


def test_report_validator_accepts_complete_profile_evidence():
    assert gate.validate_report(_report())["profile"] == "cpu"


def test_hardware_receipt_binds_common_receipt_and_requires_digest():
    receipt = gate._receipt_payload(_report())
    assert receipt["schema"] == 2
    assert receipt["common"] == _report()["common"]
    assert gate.validate_report(receipt)
    for field, value in (("commit", "not-a-sha"), ("sha256", "bad")):
        broken = gate._receipt_payload(_report())
        broken["common"][field] = value
        _raises(broken)


def test_report_validator_rejects_foreign_commit_and_profile():
    report = _report()
    report["commit"] = "d" * 40
    _raises(report, commit=COMMIT)
    report = _report("mlx")
    report["native_proof"]["profile"] = "cpu"
    _raises(report)


def test_report_validator_preserves_skips_for_cross_profile_accounting():
    _raises(_report(proof=False))
    report = _report()
    report["suites"]["e2e"]["cases"]["tests/e2e/test_sample.py::test_hardware"] = {
        "outcome": "SKIP",
        "reason": "hardware missing",
    }
    report["suites"]["e2e"]["counts"] = {"pass": 3, "skip": 1, "fail": 0}
    assert gate.validate_report(report)


def test_report_validator_requires_all_lifecycle_cases():
    report = _report()
    del report["suites"]["e2e"]["cases"][gate.ATTACHED]
    report["suites"]["e2e"]["counts"] = {"pass": 3, "skip": 0, "fail": 0}
    _raises(report)


def test_failed_incomplete_suite_preserves_error_details_in_receipt():
    report = _report()
    report["suites"]["e2e"] = {
        "error": "collection/JUnit evidence incomplete",
        "cases": {},
        "counts": {"pass": 0, "skip": 0, "fail": 0},
    }
    _raises(report)
    report.update(result="FAIL", failure="pytest collection did not complete", native_proof=None)
    receipt = gate._receipt_payload(report)
    assert receipt["suites"]["e2e"]["error"] == "collection/JUnit evidence incomplete"
    assert gate.validate_report(report)
    assert gate.validate_report(receipt)


def test_common_report_requires_exact_browser_files_and_package_manifest():
    report = _common_report()
    receipt = gate._common_receipt(report)
    assert set(receipt["suites"]["unit"]) == {"counts", "sha256"}
    assert gate.validate_common_report(receipt)
    report["suites"]["e2e"]["cases"]["tests/e2e/test_unrelated.py::test_pass"] = {"outcome": "PASS"}
    report["suites"]["e2e"]["counts"]["pass"] += 1
    with pytest.raises(ValueError, match="collection"):
        gate.validate_common_report(report)


def test_report_validator_rejects_counts_that_do_not_match_cases():
    report = _report()
    report["suites"]["e2e"]["counts"]["pass"] = 0
    _raises(report)


def test_report_validator_accepts_only_explicit_conditional_skip_waivers():
    node = "tests/e2e/test_calibration.py::test_conformal_and_kept_thresholds_on_real_model"
    report = _report()
    report["suites"]["e2e"]["cases"][node] = {"outcome": "SKIP", "reason": "not applicable"}
    report["suites"]["e2e"]["counts"] = {"pass": 4, "skip": 1, "fail": 0}
    report["waivers"] = {node: "No cached calibration model on this host"}
    assert gate.validate_report(report)
    report["waivers"][node] = " "
    _raises(report)


def test_hardware_report_rejects_common_browser_tests():
    report = _report()
    node = "tests/e2e/test_toasts.py::test_common"
    report["suites"]["e2e"]["cases"][node] = {"outcome": "PASS"}
    report["suites"]["e2e"]["counts"]["pass"] += 1
    with pytest.raises(ValueError, match="includes common browser tests"):
        gate.validate_report(report)


def test_junit_requires_exact_nonempty_collection_and_counts_skips(tmp_path):
    junit = tmp_path / "results.xml"
    collected = tmp_path / "collected.json"
    node = "tests/test_sample.py::test_one"
    junit.write_text('<testsuite><testcase classname="tests.test_sample" name="test_one" /></testsuite>')
    collected.write_text(json.dumps([node]))
    assert gate._junit(junit, collected)[node]["outcome"] == "PASS"
    collected.write_text("[]")
    with pytest.raises(ValueError):
        gate._junit(junit, collected)
    collected.write_text(json.dumps([node, "tests/test_sample.py::test_missing"]))
    with pytest.raises(ValueError):
        gate._junit(junit, collected)


def test_junit_preserves_skip_reason_and_rejects_duplicate_or_partial_cases(tmp_path):
    junit, collected = tmp_path / "results.xml", tmp_path / "collected.json"
    node = "tests/test_sample.py::test_one"
    junit.write_text(
        '<testsuite><testcase classname="tests.test_sample" name="test_one">'
        '<skipped message=" device absent " /></testcase></testsuite>'
    )
    collected.write_text(json.dumps([node]))
    assert gate._junit(junit, collected)[node] == {"outcome": "SKIP", "reason": " device absent "}
    junit.write_text(
        '<testsuite><testcase classname="tests.test_sample" name="test_one" />'
        '<testcase classname="tests.test_sample" name="test_one" /></testsuite>'
    )
    with pytest.raises(ValueError):
        gate._junit(junit, collected)


def test_junit_rejects_missing_blank_or_duplicate_skip_reasons(tmp_path):
    junit, collected = tmp_path / "results.xml", tmp_path / "collected.json"
    collected.write_text(json.dumps(["tests/test_sample.py::test_one"]))
    for skipped in (
        "<skipped />",
        '<skipped message="   " />',
        '<skipped message="first" /><skipped message="second" />',
    ):
        junit.write_text(
            f'<testsuite><testcase classname="tests.test_sample" name="test_one">{skipped}</testcase></testsuite>'
        )
        with pytest.raises(ValueError):
            gate._junit(junit, collected)


def test_common_latest_failure_and_github_tree_mismatch_revoke_success(monkeypatch):
    source = "d" * 40
    statuses = [
        {"context": gate.COMMON_CONTEXT, "state": "success", "created_at": "2026-01-01T00:00:00Z"},
        {"context": gate.COMMON_CONTEXT, "state": "pending", "created_at": "2026-01-02T00:00:00Z"},
    ]
    monkeypatch.setattr(gate, "_commit_tree", lambda *_: TREE)
    monkeypatch.setattr(gate, "_all_pages", lambda *_: statuses)
    with pytest.raises(ValueError, match="latest common status"):
        gate._validate_common_reference("owner/repo", {"commit": source, "sha256": "e" * 64})
    report = _common_report()
    receipt = gate._common_receipt(report)
    comment = {
        "id": 5,
        "body": f"{gate.COMMON_MARKER}\n```json\n{json.dumps(receipt)}\n```",
        "user": {"login": "operator"},
    }
    statuses[:] = [
        {
            "context": gate.COMMON_CONTEXT,
            "state": "success",
            "creator": {"login": "operator"},
            "target_url": f"https://github.com/owner/repo/commit/{source}#commitcomment-5",
        }
    ]
    monkeypatch.setattr(gate, "_commit_tree", lambda *_: "f" * 40)
    monkeypatch.setattr(gate, "_all_comments", lambda *_: [comment])
    with pytest.raises(ValueError, match="common report tree"):
        gate._validate_common_reference("owner/repo", {"commit": source, "sha256": gate._canonical_digest(receipt)})
    monkeypatch.setattr(gate, "_commit_tree", lambda *_: TREE)
    with pytest.raises(ValueError, match="digest differs"):
        gate._validate_common_reference("owner/repo", {"commit": source, "sha256": "e" * 64})


def test_latest_failure_overrides_older_success():
    statuses = [
        {"context": gate.CONTEXT.format("cpu"), "state": "success", "created_at": "2026-01-01T00:00:00Z"},
        {"context": gate.CONTEXT.format("cpu"), "state": "failure", "created_at": "2026-01-02T00:00:00Z"},
    ]
    assert gate._latest_status(statuses, gate.CONTEXT.format("cpu"))["state"] == "failure"


def test_latest_release_ci_prefers_a_newer_rerun_of_an_older_run():
    runs = [
        {
            "run_number": 55,
            "run_attempt": 1,
            "updated_at": "2026-11-01T00:00:00Z",
            "status": "completed",
            "conclusion": "success",
        },
        {
            "run_number": 42,
            "run_attempt": 2,
            "updated_at": "2026-11-02T00:00:00Z",
            "status": "completed",
            "conclusion": "failure",
        },
    ]
    assert gate._latest_run(runs)["conclusion"] == "failure"
    runs[1].update(run_attempt=3, updated_at="2026-11-03T00:00:00Z", status="in_progress", conclusion=None)
    assert gate._latest_run(runs)["status"] == "in_progress"
    runs[1]["updated_at"] = runs[0]["updated_at"]
    assert gate._latest_run(runs)["run_attempt"] == 3


def test_verify_returns_exact_run_and_qualified_manifest_digest(monkeypatch):
    calls = []
    seen = []

    def gh(repo, endpoint):
        calls.append((repo, endpoint))
        if endpoint == f"repos/owner/repo/commits/{COMMIT}":
            return {"sha": COMMIT, "commit": {"tree": {"sha": TREE}}}
        return {
            "workflow_runs": [
                {
                    "id": 123,
                    "head_sha": COMMIT,
                    "head_branch": "main",
                    "event": "push",
                    "status": "completed",
                    "conclusion": "success",
                    "run_number": 1,
                    "updated_at": "2026-11-02T00:00:00Z",
                }
            ]
        }

    monkeypatch.setattr(gate, "_issues_block", lambda *_: None)
    monkeypatch.setattr(gate, "_gh", gh)

    def validate_profiles(repo, commit, expected_tree, common_output):
        seen.append(expected_tree)
        common_output["receipt"] = {"manifest": {"files": {}}}

    monkeypatch.setattr(gate, "_validate_profiles", validate_profiles)
    from scripts import release_artifacts

    monkeypatch.setattr(release_artifacts, "manifest_digest", lambda manifest: "f" * 64)
    result = gate.verify(COMMIT, "owner/repo")
    assert result["run"]["id"] == result["run_id"] == 123
    assert result["tree"] == TREE
    assert result["manifest_sha256"] == "f" * 64
    assert sum(endpoint == f"repos/owner/repo/commits/{COMMIT}" for _, endpoint in calls) == 1
    assert seen == [TREE]


def test_submit_can_publish_negative_evidence_while_release_blocker_is_open(tmp_path, monkeypatch):
    report = _report()
    report.update(result="FAIL", failure="native profile inference failed", native_proof=None)
    report["suites"]["e2e"]["cases"][gate.NATIVE] = {"outcome": "FAIL", "reason": "inference error"}
    report["suites"]["e2e"]["counts"] = {"pass": 3, "skip": 0, "fail": 1}
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    posts = []

    def gh(_repo, endpoint, method="GET", data=None):
        posts.append((endpoint, method, data))
        return {"html_url": "https://github.com/owner/repo/commit/test#commitcomment-1"}

    def git(*args):
        if args == ("rev-parse", "HEAD"):
            return COMMIT
        if args == ("rev-parse", "HEAD^{tree}"):
            return TREE
        return ""

    monkeypatch.setattr(gate, "_clean", lambda: True)
    monkeypatch.setattr(gate, "_git", git)
    monkeypatch.setattr(gate, "_repo_slug", lambda _url: "owner/repo")
    monkeypatch.setattr(gate, "_gh", gh)
    monkeypatch.setattr(gate, "_issues_block", lambda *_: pytest.fail("submit must not check publication blockers"))

    gate.submit(path, "owner/repo")

    assert posts[-1][2]["state"] == "failure"


def test_profile_verification_requires_matching_receipt_and_equal_collections(monkeypatch):
    reports = [_report(profile) for profile in gate.PROFILES]
    comments = []
    statuses = []
    waived = "tests/e2e/test_calibration.py::test_conformal_and_kept_thresholds_on_real_model"
    for index, report in enumerate(reports, 1):
        report["suites"]["e2e"]["cases"][waived] = {"outcome": "SKIP", "reason": "model unavailable"}
        report["suites"]["e2e"]["counts"] = {"pass": 4, "skip": 1, "fail": 0}
        report["waivers"] = {waived: "Calibration model not cached on this profile"}
        body = f"{gate.MARKER}\n```json\n{json.dumps(gate._receipt_payload(report))}\n```"
        comments.append({"id": index, "body": body, "user": {"login": "operator"}})
        statuses.insert(
            0,
            {
                "context": gate.CONTEXT.format(report["profile"]),
                "state": "success",
                "creator": {"login": "operator"},
                "target_url": f"https://github.com/owner/repo/commit/{COMMIT}#commitcomment-{index}",
            },
        )

    def gh(_repo, endpoint):
        return statuses if "/statuses?" in endpoint else []

    monkeypatch.setattr(gate, "_validate_common_reference", lambda *_: {"tree": TREE})

    monkeypatch.setattr(gate, "_gh", gh)
    monkeypatch.setattr(gate, "_all_comments", lambda *_: comments)
    assert set(gate._validate_profiles("owner/repo", COMMIT, expected_tree=TREE)) == set(gate.PROFILES)

    reports[0]["tree"] = "f" * 40
    comments[0]["body"] = f"{gate.MARKER}\n```json\n{json.dumps(gate._receipt_payload(reports[0]))}\n```"
    with pytest.raises(ValueError, match="report tree does not match"):
        gate._validate_profiles("owner/repo", COMMIT, expected_tree=TREE)
    reports[0]["tree"] = TREE
    comments[0]["body"] = f"{gate.MARKER}\n```json\n{json.dumps(gate._receipt_payload(reports[0]))}\n```"

    reports[2]["tree"] = "f" * 40
    comments[2]["body"] = f"{gate.MARKER}\n```json\n{json.dumps(gate._receipt_payload(reports[2]))}\n```"
    with pytest.raises(ValueError, match="different commit trees"):
        gate._validate_profiles("owner/repo", COMMIT)
    reports[2]["tree"] = TREE
    comments[2]["body"] = f"{gate.MARKER}\n```json\n{json.dumps(gate._receipt_payload(reports[2]))}\n```"

    reports[1]["suites"]["e2e"]["cases"].pop("tests/e2e/test_sample.py::test_hardware")
    reports[1]["suites"]["e2e"]["counts"] = {"pass": 3, "skip": 1, "fail": 0}
    comments[1]["body"] = f"{gate.MARKER}\n```json\n{json.dumps(gate._receipt_payload(reports[1]))}\n```"
    with pytest.raises(ValueError, match="collections differ"):
        gate._validate_profiles("owner/repo", COMMIT)


def test_profile_verification_rejects_globally_uncovered_nonwaivable_skips(monkeypatch):
    reports = [_report(profile) for profile in gate.PROFILES]
    comments, statuses = [], []
    for index, report in enumerate(reports, 1):
        cases = report["suites"]["e2e"]["cases"]
        cases["tests/e2e/test_sample.py::test_hardware"] = {"outcome": "SKIP", "reason": "feature missing"}
        report["suites"]["e2e"]["counts"] = {"pass": 3, "skip": 1, "fail": 0}
        comments.append(
            {
                "id": index,
                "body": f"{gate.MARKER}\n```json\n{json.dumps(gate._receipt_payload(report))}\n```",
                "user": {"login": "operator"},
            }
        )
        statuses.append(
            {
                "context": gate.CONTEXT.format(report["profile"]),
                "state": "success",
                "creator": {"login": "operator"},
                "target_url": f"https://github.com/owner/repo/commit/{COMMIT}#commitcomment-{index}",
            }
        )

    monkeypatch.setattr(gate, "_gh", lambda _repo, endpoint: statuses if "/statuses?" in endpoint else [])
    monkeypatch.setattr(gate, "_validate_common_reference", lambda *_: {"tree": TREE})
    monkeypatch.setattr(gate, "_all_comments", lambda *_: comments)
    with pytest.raises(ValueError, match="never passed or explicitly waived"):
        gate._validate_profiles("owner/repo", COMMIT)


def test_common_qualification_preserves_conditional_unit_skips():
    report = _common_report()
    report["suites"]["unit"]["cases"]["tests/test_optional.py::test_feature"] = {
        "outcome": "SKIP",
        "reason": "optional platform dependency unavailable",
    }
    report["suites"]["unit"]["counts"] = {"pass": 1, "skip": 1, "fail": 0}
    assert gate.validate_common_report(gate._common_receipt(report))


@pytest.mark.parametrize("present", [("cpu", "mlx"), ("mlx", "cuda"), ("cpu", "cuda")])
def test_profile_verification_accepts_any_two_of_three_passing_profiles(monkeypatch, present):
    comments, statuses = [], []
    for index, profile in enumerate(present, 1):
        report = _report(profile)
        body = f"{gate.MARKER}\n```json\n{json.dumps(gate._receipt_payload(report))}\n```"
        comments.append({"id": index, "body": body, "user": {"login": "operator"}})
        statuses.append(
            {
                "context": gate.CONTEXT.format(profile),
                "state": "success",
                "creator": {"login": "operator"},
                "target_url": f"https://github.com/owner/repo/commit/{COMMIT}#commitcomment-{index}",
            }
        )

    monkeypatch.setattr(gate, "_gh", lambda _repo, endpoint: statuses if "/statuses?" in endpoint else [])
    monkeypatch.setattr(gate, "_validate_common_reference", lambda *_: {"tree": TREE})
    monkeypatch.setattr(gate, "_all_comments", lambda *_: comments)
    assert set(gate._validate_profiles("owner/repo", COMMIT, expected_tree=TREE)) == set(present)


def test_profile_verification_rejects_fewer_than_two_profiles_or_any_failed_third_profile(monkeypatch):
    def make_entry(profile, index, state="success"):
        report = _report(profile)
        body = f"{gate.MARKER}\n```json\n{json.dumps(gate._receipt_payload(report))}\n```"
        comment = {"id": index, "body": body, "user": {"login": "operator"}}
        status = {
            "context": gate.CONTEXT.format(profile),
            "state": state,
            "creator": {"login": "operator"},
            "target_url": f"https://github.com/owner/repo/commit/{COMMIT}#commitcomment-{index}",
        }
        return comment, status

    monkeypatch.setattr(gate, "_validate_common_reference", lambda *_: {"tree": TREE})

    c1, s1 = make_entry("mlx", 1)
    monkeypatch.setattr(gate, "_gh", lambda _repo, endpoint: [s1] if "/statuses?" in endpoint else [])
    monkeypatch.setattr(gate, "_all_comments", lambda *_: [c1])
    with pytest.raises(ValueError, match="need at least 2 of 3 hardware profiles"):
        gate._validate_profiles("owner/repo", COMMIT, expected_tree=TREE)

    c2, s2 = make_entry("cpu", 2)
    c3, s3 = make_entry("cuda", 3, state="failure")
    monkeypatch.setattr(gate, "_gh", lambda _repo, endpoint: [s1, s2, s3] if "/statuses?" in endpoint else [])
    monkeypatch.setattr(gate, "_all_comments", lambda *_: [c1, c2, c3])
    with pytest.raises(ValueError, match="latest cuda status is not successful"):
        gate._validate_profiles("owner/repo", COMMIT, expected_tree=TREE)


def test_verify_cli_writes_github_output_key_value_lines(tmp_path, monkeypatch):
    output = tmp_path / "github_output"
    output.write_text("existing=1\n", encoding="utf-8")
    monkeypatch.setattr(
        gate,
        "verify",
        lambda commit, repo, branch, sha: {
            "run": {"id": 987},
            "run_id": 987,
            "tree": TREE,
            "manifest_sha256": "f" * 64,
        },
    )
    assert gate.main(["verify", "--commit", COMMIT, "--repo", "owner/repo", "--github-output", str(output)]) == 0
    assert output.read_text(encoding="utf-8") == (f"existing=1\nrun_id=987\ntree={TREE}\nmanifest_sha256={'f' * 64}\n")
