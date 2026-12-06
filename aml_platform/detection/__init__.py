"""The AML detection engine (Phase 6): fixed code over Gold, for every customer. No AI language model
is used anywhere here (D-126).

Two paths share one set of rule definitions:
- the slow path (batch.py) reads Gold and records findings, evidence and scores;
- the fast path (stream/) decides each payment from facts held in memory (D-125).
The machine blocks only what a written rule makes certain, holds high risk for a person, and files
nothing (D-124). Detection never reads the answer key; only evaluation/ does, and nothing here
imports it (D-123).
"""

STAGE = "6A"
DETECTOR_VERSION = "D3"  # raised when a rule or a limit changes (D2: D-130; D3: D-133)
SCORING_VERSION = "S1"

# Scores and tiers.
HIGH, MEDIUM = 70, 40
HOLD_SCORE = HIGH  # a payment that is evidence of a rule at or above this is held (D-124)
EPISODE_GAP_DAYS = 30  # trigger days no further apart than this belong to one finding

# Gold and Silver tables detection may read. Nothing else, and never the answer key.
GOLD_READ = (
    "account_activity",
    "account_window",
    "account_behaviour_daily",
    "customer_window",
    "customer_behaviour_daily",
    "customer_features_daily",
    "transaction_indicator",
)
# `customer` is read only for customer_id and customer_type (a business and a person behave alike
# only by accident); nothing from the restricted names or the KYC table (D-120, D-130).
SILVER_READ = ("account", "account_holder", "customer", "payment_transaction", "digital_session")

STREAM, ACTOR = "detection_run", "detection_engine"  # its own audit chain; never a person
RUN_PREFIX = "DET_"


def tier(score: int) -> str:
    """Input: a score from 0 to 100. Output: LOW, MEDIUM or HIGH."""
    if score >= HIGH:
        return "HIGH"
    return "MEDIUM" if score >= MEDIUM else "LOW"
