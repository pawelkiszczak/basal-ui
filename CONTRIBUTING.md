# Contributing to basal-ui

## Dev setup

```bash
make install                 # uv sync: dev group (engine pinned by [tool.uv.sources]) + mcp extra
make engine-pin              # the pinned engine release (basal_ui/engine.py PINNED_RELEASE)
make engine REF=v2.4.2       # later: another release tag
make engine REF=feat/engine-adapter-upstream   # or any ref of the fork pawelkiszczak/basal
make lint                    # ruff check + ruff format --check
make typecheck               # ty over basal_ui, checked for Python 3.10 compatibility
make browser-smoke           # model-free Chromium checks, no model downloads
make format                  # ruff format
make test                    # the unit tests (tests/, not tests/e2e)
make compatibility           # Engine/CLI, host process and filesystem contracts; no full-suite repetition
make e2e                     # BASAL_E2E=1: real models on real hardware; docs/E2E.md
make run                     # start basal-ui
make screenshots             # refresh docs/images (see "Screenshots")
```

`make install` syncs the environment from the lockfile; the dev group's `[tool.uv.sources]` pin decides which engine
release it installs. `make engine REF=…` switches to another release-tag archive or a fork ref for a trial — a later
`make install` restores the pinned tag. Engine 3.x installs as `basal-engine` and 2.x as `basal`; the two packages
share the `basal/` files, so `make engine` removes both names first. An Engine outside `SUPPORTED_RANGE` starts only with
`BASAL_UI_ENGINE_UNCHECKED=1` (see the README, "Experimental engine").

The `dev` group includes `quality` (Ruff/ty), `test` (pytest), and `engine` (pinned Engine/PyTorch), plus local
hook and coverage tools. CI selects only the groups it uses with `--no-default-groups`. The quality job retains
the Engine and PyTorch because ty resolves their imports; removing them would weaken or break production checks.

## Code style

- Python: 120 columns; Ruff (`F,I,B,UP,SIM`, `[tool.ruff.lint]` in `pyproject.toml`) and `ruff format`; run
  `make lint` / `make format`. `uv run --no-sync pre-commit install` (optional; CI runs the same checks). Follow the
  surrounding code: docstrings that say what a function returns and why, no speculative abstractions.
- Python typing: `make typecheck` runs the locked development `ty` over all of `basal_ui` (including route modules).
  `[tool.ty]` in `pyproject.toml` targets Python 3.10. Tests and maintenance scripts are outside this initial scope;
  no production modules are excluded. Prefer concrete collaborator types and local narrowing over broad `Any`,
  casts or suppressed rules. Optional Backend imports and dynamic third-party interfaces may use narrowly explained
  suppressions. Ruff remains the linter/formatter; ty does not replace it.
- Frontend: plain JavaScript and CSS in `basal_ui/static/` (no build step). Every UI string is English in the code and
  passed through `t()` / `tp()`; its Polish translation goes into `basal_ui/static/i18n.js`.
  `tests/test_ui_i18n.py` fails on a string without one.
- Server errors stay English; translatable explanations carry a message code alongside the English text.

## Tests

- **Unit tests** (`make test`, `tests/test_*.py`): every route and behaviour with stubbed `basal-serve` children; fast,
  no models, run on every CI job. Add one for each behaviour a user or API client can observe: answers, refusals,
  boundaries, state transitions.
- **Model-free browser smoke** (`make browser-smoke`): existing toast and accessibility checks in Chromium, including
  page scripts, keyboard interaction, focus retention and translated dismissal. It runs on PRs without model weights.
  Install Chromium with `uv run --no-sync playwright install chromium` after syncing `--extra e2e`.
- **End-to-end gate** (`make e2e`, `tests/e2e/`, [docs/E2E.md](docs/E2E.md)): a real basal-ui, real models, the pages in
  Chromium. Add to it when the behaviour depends on a real engine or a real browser; a test that needs hardware the
  machine lacks skips with the reason.
- No tests of wiring (that a function calls another, that a field is copied), of wording, or of mocks echoing
  themselves.

Prepare Chromium and the host's Engine extras as described in [E2E setup](docs/E2E.md); `make install` alone does not
install them. Record the tested commit, hardware, models and skip reasons with an e2e result. The
[2026-10-29 development gate](docs/E2E.md#verified-dev-gate-2026-10-29) records the merged review fixes;
it is not release acceptance on `stage` or validation of other hardware.

## Branches and CI

| Branch | Role | Changes arrive by |
|---|---|---|
| `dev` | integration: every feature and fix lands here first | a pull request from a topic branch |
| `stage` | release candidate: what the next release will ship, where the e2e gate runs | a pull request `dev` → `stage` |
| `main` | released code; `v<version>` tags (including release candidates) are cut from it | a pull request `stage` → `main` |

A fix made on `stage` (found while testing a release candidate) goes back with a pull request `stage` → `dev`, so
`dev` never loses it.

Release CI (`.github/workflows/release-ci.yml`) runs on PRs into `dev`, `stage` and `main`, and after pushes to
`stage` and `main`. PRs use four representative Ubuntu/macOS × Python 3.10/3.13 × oldest/pinned Engine cells.
Stage pushes cover the full supported cross-product. In either matrix, only Ubuntu/Python 3.13/pinned Engine
runs the complete application suite; the other cells run `make compatibility`. Its explicit targets in
`scripts/ci_plan.py` cover Engine capabilities/parsers, actual CLI requests/resume/cancellation, native subprocesses,
gateway/MCP, Backend/add-on checks and host process/filesystem behavior. Pure application cases remain in the full
suite; no assertions are removed. A renamed compatibility target fails collection instead of silently shrinking coverage.

A main push reuses a successful stage push only when their Git trees match and no newer failed/pending stage run
supersedes it. It reuses both compatibility results and the exact `release-package` artifact bundle; changed source
or unavailable evidence runs the matrix and package qualification normally. Main still runs its own quality and
browser checks and reports an exact-commit `ci-ok`; hardware qualifications are never implicitly reused.
Ruff and ty run once per workflow. Baseline installs use locked, job-specific groups; non-pinned cells omit
`basal-engine`/`basal-sdk` before installing their selected Engine, rather than installing and discarding the pin.
The namespace cleanup and an exact-version assertion guard the intentional overlay; tests use `--no-sync`.
Chromium smoke installs only the headless shell and caches browser binaries by OS, architecture and installed
Playwright version. Native system dependencies are still checked on every run. Virtual environments are not cached.
Packaging orchestration uses only `packaging`, not another full development/Engine installation.
Each newly built wheel and sdist is independently installed outside the checkout and started with the pinned Engine.
The bundle includes both distributions, the smoke report and a source/version/Engine-bound SHA-256 manifest.
`ci-ok` aggregates all required jobs and remains required by branch protection.

| GitHub branch protection | `dev` | `stage` | `main` |
|---|---|---|---|
| changes go through a pull request | yes | yes | yes |
| applies to admins too | no | yes | yes |
| force pushes and deletion | refused | refused | refused |

No review approval is required: the project has one maintainer, who cannot approve their own pull requests.
All three branches require GitHub Actions' `ci-ok` with an up-to-date branch. Existing administrator bypass on `dev`
is retained; `stage` and `main` enforce protection for administrators too.

The unsupported upstream-main compatibility check runs weekly and on manual dispatch. It does not block release;
failures report whether baseline setup, upstream installation or unit tests failed, without repeating comments for
the same upstream commit and failing stage. Grouped Dependabot updates use the regular PR gate.

Keep `stage`: it is the frozen, independently hardware-qualified candidate, not an additional deployment service.

## Pull requests

One topic per PR, opened against `dev`. The template (`.github/PULL_REQUEST_TEMPLATE.md`) asks for what and why,
whether the engine range is affected, the tests run (`make lint`, `make test`, and `make e2e` with the hardware for
changes that touch loading, serving or the pages), refreshed screenshots for visible changes and a
`docs/WHATS_NEW.md` bullet.

## Screenshots

The README's screenshots and tour GIF (`docs/images/`) come from `make screenshots` (`scripts/screenshots.py`).
It starts an isolated app, loads cached `Remek/basal-2.0-mini` plus the smallest other downloaded runnable model,
sends real Decisions, and captures Dashboard, Hardware, Models, Playground, all four Manager tabs, API server,
Settings, Batch, API examples and model comparison before recording the tour. Counters and answers come from
that run, not fixtures. Refresh these 14 PNGs and the GIF after visible UI changes. First follow

the [E2E environment setup](docs/E2E.md); the target does not install dependencies, download models or change
the Engine. Both cached models must fit together. It also needs Chromium
(`uv run --no-sync playwright install chromium`) and `ffmpeg` on `PATH`.

## Card surfaces

Cards in the page use a border to define their surface; reserve the shared shadow for floating overlays.

## Engine proposals

basal-ui depends only on upstream engine releases, so every engine change it needs goes upstream, one at a time; the
UI never blocks on a proposal. The pipeline:

1. **Research note and issue.** Copy `docs/research/TEMPLATE.md` to `docs/research/<topic>.md` (use case,
   proposal, measurements) and open an issue on [rkinas/basal](https://github.com/rkinas/basal) stating the problem
   and an **acceptance check** — the measurable criteria that will decide it, agreed before implementation.
2. **One topic branch, one PR.** Cut the branch on the fork [pawelkiszczak/basal](https://github.com/pawelkiszczak/basal)
   from `upstream/main`, never from the fork's `main`: the fork's `main` only mirrors upstream
   (`git pull --ff-only upstream main`) and is never committed to. Exactly one PR per proposal, referencing the
   issue; rebase when the maintainer names the release it is scheduled for.
3. **Ship the UI control behind a probe.** The basal-ui control for the capability lands behind
   `basal_ui.engine.feature("<name>")` and is tried through the experimental engine route
   (`BASAL_UI_ENGINE_UNCHECKED=1`), so users of supported releases are unaffected.
4. **Close the loop.** When the release enters `SUPPORTED_RANGE` (see "Bumping the engine" below), drop the probe and
   update the research note's **Outcome**.

`docs/adr/0003-separate-repo-on-upstream-engine.md` records why the repo is set up this way.

## Releasing

The published stable version is listed on [PyPI](https://pypi.org/project/basal-ui/) and in
[GitHub Releases](https://github.com/pawelkiszczak/basal-ui/releases). Promotion to `stage` validates a candidate.
Package publication requires a matching tag on `main` and approval of the `pypi` deployment.

1. If the Engine moves, bump it ("Bumping the engine" below). Set `version` in `pyproject.toml` (for example,
   `0.2.0rc1` for a candidate or `0.2.0` for a stable release), run `uv lock`, and finalize the matching
   `docs/WHATS_NEW.md` section under the version heading. Merge the metadata and release notes into `dev`
   before opening the promotion PR.
2. Open the pull request `dev` → `stage` and wait for `ci-ok`. After merging, qualify the exact `stage` commit
   on at least 2 of the 3 hardware profiles (CPU, MLX and CUDA) using the commands below. Record models, revisions,
   results and skips. Return any fixes made on `stage` to `dev` through a pull request.
3. After `make release-verify` passes for that `stage` commit, merge the pull request `stage` → `main`.
4. Wait for release CI and qualify the exact merged `main` commit on at least 2 of the 3 hardware profiles (CPU, MLX,
   CUDA). A previously submitted common report can be referenced only when its repository, Engine and complete source
   tree still match; a merge does not implicitly transfer hardware proof. Tag `v<version>` only after verification.
   `publish.yml` checks CI, common and hardware receipts, release blockers, version and release notes, then downloads
   the qualified CI bundle. It verifies both the common receipt's manifest digest and the actual distribution bytes;
   it does not rebuild or repeat package smoke tests.
5. Approve the waiting `pypi` deployment. Qualifications and artifact bytes are rechecked after approval so a newer
   failure, changed accepted manifest or release blocker prevents upload. PyPI and GitHub Releases receive the same
   qualified files. Missing/expired artifacts fail closed: restore qualification rather than publishing a rebuild
   that was never accepted.

PEP 440 prereleases (including `rc`, alpha, beta and development releases) are marked as GitHub prereleases and
explicitly excluded from Latest. Stable releases retain GitHub's automatic Latest selection. The GitHub release
command requires the remote tag to exist; it will not silently create one.

### Local qualification and publication gates

Prepare Engine extras, Chromium and cached models using [the E2E guide](docs/E2E.md). Qualification requires a clean
checkout, the pinned nonexperimental Engine and output directories outside the checkout. Obtain the `release-package`
artifact from the accepted release CI run and unpack it to `/tmp/release-package`. Keep its `dist/`,
`package-smoke.json` and `release-manifest.json` together.

Run common qualification once: lint, format, ty, the full unit suite and the model-free toast/accessibility browser
cases. It verifies the already-qualified distribution bundle rather than rebuilding it. Then copy the common report
to each hardware host. Hardware qualification runs the remaining real-model E2E cases only; it does not repeat
lint, unit tests, the model-free browser files or packaging.

```bash
make release-common ARGS='--dist /tmp/release-package/dist --package-report /tmp/release-package/package-smoke.json --manifest /tmp/release-package/release-manifest.json --output /tmp/basal-common'
make release-submit ARGS='--report /tmp/basal-common/report.json --repo pawelkiszczak/basal-ui'
make release-gate ARGS='--profile mlx --common-report /tmp/basal-common/report.json --output /tmp/basal-gate-mlx'
make release-submit ARGS='--report /tmp/basal-gate-mlx/report.json --repo pawelkiszczak/basal-ui'
make release-verify ARGS='--commit COMMIT_SHA --repo pawelkiszczak/basal-ui --branch stage'
```

Repeat only hardware qualification/submission for CPU and CUDA. Native proof still exercises a real device, model
revision and Decision and confirms child cleanup. Missing hardware is not simulated. Commands do not download models.
Filtered/partial collections cannot qualify a release; all skipped cases retain their reasons.

Submission uses authenticated commit comments and `release/common` or `release/e2e/{cpu,mlx,cuda}` statuses.
These are trusted operator attestations. Every hardware receipt names the same canonical common-receipt digest.
Verification checks common source commit/tree, repository, Engine, artifact manifest, creator binding, and the latest
status for every receipt. A newer failed/pending common or hardware status overrides an older success.
Common proof may cross an identical-tree merge; native proofs remain bound to the exact target commit.

Receipt schema 2 replaces the previous bundled format for this source version. Generate and submit common proof
first; old receipt formats cannot authorize this new release tree. Reverting the tooling restores the old procedure,
but never reinterpret a new receipt as old-format proof. Submission does not happen until explicitly requested, and
failed results should be submitted too so stale successes cannot authorize publication.

Every collected E2E case must pass on at least one required profile. Skips retain their IDs and reasons and never
count as passes. Only the documented conditional calibration/Thinking/fast-exit cases can remain uncovered with
an explicit nonempty waiver supplied through `--waivers FILE`; missing Attach, fine-tuning or native-device proof
cannot be waived. Safety, authentication, persistence, cancellation and shutdown remain covered by the full unit
and real-model suites; browser checks retain language, theme, keyboard, contrast and responsive coverage.

Label known release-blocking issues `release-blocker`. Any open issue with that label blocks publication.
The existing `pypi` environment approval remains the final human authorization. At least 2 of the 3 hardware profiles
(CPU, MLX, CUDA) must pass, and any submitted third profile that is failed or pending also blocks the release; these
commands do not provision hardware.

After publishing a stable version, update the README's pinned PyPI commands and the source-install section.
The published package version follows the PyPI listing in SECURITY.

### One-time trusted publisher setup

On PyPI's [pending publishers page](https://pypi.org/manage/account/publishing/), add a GitHub publisher with:

| Field | Value |
|---|---|
| PyPI project name | `basal-ui` |
| Owner | `pawelkiszczak` |
| Repository | `basal-ui` |
| Workflow filename | `publish.yml` |
| Environment | `pypi` |

The version is not part of the project name. A pending publisher does not upload a package or reserve the name;
the first successful upload creates the project. No PyPI API token or GitHub secret is needed.

GitHub's [`pypi` environment](https://github.com/pawelkiszczak/basal-ui/settings/environments) allows only **tags**
matching `v*`, not branches. Its required reviewer is [@pawelkiszczak](https://github.com/pawelkiszczak), and
administrator bypass is disabled. Self-approval is allowed because there is one maintainer; this is a deliberate
manual release gate, not a two-person review. The workflow independently enforces that the tagged commit is on
`main`. Keep the PyPI publisher's environment name and the workflow's `environment: pypi` in sync.

### Bumping the engine

`basal_ui/engine.py` holds the engine release basal-ui runs on: `TESTED_RELEASES` (every release CI tests; the last
is the pin, `PINNED_RELEASE`) and `SUPPORTED_RANGE`. CI's engine matrix is generated from `TESTED_RELEASES`. To move:

1. Edit `TESTED_RELEASES` and `SUPPORTED_RANGE` in `basal_ui/engine.py`.
2. Edit the pinned package and url in `pyproject.toml` `[tool.uv.sources]` (uv cannot read Python) and run `uv lock`;
   when the package name changes (Engine 3.x is `basal-engine`, 2.x `basal`), name it in the `engine` group too.
3. Edit the install lines and the engine badge in `README.md`, and the install line in `docs/E2E.md`.

`make test` (`tests/test_engine_gate.py::test_every_pin_names_the_tested_release`) fails until they all agree.
