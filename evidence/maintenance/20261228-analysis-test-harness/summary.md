# Maintenance · 2026-12-28 · analysis test harness (found while completing R06)

Cause, decision, commands, results and files for two incidental repairs made while
running the R06 regression suite. Neither changes a product assertion.

1. `services/api/tests/conftest.py` — `_drop_database` terminating cluster
   backends raised `psycopg.errors.InsufficientPrivilege` (a transient autovacuum
   worker on a freshly created `ff_r02_*` database) and failed the teardown of
   `test_capacity.py`. Decision: terminate client backends only and retry the drop
   a few times. Result: `pytest tests/test_capacity.py -q` → 9 passed
   (`evidence/v4.1/R06/capacity-standalone.log`).
2. `scripts/api/run-tests.mjs` — the child timeout of 240 s could not cover the
   longer real suite (the R06 10,001-window test adds ~45 s), and the default
   pytest temp directory pushed the observation pipeline's derived `.ocr.txt`
   name to ~257 Windows path characters, so `test_ocr_pipeline_masks_text` failed
   with `FileNotFoundError` (`evidence/v4.1/R06/ocr-debug.log`). Decision: raise
   the finite timeout to 900 s and give the child a short session basetemp on
   Windows. Result: `pytest tests/test_observation.py -q --basetemp=<short>` → 6
   passed (`evidence/v4.1/R06/ocr-short-temp.log`), and `npm run api:test` → 211
   passed (`evidence/v4.1/R06/api-suite.log`).

Files: `services/api/tests/conftest.py`, `scripts/api/run-tests.mjs`.
