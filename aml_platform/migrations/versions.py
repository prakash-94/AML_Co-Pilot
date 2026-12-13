"""The migrations of stage 6C, in order (D-141, D-142). Each is additive; none touches an existing row."""

from aml_platform.migrations import Migration

ROLES = "'PRIMARY','HUB','MEMBER','SOURCE','DESTINATION','OWNER','COUNTERPARTY','PASS_THROUGH'"
FAMILIES = "'FLOW','SHAPE','NEWNESS','LINK','CASH','GEOGRAPHY','PROFILE'"
RUN = [("run_id", "STRING", False)]

# M001: the finding contract (dictionary section J). A finding names its subjects, evidence,
# relationships, reasons, timestamps, scores and case candidate in separate records.
M001 = Migration(
    "M001",
    "Finding contract: subjects, reasons, relationships, quality, score, case candidates",
    tables={
        "finding_subject": (
            [("result_id", "STRING", False), ("subject_type", "STRING", False), ("subject_id", "STRING", False),
             ("role", "STRING", False), ("customer_id", "STRING", True), ("account_id", "STRING", True), *RUN],
            [f"role IN ({ROLES})", "subject_type IN ('CUSTOMER','ACCOUNT','COUNTERPARTY','BUSINESS','DEVICE','WALLET')"],
        ),
        "finding_reason": (
            [("result_id", "STRING", False), ("reason_no", "INT", False), ("signal_code", "STRING", False),
             ("family", "STRING", False), ("bundle_code", "STRING", False), ("strength", "DOUBLE", False),
             ("points", "INT", False), ("points_before_cap", "INT", False), ("counted", "BOOLEAN", False),
             ("plain_text", "STRING", False), ("base_facts", "STRING", False), ("reason_values", "STRING", False), *RUN],
            [f"family IN ({FAMILIES})", "strength BETWEEN 0 AND 1", "points >= 0 AND points_before_cap >= 0"],
        ),
        "finding_relationship": (
            [("result_id", "STRING", False), ("edge_id", "STRING", False), ("edge_type", "STRING", False),
             ("source_node_id", "STRING", False), ("target_node_id", "STRING", False), ("valid_from", "DATE", True),
             ("valid_to", "DATE", True), ("role", "STRING", False), *RUN],
            [],
        ),
        "finding_quality": (
            [("result_id", "STRING", False), ("evidence_completeness", "DOUBLE", False), ("required_slots", "INT", False),
             ("filled_slots", "INT", False), ("missing_slots", "STRING", False), ("data_quality_score", "DOUBLE", False),
             ("window_coverage", "DOUBLE", True), ("record_lag", "DOUBLE", True), ("identifier_coverage", "DOUBLE", True),
             ("quarantine_impact", "DOUBLE", True), ("baseline_maturity", "DOUBLE", True), ("screening_freshness", "DOUBLE", True),
             ("inputs_complete", "BOOLEAN", False), ("quality_label", "STRING", False), *RUN],
            ["evidence_completeness BETWEEN 0 AND 1", "data_quality_score BETWEEN 0 AND 1",
             "quality_label IN ('GOOD','PARTIAL','POOR')", "filled_slots <= required_slots"],
        ),
        "finding_score": (
            [("result_id", "STRING", False), ("detection_confidence", "DOUBLE", False), ("families_counted", "INT", False),
             ("bundles_counted", "INT", False), ("capped", "BOOLEAN", False), ("calibrated_precision_estimate", "DOUBLE", True),
             ("calibration_low", "DOUBLE", True), ("calibration_high", "DOUBLE", True), ("scoring_version", "STRING", False),
             ("escalation_policy", "STRING", False), *RUN],
            ["detection_confidence BETWEEN 0 AND 100", "escalation_policy IN ('NONE','SANCTIONS_AUTHORITATIVE')"],
        ),
        # A case candidate is a system grouping of findings. It has no owner, no review status and no
        # decision: a person accepts, escalates and decides in the Phase 7 workflow.
        "finding_group": (
            [("group_id", "STRING", False), ("as_of_date", "DATE", False), ("primary_typology", "STRING", False),
             ("typologies", "STRING", False), ("customer_count", "INT", False), ("account_count", "INT", False),
             ("finding_count", "INT", False), ("transaction_count", "INT", False), ("first_event_ts", "TIMESTAMP", True),
             ("last_event_ts", "TIMESTAMP", True), ("window_start", "DATE", False), ("window_end", "DATE", False),
             ("max_detection_confidence", "DOUBLE", False), ("status", "STRING", False),
             ("merged_into_group_id", "STRING", True), *RUN],
            ["status IN ('OPEN_CANDIDATE','UPDATED','MERGED','SUPERSEDED')", "window_end >= window_start"],
        ),
        "finding_group_member": (
            [("group_id", "STRING", False), ("result_id", "STRING", False), ("reason_for_grouping", "STRING", False), *RUN],
            [],
        ),
    },
    added_columns={
        "typology_result": [
            ("finding_version", "INT", True), ("supersedes_result_id", "STRING", True), ("first_event_ts", "TIMESTAMP", True),
            ("last_event_ts", "TIMESTAMP", True), ("first_recorded_ts", "TIMESTAMP", True), ("detected_asof_date", "DATE", True),
            ("status", "STRING", True),
        ],
    },
)

# M002: processing state, late arrivals, backfills and data quality (dictionary section K).
M002 = Migration(
    "M002",
    "Processing state, late-arrival log, backfill record, daily data quality",
    tables={
        "processing_state": (
            [("pipeline_name", "STRING", False), ("run_id", "STRING", False), ("watermark_recorded_date", "DATE", False),
             ("status", "STRING", False), ("code_version", "STRING", False), ("feature_set_version", "STRING", False),
             ("input_fingerprint", "STRING", False), ("rows_in", "BIGINT", False), ("rows_out", "BIGINT", False),
             ("seconds", "DOUBLE", False), ("started_at", "TIMESTAMP", False), ("finished_at", "TIMESTAMP", True)],
            ["status IN ('STARTED','SUCCEEDED','FAILED','ROLLED_BACK')"],
        ),
        "late_arrival_log": (
            [("transaction_id", "STRING", False), ("recorded_date", "DATE", False), ("event_date", "DATE", False),
             ("lag_days", "INT", False), ("source_feed", "STRING", True), ("affected_accounts", "INT", False),
             ("affected_customers", "INT", False), ("reevaluation_run_id", "STRING", True), ("findings_created", "INT", False),
             ("findings_superseded", "INT", False), ("logged_run_id", "STRING", False)],
            ["lag_days >= 0"],
        ),
        "backfill_run": (
            [("backfill_id", "STRING", False), ("from_date", "DATE", False), ("to_date", "DATE", False),
             ("scope", "STRING", False), ("new_build", "INT", False), ("compared_to_build", "INT", True),
             ("rows_same", "BIGINT", False), ("rows_changed", "BIGINT", False), ("rows_new", "BIGINT", False),
             ("reconciliation_passed", "BOOLEAN", False), ("promoted", "BOOLEAN", False), ("promoted_at", "TIMESTAMP", True)],
            ["to_date >= from_date"],
        ),
        "data_quality_daily": (
            [("feed", "STRING", False), ("as_of_date", "DATE", False), ("rows_recorded", "BIGINT", False),
             ("late_share", "DOUBLE", False), ("max_lag_days", "INT", False), ("null_identifier_share", "DOUBLE", False),
             ("quarantined_rows", "BIGINT", False), ("feed_gap_hours", "DOUBLE", False)],
            ["late_share BETWEEN 0 AND 1", "null_identifier_share BETWEEN 0 AND 1"],
        ),
    },
)

# M003: the ten Gold F2 tables of group 4a (stage 6C-4 step S3). Written out here, not read from
# gold/f2/schema.py, so that a later edit there cannot change what a database was given. F2 tables
# made before M003 existed are never adopted: applying the list refuses them first (see
# `_refuse_clashes` in this package). The build log holds `note` and allows ROLLED_BACK, which
# is written when a build is abandoned or rolled back (`gold/f2/lifecycle.py`, D-166).
_BUILT = [("_gold_build", "INT", False), ("_run_id", "STRING", False),
          ("_built_at", "TIMESTAMP", False)]

M003 = Migration(
    "M003",
    "Gold F2: the seven feature tables, the build log, the catalog and the proof scratch table",
    tables={
        "flow_link": (
            [
                ("account_id", "STRING", False), ("as_of_date", "DATE", False),
                ("feature_set_version", "STRING", False), ("in_transaction_id", "STRING", False),
                ("out_transaction_id", "STRING", False),
                ("matched_amount_usd", "DECIMAL(18,2)", False), ("delay_hours", "DOUBLE", False),
                ("out_party_type", "STRING", False), ("out_party_id", "STRING", True),
                ("matching_rule", "STRING", False), *_BUILT,
            ],
            [
                "matched_amount_usd > 0",
                "delay_hours >= 0 AND delay_hours <= 168",
            ],
        ),
        "flow_path": (
            [
                ("path_id", "STRING", False), ("as_of_date", "DATE", False),
                ("feature_set_version", "STRING", False), ("origin_node_type", "STRING", False),
                ("origin_node_id", "STRING", True), ("end_node_type", "STRING", False),
                ("end_node_id", "STRING", True), ("hops", "INT", False),
                ("start_ts", "TIMESTAMP", False), ("end_ts", "TIMESTAMP", False),
                ("total_hours", "DOUBLE", False), ("start_amount_usd", "DECIMAL(18,2)", False),
                ("end_amount_usd", "DECIMAL(18,2)", False), ("retained_share", "DOUBLE", False),
                ("distinct_customers", "INT", False), ("distinct_accounts", "INT", False),
                ("crosses_border", "BOOLEAN", False), ("path_type", "STRING", False),
                ("truncated", "BOOLEAN", False), *_BUILT,
            ],
            [
                "hops >= 2 AND hops <= 4",
                "total_hours >= 0",
                "retained_share >= 0 AND retained_share <= 1",
                "path_type IN ('CHAIN','SPLIT','MERGE','CYCLE')",
            ],
        ),
        "flow_path_hop": (
            [
                ("path_id", "STRING", False), ("hop_index", "INT", False),
                ("feature_set_version", "STRING", False), ("transaction_id", "STRING", False),
                ("from_node_id", "STRING", True), ("to_node_id", "STRING", True),
                ("amount_usd", "DECIMAL(18,2)", False),
                ("delay_hours_from_previous", "DOUBLE", True), ("event_ts", "TIMESTAMP", False),
                ("recorded_ts", "TIMESTAMP", False), *_BUILT,
            ],
            [
                "hop_index >= 1 AND hop_index <= 4",
            ],
        ),
        "signal_account_daily": (
            [
                ("account_id", "STRING", False), ("as_of_date", "DATE", False),
                ("feature_set_version", "STRING", False), ("tx_count_3d", "INT", False),
                ("tx_count_14d", "INT", False), ("in_usd_3d", "DECIMAL(18,2)", False),
                ("in_usd_14d", "DECIMAL(18,2)", False), ("out_usd_3d", "DECIMAL(18,2)", False),
                ("out_usd_14d", "DECIMAL(18,2)", False), ("near_cash_count_3d", "INT", False),
                ("near_cash_count_14d", "INT", False),
                ("max_near_cash_in_any_7d_90d", "INT", False),
                ("tx_burst_ratio_7d_90d", "DOUBLE", True),
                ("in_burst_ratio_7d_90d", "DOUBLE", True),
                ("out_burst_ratio_7d_90d", "DOUBLE", True), ("peak_day_tx_count_30d", "INT", False),
                ("active_days_30d", "INT", False), ("cash_gap_cv_90d", "DOUBLE", True),
                ("round_amount_share_30d", "DOUBLE", True), ("forwarded_share_24h", "DOUBLE", True),
                ("forwarded_share_72h", "DOUBLE", True), ("forwarded_share_7d", "DOUBLE", True),
                ("retained_share_30d", "DOUBLE", True), ("dwell_p25_hours_30d", "DOUBLE", True),
                ("dwell_p50_hours_30d", "DOUBLE", True), ("dwell_p75_hours_30d", "DOUBLE", True),
                ("forwarded_to_top_party_share_30d", "DOUBLE", True),
                ("net_flow_ratio_30d", "DOUBLE", True),
                ("new_payee_value_share_30d", "DOUBLE", True),
                ("new_payer_value_share_30d", "DOUBLE", True),
                ("distinct_new_payees_7d", "INT", False), ("distinct_new_payers_7d", "INT", False),
                ("first_time_payee_large_count_30d", "INT", False),
                ("bank_new_counterparty_share_30d", "DOUBLE", True),
                ("account_age_days", "INT", True), ("dormant_days_before_activity", "INT", True),
                ("late_recorded_share_30d", "DOUBLE", True),
                ("max_record_lag_days_30d", "INT", True), ("complete_30d", "BOOLEAN", False),
                ("complete_90d", "BOOLEAN", False), *_BUILT,
            ],
            [
                (
                    "forwarded_share_24h IS NULL OR (forwarded_share_24h >= 0 AND "
                    "forwarded_share_24h <= 1)"
                ),
                (
                    "forwarded_share_72h IS NULL OR (forwarded_share_72h >= 0 AND "
                    "forwarded_share_72h <= 1)"
                ),
                (
                    "forwarded_share_7d IS NULL OR (forwarded_share_7d >= 0 AND forwarded_share_7d "
                    "<= 1)"
                ),
                (
                    "retained_share_30d IS NULL OR (retained_share_30d >= 0 AND retained_share_30d "
                    "<= 1)"
                ),
                (
                    "forwarded_to_top_party_share_30d IS NULL OR (forwarded_to_top_party_share_30d "
                    ">= 0 AND forwarded_to_top_party_share_30d <= 1)"
                ),
                (
                    "new_payee_value_share_30d IS NULL OR (new_payee_value_share_30d >= 0 AND "
                    "new_payee_value_share_30d <= 1)"
                ),
                (
                    "new_payer_value_share_30d IS NULL OR (new_payer_value_share_30d >= 0 AND "
                    "new_payer_value_share_30d <= 1)"
                ),
                (
                    "bank_new_counterparty_share_30d IS NULL OR (bank_new_counterparty_share_30d "
                    ">= 0 AND bank_new_counterparty_share_30d <= 1)"
                ),
                (
                    "round_amount_share_30d IS NULL OR (round_amount_share_30d >= 0 AND "
                    "round_amount_share_30d <= 1)"
                ),
                (
                    "late_recorded_share_30d IS NULL OR (late_recorded_share_30d >= 0 AND "
                    "late_recorded_share_30d <= 1)"
                ),
                (
                    "net_flow_ratio_30d IS NULL OR (net_flow_ratio_30d >= -1 AND "
                    "net_flow_ratio_30d <= 1)"
                ),
                "forwarded_share_24h IS NULL OR forwarded_share_24h <= forwarded_share_72h",
                "forwarded_share_72h IS NULL OR forwarded_share_72h <= forwarded_share_7d",
            ],
        ),
        "signal_customer_daily": (
            [
                ("customer_id", "STRING", False), ("as_of_date", "DATE", False),
                ("feature_set_version", "STRING", False), ("own_accounts_active_7d", "INT", False),
                ("new_accounts_30d", "INT", False),
                ("cross_account_forward_share_7d", "DOUBLE", True),
                ("cash_conductors_all_accounts_7d", "INT", True),
                ("cash_conductors_all_accounts_30d", "INT", True),
                ("cash_conductors_all_accounts_90d", "INT", True),
                ("shared_conductor_customers_30d", "INT", False),
                ("shared_device_customers_7d", "INT", False),
                ("shared_device_customers_30d", "INT", False),
                ("shared_device_customers_90d", "INT", False),
                ("late_recorded_share_30d", "DOUBLE", True), ("complete_30d", "BOOLEAN", False),
                ("complete_90d", "BOOLEAN", False), *_BUILT,
            ],
            [
                (
                    "cross_account_forward_share_7d IS NULL OR (cross_account_forward_share_7d >= "
                    "0 AND cross_account_forward_share_7d <= 1)"
                ),
                (
                    "late_recorded_share_30d IS NULL OR (late_recorded_share_30d >= 0 AND "
                    "late_recorded_share_30d <= 1)"
                ),
            ],
        ),
        "baseline_metric_daily": (
            [
                ("customer_id", "STRING", False), ("as_of_date", "DATE", False),
                ("metric_code", "STRING", False), ("feature_set_version", "STRING", False),
                ("value_30d", "DOUBLE", False), ("base_median", "DOUBLE", True),
                ("base_mad", "DOUBLE", True), ("baseline_windows", "INT", False),
                ("robust_z", "DOUBLE", True), ("history_days", "INT", False),
                ("maturity", "STRING", False), ("peer_group_id", "STRING", True),
                ("peer_z", "DOUBLE", True), *_BUILT,
            ],
            [
                (
                    "metric_code IN ('IN_USD', 'OUT_USD', 'TX_COUNT', 'CASH_USD', 'NEW_PARTIES', "
                    "'NEAR_LIMIT_CASH')"
                ),
                "maturity IN ('MATURE','YOUNG','NONE')",
                "robust_z IS NULL OR (robust_z >= -10 AND robust_z <= 10)",
                "history_days >= 0",
            ],
        ),
        "baseline_peer_daily": (
            [
                ("peer_group_id", "STRING", False), ("as_of_date", "DATE", False),
                ("metric_code", "STRING", False), ("feature_set_version", "STRING", False),
                ("members", "INT", False), ("peer_median", "DOUBLE", False),
                ("peer_mad", "DOUBLE", False), *_BUILT,
            ],
            [
                "members >= 1",
            ],
        ),
        "build_log_f2": (
            [
                ("build", "INT", False), ("f1_build", "INT", False),
                ("fingerprint", "STRING", False), ("feature_set_version", "STRING", False),
                ("status", "STRING", False), ("at", "TIMESTAMP", False), ("note", "STRING", True),
            ],
            [
                "status IN ('STARTED','SUCCEEDED','ROLLED_BACK')",
                "build >= 1",
                "f1_build >= 1",
            ],
        ),
        "feature_catalog_f2": (
            [
                ("table_name", "STRING", False), ("column_name", "STRING", False),
                ("data_type", "STRING", False), ("meaning", "STRING", False),
                ("window_days", "INT", True), ("timing", "STRING", False),
                ("feature_set_version", "STRING", False), *_BUILT,
            ],
            [],
        ),
        "proof_activity_f2": (
            [
                ("transaction_id", "STRING", False), ("account_id", "STRING", False),
                ("direction", "STRING", False), ("event_ts", "TIMESTAMP", False),
                ("event_date", "DATE", False), ("transaction_type", "STRING", False),
                ("amount_usd", "DECIMAL(18,2)", False), ("other_account_id", "STRING", True),
                ("other_counterparty_id", "STRING", True), ("other_country_code", "STRING", True),
                ("location_id", "STRING", True), ("is_cash", "BOOLEAN", False),
                ("transaction_status", "STRING", False), ("is_reversal", "BOOLEAN", False),
                ("own_country_code", "STRING", True), ("recorded_date", "DATE", True),
                ("reversed_recorded_date", "DATE", True), ("hours_since_inflow", "DOUBLE", True),
                ("quiet_days_before", "INT", True), ("party_first_date", "DATE", True),
                ("location_idle_days", "INT", True), ("circle2_known_date", "DATE", True),
                ("circle3_known_date", "DATE", True), *_BUILT,
            ],
            [],
        ),
    },
    append_only=("build_log_f2",),
)

# The figures a customer is compared with differ from one customer to the next, because each is left
# out of their own (D-167), so they sit on the customer's row. M003 is history and is not edited.
M004 = Migration(
    "M004",
    "Gold F2: the peer figures each customer is compared with, on baseline_metric_daily",
    added_columns={
        "baseline_metric_daily": (
            ("peer_count", "INT", True),
            ("peer_median", "DOUBLE", True),
            ("peer_mad", "DOUBLE", True),
        ),
    },
    drop_added_on_rollback=True,
)

MIGRATIONS = (M001, M002, M003, M004)
