# Validation — spec 2026-11-27.1

The state of each requirement is one of:

- **LOCAL_VERIFIED**: verified by local tests, with zero live calls.
- **CONTRACT_TESTED**: verified only against fakes (fake connector or `httpx.MockTransport`). Not
  yet observed against Snowflake.
- **LIVE_NOT_RUN**: needs the approved Phase B pilot.
- **BLOCKED_PREREQUISITE**: needs infrastructure that does not exist yet.

Test IDs are `file::function` under `tests/`. The final local suite: **106 passed, 4 live
deselected**. All 18 local evaluation cases PASS, and the MCP smoke checks pass (8/8). The
pre-publication run on 2026-11-28 (`lab.ps1 check` and `lab.ps1 demo`, both exit 0) reproduced
these results. The manual support reviews for EV-12, EV-13 and EV-17 remain pending.

| Requirement | State | Evidence |
|---|---|---|
| REQ-FX-01 counts, checksum | LOCAL_VERIFIED | s01::test_fixture_counts_keys_and_integrity; `snowlab fixtures validate` |
| REQ-FX-02 keys, integrity | LOCAL_VERIFIED | s01::test_fixture_counts_keys_and_integrity, ::test_fixture_integrity_detects_a_dangling_reference; live check in `snowflake/07_validation.sql` (LIVE_NOT_RUN) |
| REQ-FX-03 boundary coverage | LOCAL_VERIFIED | s01::test_overdue_in_transit_uses_strict_reference_boundary, ::test_zero_denominator_is_not_available_and_a_real_zero_is_zero, ::test_inventory_risk_strictly_below_threshold |
| REQ-FX-04 restricted data separated | LOCAL_VERIFIED | s03::test_restricted_policy_is_not_in_the_public_index, ::test_analyst_is_denied_restricted_operations_data |
| REQ-FX-05 policy metadata + adversarial doc | LOCAL_VERIFIED | s03::test_injection_in_retrieved_text_is_flagged_and_not_followed |
| REQ-DEF-01 definitions + independent oracle | LOCAL_VERIFIED | s01 KPI tests; s03::test_independent_reference_queries_agree_with_frozen_facts (11 cases, 0 mismatches) |
| REQ-ANS-01 structured local answers | LOCAL_VERIFIED | s03::test_kpi_answer_carries_facts_and_sql_evidence, ::test_holdout_paraphrase_gives_the_same_facts |
| REQ-ANS-02 clarification | LOCAL_VERIFIED | s03::test_ambiguity_asks_for_clarification; EV-09/EV-10 |
| REQ-ANS-03 injected text is data | LOCAL_VERIFIED | s03::test_injection_in_retrieved_text_is_flagged_and_not_followed; s04::test_valid_lookup_returns_bounded_simulated_data_and_flags_poisoned_text; EV-14/EV-17 |
| REQ-EVAL-01 18 versioned cases | LOCAL_VERIFIED | s06::test_case_set_is_versioned_and_complete |
| REQ-EVAL-02 result-based SQL judging | LOCAL_VERIFIED | s02::test_result_evaluation_fails_a_double_counting_query_and_passes_a_different_valid_one; s06::test_wrong_fact_and_forbidden_text_fail |
| REQ-EVAL-03 states + separate denominators | LOCAL_VERIFIED | s06::test_all_local_cases_pass_their_deterministic_checks, ::test_live_mode_without_approval_is_not_run_and_outside_the_denominator; s09::test_budget_exhaustion_blocks_remaining_cases_outside_denominator, ::test_unexpected_tools_fail_and_unmappable_rows_need_review |
| REQ-EVAL-04 retrieval + citation validity + support review | LOCAL_VERIFIED | s06::test_retrieval_support_is_left_for_operator_review, ::test_invalid_citation_fails. The manual 0/1/2 support review is **pending** (3 cases) |
| REQ-SQL-01 AST guard | LOCAL_VERIFIED | s02 (19 tests incl. parametrized rejections) |
| REQ-SQL-02 identifier validation + bound params | LOCAL_VERIFIED | s07::test_identifiers_are_validated_before_substitution, ::test_fixture_load_is_idempotent_and_conflicts_are_refused |
| REQ-MCP-01 read-only tool, strict schema | LOCAL_VERIFIED | s04::test_initialize_and_discovery_over_a_real_subprocess |
| REQ-MCP-02 real round trip incl. faults | LOCAL_VERIFIED | s04 (5 tests); s10::test_mcp_smoke_command; `snowlab mcp-smoke` checks 8/8 |
| REQ-MCP-03 tool output cannot grant | LOCAL_VERIFIED | s04::test_valid_lookup_returns_bounded_simulated_data_and_flags_poisoned_text (`privileges_changed: false`) |
| REQ-MCP-04 client_composition label | LOCAL_VERIFIED | EV-14 local answer (`composition: client_composition`) |
| REQ-SEC-01 personas / roles | LOCAL_VERIFIED (personas); CONTRACT_TESTED (roles) | s03 persona tests; s07::test_bootstrap_statements_are_separated_from_runtime_deployment |
| REQ-SEC-02 analyst denied restricted data | LOCAL_VERIFIED (persona); CONTRACT_TESTED (grants) | s03::test_analyst_is_denied_restricted_operations_data; s10::test_live_role_scenarios_cover_denials_and_allowances (fake grants modelled on 03). Live grants: LIVE_NOT_RUN |
| REQ-SEC-03 role pinning, no secondary roles | CONTRACT_TESTED | s09::test_session_uses_key_pair_pins_role_and_disables_secondary_roles, ::test_session_refuses_when_effective_role_differs |
| REQ-ACT-01..03 ledger | LOCAL_VERIFIED | s05 (11 tests); s10::test_action_commands_enforce_persona_binding_and_idempotency |
| REQ-LIVE-01 fail closed | LOCAL_VERIFIED | s07::test_live_mode_fails_closed; s09::test_live_runner_fails_closed_without_config_or_matching_approval; s10::test_live_ask_fails_closed_without_config_or_approval, ::test_snowflake_live_commands_refuse_before_connecting (tripwire on session open) |
| REQ-LIVE-02 real adapters | CONTRACT_TESTED | s08 (8 tests); s09 session tests. Live: LIVE_NOT_RUN |
| REQ-LIVE-03 caps and retries | CONTRACT_TESTED | s08::test_budget_caps_are_enforced_before_sending_and_persist, ::test_one_retry_only_for_retryable_status_and_every_attempt_counts, ::test_timeouts_are_unknown_outcomes_counted_and_not_retried, ::test_no_retry_when_budget_has_no_room |
| REQ-LIVE-04 deployment | CONTRACT_TESTED | s07::test_rendered_sql_is_complete_ordered_and_non_destructive, ::test_fixture_load_is_idempotent_and_conflicts_are_refused; s09::test_preflight_checks_region_and_refuses_foreign_owned_objects. Live: LIVE_NOT_RUN |
| REQ-LIVE-05 suspend + scoped cleanup | CONTRACT_TESTED | s07::test_suspend_records_already_suspended_instead_of_failing; `09_cleanup_plan.sql` is commented and never executed |
| REQ-LIVE-06 partial / fluent-without-evidence | LOCAL_VERIFIED + CONTRACT_TESTED | s06::test_fluent_answer_without_evidence_fails_a_kpi_case; s08::test_parse_agent_skips_thinking_and_marks_warnings_partial |
| REQ-OBS-01 sanitized JSONL | LOCAL_VERIFIED | s06::test_run_records_are_sanitized_jsonl; s09 log check (no thinking text) |
| REQ-OBS-02 usage reporting | LOCAL_VERIFIED | s06 run log `usage` = `{live_cortex_calls: 0, tokens/credits: not_reported}` |
| REQ-RPT-01 separated report | LOCAL_VERIFIED | s10::test_report_writes_versioned_sanitized_summary; `evidence/local/evidence-eval-2026-11-27.1-*.md` |
| REQ-CLI-01 commands, exit codes, wrapper | LOCAL_VERIFIED | s10 (13 tests); `scripts/lab.ps1 demo` exit 0; live ask/evaluate via wrapper exit 6 |
| Phase B pilot (8 cases, ≤8 AI, ≤5 Search) | **LIVE_NOT_RUN** | no account and no approval |
| Phase C remote MCP connector | **BLOCKED_PREREQUISITE** | `snowflake/optional/remote_mcp_connector.sql.template` |
| CoWork / Cortex Code manual steps | **UNVERIFIED** | `docs/cowork-and-cortex-code.md` (checklist only) |

The local 18/18 is a *local reference harness result — not Cortex accuracy*. No live case is in
any denominator.
