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

MIGRATIONS = (M001, M002)
