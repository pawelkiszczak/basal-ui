"""Bind qualified release distributions to source identity and verify their exact bytes."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from basal_ui import engine as engine_module

from .package_smoke import ROOT, validate_artifacts


def manifest_digest(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _version():
    match = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M)
    if match is None:
        raise ValueError("project version is missing")
    return match.group(1)


def validate_manifest(manifest, *, repo, tree, engine, version=None):
    """Validate source identity and a closed set of wheel/sdist byte digests."""
    if not isinstance(manifest, dict) or manifest.get("schema") != 1:
        raise ValueError("unsupported release artifact manifest")
    for key in ("commit", "tree"):
        if not re.fullmatch(r"[0-9a-f]{40}", str(manifest.get(key, ""))):
            raise ValueError(f"manifest {key} must be a full Git SHA")
    for key, expected in (("repo", repo), ("tree", tree), ("engine", engine)):
        if manifest.get(key) != expected:
            raise ValueError(f"release artifact {key} differs from accepted qualification")
    if not isinstance(manifest.get("version"), str) or not manifest["version"].strip():
        raise ValueError("manifest version is missing")
    if version is not None and manifest["version"] != version:
        raise ValueError("release artifact version differs from project version")
    files = manifest.get("files")
    if not isinstance(files, dict) or len(files) != 2:
        raise ValueError("manifest must identify exactly one wheel and sdist")
    if any(
        not isinstance(name, str)
        or Path(name).name != name
        or "\\" in name
        or not re.fullmatch(r"[0-9a-f]{64}", str(digest))
        for name, digest in files.items()
    ):
        raise ValueError("manifest filenames or SHA-256 digests are invalid")
    if sum(name.endswith(".whl") for name in files) != 1 or sum(name.endswith(".tar.gz") for name in files) != 1:
        raise ValueError("manifest must identify exactly one wheel and sdist")
    return manifest


def verify(dist, manifest, *, repo, tree, engine, version=None):
    validate_manifest(manifest, repo=repo, tree=tree, engine=engine, version=version)
    dist = Path(dist)
    names, _ = validate_artifacts(dist, manifest["version"])
    if set(names) != set(manifest["files"]):
        raise ValueError("distribution set differs from qualified artifacts")
    for name in names:
        path = dist / name
        if path.is_symlink() or _hash(path) != manifest["files"][name]:
            raise ValueError(f"qualified artifact bytes differ: {name}")
    return manifest


def _git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def create(dist, report, *, repo):
    """Seal artifacts only after both clean installations passed on an unchanged checkout."""
    if _git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("release artifacts require a clean source checkout; keep outputs outside it")
    if not isinstance(report, dict) or report.get("status") != "passed":
        raise ValueError("release artifacts require a successful package smoke report")
    version = _version()
    names, _ = validate_artifacts(Path(dist), version)
    if report.get("version") != version or report.get("engine") != engine_module.PINNED_RELEASE:
        raise ValueError("package smoke version or Engine differs from source")
    if set(report.get("artifacts", [])) != set(names) or set(report.get("installs", {})) != set(names):
        raise ValueError("package smoke must independently install both qualified distributions")
    if "wheel-sdist-install" not in report.get("checks", []):
        raise ValueError("package smoke did not qualify both distribution formats")
    manifest = {
        "schema": 1,
        "repo": repo,
        "commit": _git("rev-parse", "HEAD"),
        "tree": _git("rev-parse", "HEAD^{tree}"),
        "engine": engine_module.PINNED_RELEASE,
        "version": version,
        "files": {name: _hash(Path(dist) / name) for name in names},
    }
    return verify(dist, manifest, repo=repo, tree=manifest["tree"], engine=manifest["engine"], version=version)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    producer = commands.add_parser("create")
    producer.add_argument("--dist", required=True, type=Path)
    producer.add_argument("--report", required=True, type=Path)
    producer.add_argument("--output", required=True, type=Path)
    producer.add_argument("--repo", required=True)
    consumer = commands.add_parser("verify")
    consumer.add_argument("--dist", required=True, type=Path)
    consumer.add_argument("--manifest", required=True, type=Path)
    consumer.add_argument("--repo", required=True)
    consumer.add_argument("--commit", required=True)
    consumer.add_argument("--tree", required=True)
    consumer.add_argument("--qualification-sha256")
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            manifest = create(args.dist, json.loads(args.report.read_text()), repo=args.repo)
            if args.output.exists() or args.output.resolve().is_relative_to(args.dist.resolve()):
                raise ValueError("manifest output must be new and outside the distribution directory")
            args.output.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        else:
            if _git("rev-parse", "HEAD") != args.commit or _git("rev-parse", "HEAD^{tree}") != args.tree:
                raise ValueError("publication checkout differs from accepted commit/tree")
            manifest = verify(
                args.dist,
                json.loads(args.manifest.read_text()),
                repo=args.repo,
                tree=args.tree,
                engine=engine_module.PINNED_RELEASE,
                version=_version(),
            )
            if args.qualification_sha256 and manifest_digest(manifest) != args.qualification_sha256:
                raise ValueError("artifact manifest differs from common qualification")
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"release artifacts: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
