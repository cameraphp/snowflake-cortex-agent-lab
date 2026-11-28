# TDD evidence

Each slice wrote its tests first, ran them against `NotImplementedError` stubs, and recorded a red
receipt. The implementation followed, and a green receipt was recorded with
`scripts/receipt.py`, which refuses to overwrite a receipt. Receipts are in `evidence/receipts/`
(UTC, 2026-11-28). This is what happened, including the mistakes. Nothing was retrofitted.

| Slice | Red | Green | Notes |
|---|---|---|---|
| S01 fixture/KPI | 03:45:54 — 9 failed | 03:46:56 — 9 passed | |
| S02 SQL guard | 03:47:45 — **INVALID** (collection error, exit 2); 03:47:53 — 19 failed | 03:49:21 — 19 passed | The first red came from a module-level stub that raised during collection. It is kept, renamed `-INVALID-`, and not counted as a behavioural red. |
| S03 local answers | 03:50:08 — 13 failed | 03:52:06 — 13 passed | My test literal `cases_checked == 12` was wrong: 11 cases have reference SQL. I corrected it before green. |
| S04 MCP stdio | 03:52:07 — 5 errors at fixture setup | 03:53:50 — 5 passed | These are errors rather than failures, because the module fixture called the `run_smoke` stub (NotImplementedError). The red is still behavioural, not an import error. Two real fixes: `ToolError` for deliberate errors, and a pydantic return type for `structured_content`. |
| S05 ledger | 03:53:51 — 11 failed | 03:54:46 — 11 passed | |
| S06 evaluation | 03:54:47 — 4 failed, 1 passed, 3 errors | 03:57:36 — 8 passed | The passing test checks the existing case file. Before green, two fixes: a NUL byte that my edit script had written into the source, and a sanitizer bug that redacted the usage key `tokens`. |
| S07 deploy plan | 04:00:28 — 12 failed | 04:01:44 — 12 passed | |
| S08 Cortex REST | 04:02:42 — 8 failed | 04:03:32 — 8 passed | |
| S09 session + live gate | 04:04:51 — 8 failed | 04:06:42 — 8 passed | Two failures between red and green came from **my test fake**, not the code. It queued responses in ID order, but `evaluate` runs in case-file order. The fake now routes responses by question. |
| S10 CLI + roles | 04:07:47 — 13 failed | 04:11:08 — 13 passed | Before green, three fixes: (1) a real bug, where the MCP server stderr was passed a capture object without a file descriptor (it now goes to a runtime log file); (2) a test fake that did not model the 03 grants; (3) a test that drafted for S-2011, which is not in the carrier snapshot (exit 4 is correct; the test now uses S-2014). |

Later changes (lint/format; separate deploy identity) were checked by rerunning the affected
suites: S07, S09 and S10, 33 passed. The full suite gives 106 passed, with 4 live tests
deselected.
