# AGENTS.md — rules for any agent working on this repo

Read this file and `docs/PLAN.md` before every change.

## Scope
Personal flight price tracker. GitHub Actions queries SerpApi (Google Flights) on a schedule, stores
observations in `data/`, and a static PWA on GitHub Pages shows the trend. Alerts go out through ntfy.

## Roles
- The owner decides and merges. Claude reviews. Duet implements.
- Never merge a PR, push to `main`, or change repo settings. (Scheduled workflows may commit to `data/`.)
- If the plan does not cover something, stop and ask. Do not guess.

## Secrets and privacy (private now, becomes PUBLIC at PR3 with its full history: treat it as public)
- `SERPAPI_KEY` and `NTFY_TOPIC` exist only in GitHub Actions secrets. Never ask for, print, log or commit them.
- SerpApi takes the key as a URL parameter: never log request URLs, and strip URLs from exception messages.
- Never commit a raw API response. Commit only a trimmed fixture with every URL and token removed.
- No names, addresses, booking references or other personal data anywhere, including commits and PR text.
- Workflows that use secrets run only on `schedule` or `workflow_dispatch`, never on `pull_request_target`.

## API quota
- Free plan: 250 searches per month. Scheduled use is 124 (2 queries x 2 runs x 31 days).
- Scheduled runs count every request, retries included, in `data/usage.json` (month in Taiwan time).
  Before querying, check that the worst case of the run cannot take the month past 230; otherwise do not
  query, fail the run and open an issue.
- The manual `probe` workflow is read-only and not counted there; it makes at most 3 requests per run.
- Tests never call the live API.

## Data safety
- V1–V5 in `docs/PLAN.md` §2 were answered on 2026-12-16 (`price` is the round-trip total for all passengers).
  Anything still unverified there (return nonstop beyond IT) must not be assumed in code.
- On an API error or an unexpected format: fail the run and leave price data untouched.
- "No nonstop flights" is a valid result. Never store it as 0 or carry the old price forward.

## Tech
- Python 3.12; stdlib + `requests` + `pyyaml`. Tests with `pytest` in `tests/`.
- Frontend in `site/`: plain HTML/CSS/vanilla JS, no build step, mobile-first. UI text in 繁體中文（台灣用語）.
- Timestamps are ISO 8601 with +08:00.

## Every PR
- Bump `VERSION` (semver) and add a `CHANGELOG.md` entry.
- Add or update tests; `pytest` must pass.
- Stack PRs: if the previous PR is still open, branch from it and target it; otherwise target `main`.
- Describe what changed, how it was tested, and what the reviewer should check.
- Workflows use least-privilege `permissions:`.
