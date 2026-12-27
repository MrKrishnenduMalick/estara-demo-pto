# Test report

## Latest automated verification — 27 December 2026

| Workflow | Result |
| --- | --- |
| Backend CI (commit `e5a6862`, run [52006286286](https://github.com/MrKrishnenduMalick/estara-demo-pto/actions/runs/52006286286)) | Passed: 291 tests passed, 3 skipped; Ruff and import-boundary checks passed |
| Frontend CI (commit `e5a6862`, run [52006286447](https://github.com/MrKrishnenduMalick/estara-demo-pto/actions/runs/52006286447)) | Passed: route type generation, TypeScript, ESLint, unit tests, production build, and full-stack browser journeys |
| Browser journeys | Passed in GitHub Actions against the ephemeral PostgreSQL-backed test environment |

The backend run includes the support-access regression fix and confirms the complete current backend suite. These are automated CI results. They do not establish live-provider, production deployment, real telephony, or real-user acceptance. The dated measurements and detailed test snapshot below remain the 24 December 2026 report; they are not newly repeated performance measurements.

24 December 2026. Linux, Python 3.12, Node 22, PostgreSQL 16, two processor cores.

**No live provider was contacted and nothing was deployed.** Deepgram, Rumik, model, telephone, WhatsApp, SMS and email services were stand-ins that speak the providers' protocols. Results with real services may differ. See [INTEGRATION_STATUS.md](INTEGRATION_STATUS.md).

## Results

| Check | Result |
| --- | --- |
| Backend tests | 277 passed, 3 skipped, 0 failed |
| The same tests with a database owner like Supabase's | 277 passed, 3 skipped, 0 failed |
| The 3 skipped measurements | Two were run separately, below. The third is a separate 10-minute call test. It was not run on this version, because the 15-minute call covers it |
| Python style and code-structure rules | Passed |
| TypeScript types and lint | Passed |
| Component tests | 9 passed |
| Browser journeys | 16 of 16 passed, including 28 screens at computer and phone size |
| Secret scan | No real key found |
| npm audit | 0 vulnerabilities |
| pip-audit | 1: `pillow` CVE-2026-137940, no fixed version yet, feature not used |

The file list, checks and tests were repeated from the finished ZIP, extracted into an empty folder.

## Full-length call, in real time

One call on normal settings, with the caller asking 151 questions without a break:

| | |
| --- | --- |
| Open for | 15.1 minutes |
| Cut at 8, 10 or 12 minutes | No |
| Colleague offered | Once, from 11 minutes |
| Call back arranged | At 14.1 minutes |
| Same answer spoken twice | Never |

## Reply time as calls are added

From the end of the caller's words to the first words being sent to speech, including the 0.6-second pause that tells the agent they have finished:

| Calls at once | Typical | Slowest |
| --- | --- | --- |
| 1 | 0.66 s | 0.80 s |
| 2 | 0.71 s | 0.71 s |
| 4 | 0.73 s | 0.78 s |
| 8 | 0.95 s | 1.32 s |

The stand-in model and voice answer almost at once. **Real calls will take longer**, by the time your model and Rumik need. This is not proof of what Rumik allows.

## What the tests cover

| Area | Covered | File in `backend/tests` |
| --- | --- | --- |
| Migrations | Upgrade of a database with old data; nothing lost | `test_scope.py` |
| Row-level security | Every table: read and write across workspaces refused | `test_platform.py` |
| Visit confirmation | Viewer, former member, stranger, the AI and a borrowed name refused, by the API and by the database | `test_visit_rules.py` |
| Features outside version 1 | Routes, records, jobs, connections, permissions, tables | `test_scope.py` |
| CRM | Contacts, leads, sources, duplicates, merging, import, scoring, erasure | `test_crm.py` |
| Inventory | Price and status history, currency, matching, no match, proof | `test_realestate.py`, `test_visit_rules.py` |
| Voice | Whole calls, interruption, silence, transfer, failed transfer, speech failure, recording consent | `test_voice.py`, `test_telephony.py` |
| Call length and lines | Offer, hand-over, end; limits 1, 2, 4 and 8; waiting; crash | `test_call_length.py` |
| Disclosure | Four languages, spoken over, proof, refusing a transcript | `test_call_length.py` |
| Claim gate | Six kinds of claim in four languages | `test_claim_matrix.py`, `test_claims.py` |
| Follow-up | Templates, consent, STOP, unsubscribe, replies, limits, SMS by country, hand-over to a person | `test_followup.py` |
| Demo | Reset, simulated call, refusal on another database | `test_demo.py` |
| Deployment | Four services, health checks, settings, a stop signal during a call | `test_deployment_files.py`, `test_deploy.py` |

Tests of features that were removed were removed with them, and replaced by tests that those features cannot be reached. Other tests were updated where the product changed on purpose, for example to expect the disclosure before the greeting. No test was dropped because it failed.

## Not tested

- Any real provider, phone line, language accuracy or voice quality
- A deployment on Render, Cloudflare or a real Supabase project, including two-step sign-in there
- A penetration test, or heavy use by many staff at once
- Whether the settings satisfy the law in any country

## Run them again

See the README. For the measurements: `CAPACITY=1,2,4,8 pytest -s tests/test_zz_capacity.py -k under_load` and `FULL_CALL=1 pytest -s tests/test_zz_capacity.py -k full_length`.
