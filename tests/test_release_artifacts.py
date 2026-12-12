import hashlib
import io
import json
import tarfile
import zipfile

import pytest

from scripts import release_artifacts as artifacts
from tests.test_package_smoke import _distribution

REPO = "owner/repo"
COMMIT = "a" * 40
TREE = "b" * 40


def _qualified(tmp_path, monkeypatch):
    dist = _distribution(tmp_path)
    names = sorted(path.name for path in dist.iterdir())
    monkeypatch.setattr(artifacts, "_version", lambda: "0.2.0")
    monkeypatch.setattr(
        artifacts,
        "_git",
        lambda *args: "" if args[0] == "status" else TREE if args[-1] == "HEAD^{tree}" else COMMIT,
    )
    report = {
        "status": "passed",
        "version": "0.2.0",
        "engine": artifacts.engine_module.PINNED_RELEASE,
        "artifacts": names,
        "installs": {name: f"/private/{name}/site-packages/basal_ui/__init__.py" for name in names},
        "checks": ["wheel-sdist-install"],
    }
    return dist, report


def _verify(dist, manifest):
    return artifacts.verify(
        dist, manifest, repo=REPO, tree=TREE, engine=artifacts.engine_module.PINNED_RELEASE, version="0.2.0"
    )


def test_qualified_artifacts_survive_an_identical_tree_merge(tmp_path, monkeypatch):
    dist, report = _qualified(tmp_path, monkeypatch)
    manifest = artifacts.create(dist, report, repo=REPO)
    manifest["commit"] = "d" * 40
    verified = _verify(dist, manifest)
    assert verified["files"] == {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in dist.iterdir()}


@pytest.mark.parametrize("kind", ["wheel", "sdist"])
def test_changed_distribution_bytes_cannot_be_published(tmp_path, monkeypatch, kind):
    dist, report = _qualified(tmp_path, monkeypatch)
    manifest = artifacts.create(dist, report, repo=REPO)
    if kind == "wheel":
        with zipfile.ZipFile(next(dist.glob("*.whl")), "a") as archive:
            archive.writestr("unexpected.txt", "changed after qualification")
    else:
        path = next(dist.glob("*.tar.gz"))
        with tarfile.open(path) as source:
            entries = [(member, source.extractfile(member).read()) for member in source if member.isfile()]
        with tarfile.open(path, "w:gz") as target:
            for member, data in entries:
                target.addfile(member, io.BytesIO(data))
            member = tarfile.TarInfo("basal-ui-0.2.0/extra.txt")
            member.size = 7
            target.addfile(member, io.BytesIO(b"changed"))
    with pytest.raises(ValueError, match="qualified artifact bytes differ"):
        _verify(dist, manifest)


@pytest.mark.parametrize(
    "key,value",
    [("repo", "other/repo"), ("tree", "c" * 40), ("engine", "9.0.0"), ("version", "9.0.0"), ("commit", "short")],
)
def test_foreign_or_stale_artifact_identity_is_rejected(tmp_path, monkeypatch, key, value):
    dist, report = _qualified(tmp_path, monkeypatch)
    manifest = artifacts.create(dist, report, repo=REPO)
    manifest[key] = value
    with pytest.raises(ValueError):
        _verify(dist, manifest)


@pytest.mark.parametrize("failure", ["failed", "wheel-only", "dirty", "wrong-engine"])
def test_unqualified_build_cannot_produce_a_release_manifest(tmp_path, monkeypatch, failure):
    dist, report = _qualified(tmp_path, monkeypatch)
    if failure == "failed":
        report["status"] = "failed"
    elif failure == "wheel-only":
        report["installs"].pop(next(name for name in report["installs"] if name.endswith(".tar.gz")))
    elif failure == "dirty":
        monkeypatch.setattr(artifacts, "_git", lambda *_: " M basal_ui/app.py")
    else:
        report["engine"] = "9.0.0"
    with pytest.raises(ValueError):
        artifacts.create(dist, report, repo=REPO)


def test_manifest_cannot_reference_files_outside_the_distribution_directory(tmp_path, monkeypatch):
    dist, report = _qualified(tmp_path, monkeypatch)
    manifest = artifacts.create(dist, report, repo=REPO)
    name = next(name for name in manifest["files"] if name.endswith(".whl"))
    manifest["files"]["../" + name] = manifest["files"].pop(name)
    with pytest.raises(ValueError, match="filenames"):
        _verify(dist, manifest)


def test_publication_rejects_a_replacement_manifest_even_for_identical_source(tmp_path, monkeypatch, capsys):
    dist, report = _qualified(tmp_path, monkeypatch)
    manifest = artifacts.create(dist, report, repo=REPO)
    accepted_digest = artifacts.manifest_digest(manifest)
    manifest["commit"] = "d" * 40
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    with pytest.raises(SystemExit) as failure:
        artifacts.main(
            [
                "verify",
                "--dist",
                str(dist),
                "--manifest",
                str(path),
                "--repo",
                REPO,
                "--commit",
                COMMIT,
                "--tree",
                TREE,
                "--qualification-sha256",
                accepted_digest,
            ]
        )
    assert failure.value.code == 1
    assert "differs from common qualification" in capsys.readouterr().err
