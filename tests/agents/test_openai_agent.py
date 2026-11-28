import pytest
import sdk_cancel_contract
import sdk_contract
import sdk_count_contract
import sdk_edge_contract
import sdk_fix_contract
import sdk_fixtures
import sdk_hook_cancel_contract
import sdk_integration
import sdk_local_error_contract
import sdk_observer_contract
import sdk_status_cancel_contract
import sdk_transport_contract
from sdk_fix_support import billing_cases

adapter = sdk_fixtures.adapter

test_n7_status_cancel = sdk_status_cancel_contract.check_status_cancel_round
test_n7_old_cancel_status = (
    sdk_status_cancel_contract.check_old_cancel_allows_status_and_explicit_call
)
test_n7_binding_isolation = (
    sdk_status_cancel_contract.check_status_cancel_does_not_stop_other_binding
)

test_n6_hook_cancel_round = sdk_hook_cancel_contract.check_hook_cancel_round
test_n6_hook_cancel_with_io = sdk_hook_cancel_contract.check_hook_cancel_with_io
test_n6_explicit_next_call = (
    sdk_hook_cancel_contract.check_explicit_call_after_hook_cancel
)

test_n5_cancel_round = sdk_cancel_contract.check_cancel_round
test_n5_uncancelled_io = sdk_cancel_contract.check_not_cancelled_io
test_n5_explicit_next_call = sdk_cancel_contract.check_new_call_after_handled_cancel
test_n5_pending_cancel = sdk_cancel_contract.check_pending_cancel_before_entry
test_n5_instance_isolation = sdk_cancel_contract.check_instance_isolation

test_n4_normal_observer = sdk_observer_contract.check_normal
test_n4_real_fault = sdk_observer_contract.check_real_fault
test_n4_observer_cancel = sdk_observer_contract.check_cancel
test_n4_partial_close = sdk_observer_contract.check_partial_close
test_n4_iterator_entry = sdk_observer_contract.check_iterator_entry
test_n4_stream_close = sdk_observer_contract.check_stream_close_error

test_n3_local_round = sdk_local_error_contract.check_local_round
test_n3_network_round = sdk_local_error_contract.check_network_round
test_n3_inner_local = sdk_local_error_contract.check_inner_local_error
test_n3_read_cancel = sdk_local_error_contract.check_read_cancel
test_n3_response_hook_error = sdk_local_error_contract.check_response_hook_error

test_final_transport_attack = sdk_transport_contract.check_attack
test_final_transport_observer = sdk_transport_contract.check_observer
test_transport_borrowed_rebind = sdk_transport_contract.check_borrowed_rebind
test_transport_owned_close = sdk_transport_contract.check_owned_close
test_transport_bare_client = sdk_transport_contract.check_bare_client_rejected
test_transport_snapshot_once = sdk_transport_contract.check_snapshot_one_use
test_transport_late_cancel = sdk_transport_contract.check_cancelled_late_hook
test_transport_real_round = sdk_transport_contract.check_real_round

test_native_tools = sdk_contract.test_sdk_serializes_native_tools_text_calls_and_results
test_platform_errors = sdk_contract.test_platform_mapping_has_exactly_one_http_attempt
test_network_cancel = (
    sdk_contract.test_network_error_and_cancel_propagate_without_hidden_retry
)
test_invalid_response = sdk_contract.test_bad_response_is_audited_and_stops_before_tools
test_missing_startup_config = (
    sdk_contract.test_live_factory_rejects_missing_config_with_zero_requests
)
test_result_ids = (
    sdk_contract.test_unknown_tool_result_or_cross_game_is_rejected_before_network
)
test_client_ownership = sdk_contract.test_close_and_borrowed_client_ownership


@pytest.fixture
def provider_name():
    return "openai"


test_real_turn_repair = (
    sdk_integration.test_complete_turn_replays_known_failure_then_new_id_corrects
)
test_fail_closed = (
    sdk_integration.test_unknown_usage_suspends_without_tool_or_player_penalty
)
test_t20_retry = sdk_integration.test_t20_owns_platform_retry_and_audits_both_attempts
test_inflight_cancel = (
    sdk_integration.test_cancel_inflight_http_propagates_and_can_close
)

test_strict_json = sdk_edge_contract.test_strict_json_arguments_never_become_empty_calls
test_optional_gemini_id = (
    sdk_edge_contract.test_optional_gemini_id_is_local_only_and_signature_is_preserved
)
test_missing_result = (
    sdk_edge_contract.test_same_round_missing_or_wrong_results_never_reach_http
)
test_signature_isolation = (
    sdk_edge_contract.test_signed_native_history_cannot_be_forged_in_another_instance
)
test_bad_http_json = (
    sdk_edge_contract.test_bad_http_json_is_nonretryable_and_full_text_is_audited
)
test_config_isolation = (
    sdk_edge_contract.test_configuration_is_copied_and_attempt_budget_is_finite
)
test_private_projection = sdk_edge_contract.test_no_secret_or_referee_projection_is_sent

test_game_rule = (
    sdk_integration.test_rule_failure_same_id_replays_before_new_id_correction
)

test_usage_types = sdk_edge_contract.test_raw_usage_cannot_be_coerced_by_sdk_models

test_echoed_secret = (
    sdk_integration.test_echoed_credential_never_reaches_sql_wal_or_logs
)

test_unpriced_tier = (
    sdk_edge_contract.test_unpriced_service_dimension_marks_cost_incomplete
)


@pytest.mark.parametrize("case", billing_cases("openai"))
async def test_fix_raw_billing(adapter, case, tmp_path):
    await sdk_fix_contract.check_billing(adapter, case, tmp_path)


async def test_fix_native_secret(adapter, tmp_path, caplog):
    await sdk_fix_contract.check_native_secret(adapter, tmp_path, caplog)


async def test_fix_factory_headers(adapter, monkeypatch, caplog):
    await sdk_fix_contract.check_factory_headers(adapter, monkeypatch, caplog)


@pytest.mark.parametrize(
    "attack", ["host", "scheme", "port", "query", "path", "userinfo"]
)
async def test_fix_wrong_target(adapter, attack):
    await sdk_fix_contract.check_wrong_target(adapter, attack)


async def test_fix_sdk_wrong_target(adapter):
    await sdk_fix_contract.check_sdk_wrong_target(adapter)


@pytest.mark.parametrize("field", sdk_count_contract.OUTPUT_FIELDS)
@pytest.mark.parametrize("problem", sdk_count_contract.PROBLEMS)
async def test_inclusive_output_count(adapter, field, problem, tmp_path):
    await sdk_count_contract.check_output(adapter, field, problem, tmp_path)


@pytest.mark.parametrize("field", ["text_tokens", "cached_tokens"])
@pytest.mark.parametrize("problem", sdk_count_contract.PROBLEMS)
async def test_inclusive_prompt_count(adapter, field, problem, tmp_path):
    await sdk_count_contract.check_prompt(adapter, field, problem, tmp_path)


@pytest.mark.parametrize(
    "details", [None, {}, dict.fromkeys(sdk_count_contract.OUTPUT_FIELDS, 37)]
)
async def test_nullable_or_overlapping_output_details(adapter, details, tmp_path):
    await sdk_count_contract.check_round(
        adapter, sdk_count_contract.document(details), "nullable", tmp_path
    )


async def test_omitted_output_details(adapter, tmp_path):
    response = sdk_count_contract.document({})
    response["usage"].pop("completion_tokens_details")
    await sdk_count_contract.check_round(adapter, response, "missing", tmp_path)


@pytest.mark.parametrize("variant", ["missing", "null", "empty"])
async def test_unavailable_cached_input_stays_unknown(adapter, variant, tmp_path):
    response = sdk_count_contract.document({})
    response["usage"]["prompt_tokens_details"] = None
    if variant == "missing":
        response["usage"].pop("prompt_tokens_details")
    elif variant == "empty":
        response["usage"]["prompt_tokens_details"] = {}
    await sdk_count_contract.check_round(adapter, response, "missing-cached", tmp_path)
