# comfy-headless: how it works

Mapped at 2027-01-02 from commit fe416a6 by Atlas 1.28.0.

## What this is

9 parts, mostly Python (97 files), Astro (2), CSS (2), TypeScript (2) and JavaScript (1). Work enters through 6 doors; the busiest is CI, which reaches 3 parts. It publishes to PyPI and a container image. It deploys a site to GitHub Pages. People run comfy-headless.

## What changed since 2026-12-05 (ed4f7be)

- CI's push trigger now also names `uv.lock`.
- CI now also runs scripts/check_complexity.py.
- CodeQL (.github/workflows/codeql.yml) is a new door. It starts on a pull request to main; on a push to main; on a schedule (`23 7 * * 1`), Monday at 07:23 UTC; or by hand. It runs no file this map can see.
- And 3 more changes to doors.
- pyproject.toml is now read by .github/workflows/publish.yml.
- 21 files added and 46 changed content, across 7 parts.

## What comes in

1. **CI.** On a pull request to main; on a push to main touching 7 paths; or by hand. Runs scripts/check_complexity.py and tests/; checks comfy_headless/ and scripts/.
2. **Publish.** When a release is published; or by hand. Runs comfy_headless/__main__.py; checks comfy_headless/. On a release event, it also packs LICENSE, README.md, pyproject.toml and 1 more into an image.
3. **Deploy site to GitHub Pages.** On a push to main touching 2 paths; or by hand. Runs site/astro.config.mjs and site/src/.
4. **CodeQL.** On a pull request to main; on a push to main; on a schedule (`23 7 * * 1`), Monday at 07:23 UTC; or by hand. Runs no file this map can see.
5. **OpenSSF Scorecard.** On a `branch_protection_rule` event; on a schedule (`53 12 * * 0`), Sunday at 12:53 UTC; or by hand. Runs no file this map can see.
6. **comfy-headless** (a command people run). Runs comfy_headless/__main__.py.

## What happens through CI

1. The workflow runs scripts/check_complexity.py in scripts and tests/ in tests; it checks comfy_headless/ in comfy_headless and scripts/ in scripts.
2. It uploads coverage to Codecov.
3. It scans for secrets with TruffleHog.

## Who reads the results

CI writes nothing this map can see.

## The other doors

**Publish** runs comfy_headless/__main__.py, checks comfy_headless/, packs LICENSE, README.md, pyproject.toml and 1 more into an image on a release event, publishes a container image on a release event, and publishes to PyPI (on a run by hand, only with dry_run false).

**Deploy site to GitHub Pages** runs site/astro.config.mjs and site/src/, and deploys the site.

**CodeQL** runs no file this map can see and scans code with CodeQL.

**OpenSSF Scorecard** runs no file this map can see and uploads a SARIF report to code scanning.

**comfy-headless** (a command people run) runs comfy_headless/__main__.py.

## What breaks what

- **comfy_headless** is imported by 1 part (scripts), and by 1 more only from tests; it sits on the path of 3 doors.
- **scripts** is imported only from tests, by 1 part (tests), and sits on the path of 1 door.

## What tends to change together

No two source files changed together often enough to name.

Window: 180 days; a pair counts from 3 shared commits, since 0 source files reach 10 revisions; the floor rises to 10 when 25 do.

## What no test touches

Every code part is imported by at least one test.

## Written but never read

Every written place has a reader.

## Helpers that look duplicated

No two parts export a helper that looks alike.

## Generated, never hand-edited

- **kb/** holds files written by scripts/gen_kb.py.

## Hand-authored

People write .github/, the repository root and site/. The data in assets/ and docs/ is written by no code this map names; 2 writes with paths built at run time may land here.

## Where to start

comfy_headless/__main__.py → comfy_headless/__init__.py → comfy_headless/config.py

Read those in order to follow one run of comfy-headless end to end. This path follows comfy-headless (a command people run) from its entry, since CI runs only tests, scripts that import no code here and checks.

Beside the path, comfy_headless/__main__.py also calls comfy_headless/feature_flags.py.

## What this map cannot see

- 1 import could not be resolved: `tests/run_fuzz.py` imports `comfy_headless.tests.test_fuzz`, which is no module on its import path and no declared dependency.
- 2 writes and 2 reads use paths built at run time and are not named here.
- 38 reads go to a path their caller passes, not to this repository.
- 3 reads go to a temporary directory, not to this repository.
- Statistics confidence is low: fewer than 25 source files reach 10 revisions in the window.

Regenerate with `npx --yes @dogfood-lab/atlas map`.
