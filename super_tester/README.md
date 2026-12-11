# Super manual tester

The third check on each batch of 10 fixes in the Closer OS build. After the five Sonnet agents fix a batch, the managers
(Dark, White, CRM) check it and the verifier signs it off (double green), the supervisor writes a batch file. The tester
then tests the same 10 items in a real browser, the way a person would, on the running app, films every item, and
stamps each one:

- **green** (triple green): every check passed, on the signed-off build, with a readable video and plan
- **grey**: not proven either way (an unconfirmed address or role, a check that never ran, missing proof)
- **red**: broken, with the video, the failed check and the page's console and network logs

## Light on the Mac

| What | Setting |
|---|---|
| Browser | Playwright's headless shell Chromium, one at a time; WebKit only if Chromium cannot start |
| Decisions | JEV through OpenRouter (hybrid mode), not a local model |
| Reading the steps | a model on OpenRouter, not a local model |
| Explore swarm | never started |
| Parallel runs | 1, enforced |
| Telemetry | off |
| Hercules | pinned at 2.0.3 |

## Set up once

1. Copy `super_tester/templates/super-tester.toml` to `super-tester.toml` in the project folder and fill in the lines
   marked FILL IN: the sign-in steps, one block per role, the build check and the reader model.
2. Set the keys and logins as environment variables on the Mac (never in a file), for example in `~/.zshrc`:
   `OPENROUTER_API_KEY`, and per role the two variables its block names, like `SUPER_TESTER_ADMIN_USER` and
   `SUPER_TESTER_ADMIN_PASSWORD`. Use test logins, and for the GHL CRM a test sub-account.
3. Once an address and a role are checked, set their `confirmed = true`. Until then items stamp grey, never green.
4. `python -m super_tester check --batch batches/<batch>.json` lists anything still missing.

## Each batch

The supervisor writes `batches/<batch>.json` (see `templates/batch-example.json`): the batch ID, the build the
verifier signed off, the target, and per item its ID, title, role, start page, steps and the expected results, each
with where in the spec it comes from and the spec's version. Nothing from the fixers' notes; unknown fields are refused.

`python -m super_tester run --batch batches/<batch>.json`

1. Reads the build ID from the running app and stops if it is not the signed-off build (again after the last item).
2. Writes one Hercules case per item: sign in as the role and prove it, open the start page, do the steps, check every
   expected result, open the page again and check them all again. Records can carry the batch tag `{{tag}}`.
3. Runs the cases one at a time, filmed, with the coverage audit on and strict plan mode.
4. Stamps each item and the batch (required, started, finished, green, grey, red; any item that never ran is named).
5. Keeps the proof in `.super-tester/evidence/<batch>/<item>/<run>/` and the stamp in `stamp.json`.
6. Records each round in `fix-loop.json`: a red item turns green only on a fresh run of a new build; after two red
   rounds it goes to Chase.

Exit codes: 0 green, 1 red, 3 grey, 2 could not start.

## Gap review fixes in this build

| # | Fix | Where |
|---|---|---|
| 3 | Every expected result names its spec and version | batch file |
| 4 | Every result is checked again after the page is opened again | case template |
| 6 | A per-run batch tag for records the test creates | case template |
| 7 | An item can add API or SQL checks of the saved record | batch file `evidence_steps` |
| 11, 15 | Required, started, finished, green, grey and red counted separately; never-run items named | stamp |
| 13 | An unanswered coverage question is a gap, never covered | Hercules `engine/coverage.py`, `engine/planning.py` |
| 27 | Only the proof is kept, in a folder safe to share | `evidence.py` |
| 30 | The role is proven on the page, and an unconfirmed role stamps grey | case template, stamp |
| 32 | Green needs this run's coverage audit, so a reused unchecked plan cannot pass | stamp |
| 38 | A check for other text is not evidence for a criterion | Hercules `engine/plan_run.py` |
| 39 | A red item closes only on a fresh run of a new build | `fixloop.py` |
| 44 | Green needs the video and plan files to exist and read back | stamp |

## Tests

`python3 -m unittest discover -s super_tester/tests -t .` (standard library only).
