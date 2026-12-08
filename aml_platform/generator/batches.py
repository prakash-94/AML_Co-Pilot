"""Builds one batch as rows ready to write.

Batch 0 is the reference data. Batches 1..N each hold one group of customers and everything they did.
A batch depends only on the recipe, the code and its number, never on how many parts the dataset has
(D-074). So it can be rebuilt on its own, and only one batch is held in memory at a time.
"""

from datetime import datetime, time

from aml_platform import model
from aml_platform.generator import posting, prices, reference
from aml_platform.generator.activity import Ledger, stamp
from aml_platform.generator.background import add_background
from aml_platform.generator.c6.plant import plant as plant_c6
from aml_platform.generator.config import GeneratorConfig
from aml_platform.generator.history import add_history
from aml_platform.generator.population import Cell, build_cell
from aml_platform.generator.scenarios import plan, plant
from aml_platform.generator.seeded import stream

LANDING, ANSWERS = "landing", "eval"
LATE = "@late"  # marks the rows of a feed that arrive after the cut-off: the same feed and folder, a separate file (D-152)


def _money(value) -> str | None:
    """Input: a number or None. Output: its two-decimal text."""
    return None if value is None else f"{value:.2f}"


def _party_rows(cell: Cell) -> dict[str, list[dict]]:
    """Output: rows for customers, accounts, companies and outside parties."""
    cfg = cell.cfg
    day = lambda offset: cfg.day(offset).isoformat()
    return {
        "customer": [
            {
                "customer_id": c.customer_id,
                "customer_type": c.customer_type,
                "business_id": c.business.business_id if c.business else None,
                "onboarding_date": day(c.onboarding_day),
                "onboarding_location_id": c.primary.home_location_id,
                "residence_country_code": c.residence,
                "customer_status": "ACTIVE",
                "full_name": c.full_name,
                **c.personal,
            }
            for c in cell.customers
        ],
        "kyc_profile": [row for c in cell.customers for row in c.kyc_rows],
        "account": [
            {
                "account_id": a.account_id,
                "account_type": a.account_type,
                "currency_code": a.currency,
                "opened_date": day(a.opened_day),
                "closed_date": None,
                "account_status": a.status,
                "home_location_id": a.home_location_id,
            }
            for a in cell.accounts.values()
        ],
        "account_holder": cell.holders,
        "business": [
            {
                **({"registration_identifier": reference.registration_identifier(cfg, b.business_id)} if cfg.data_model == "DM2" else {}),
                "business_id": b.business_id,
                "legal_name": b.legal_name,
                "industry_code": b.industry,
                "incorporation_date": day(b.incorporated_day),
                "registration_country_code": b.country,
                "registered_address": b.address,
                "employee_count": None if b.employees is None else str(b.employees),
                "declared_annual_revenue_usd": _money(b.revenue),
                "expected_monthly_cash_usd": _money(b.expected_cash),
            }
            for b in cell.businesses
        ],
        "business_ownership": cell.ownership,
        "counterparty": [
            {
                "counterparty_id": p.counterparty_id,
                "counterparty_type": p.party_type,
                "business_id": p.business.business_id if p.business else None,
                "category_code": p.category,
                "country_code": p.country,
                "bank_identifier": p.bank_identifier,
                "first_seen_date": day(
                    p.first_seen_day
                    if p.paid_from_day is None
                    else min(p.first_seen_day, p.paid_from_day)
                ),
                "display_name": p.name,
            }
            for p in cell.counterparties
        ],
    }


def _equipment_rows(cell: Cell) -> dict[str, list[dict]]:
    """Output: rows for devices, network addresses and wallets."""
    moment = lambda offset: stamp_day(cell.cfg, offset)
    return {
        "device": [
            {
                "device_id": d.device_id,
                "device_type": d.device_type,
                "os_family": d.os_family,
                "first_seen_at": moment(d.first_seen_day),
            }
            for d in cell.devices
        ],
        "ip_address": [
            {
                "ip_id": i.ip_id,
                "ip_address_text": i.text,
                "ip_country_code": i.country,
                "network_type": i.network_type,
                "is_anonymizer": "true" if i.anonymizer else "false",
            }
            for i in cell.ips
        ],
        "crypto_wallet": [
            {
                "wallet_id": w.wallet_id,
                "wallet_address": w.address,
                "blockchain": w.chain,
                "owner_customer_id": w.owner_customer_id,
                "owner_counterparty_id": w.owner_counterparty_id,
                "service_category": w.category,
                "first_seen_at": moment(w.first_seen_day),
            }
            for w in cell.wallets
        ],
    }


def stamp_day(cfg: GeneratorConfig, offset: int) -> str:
    """Input: days from the period start. Output: midnight on that day, in the files' time format."""
    return stamp(datetime.combine(cfg.day(offset), time(0)))


def _shuffled(cfg: GeneratorConfig, batch: int, name: str, rows: list[dict]) -> list[dict]:
    """Output: the rows in a repeatable random order, so planted rows are not grouped together (design rule L2)."""
    rows = list(rows)
    stream(cfg.seed, "row-order", batch, name).shuffle(rows)
    return rows


def _ordered(
    rows: list[dict], columns: list[str], name: str, optional: frozenset = frozenset()
) -> list[dict]:
    """Output: rows with exactly the approved columns. Input: rows, the model's columns, the table name and the columns a row may leave out.

    A left-out optional column is written empty. For data model DM1 `optional` is empty, so nothing changes there.
    Raises ValueError when a row has missing or extra columns.
    """
    result = []
    for row in rows:
        public = {k: v for k, v in row.items() if not k.startswith("_")}
        if not set(public) <= set(columns) or not set(columns) - set(public) <= optional:
            raise ValueError(
                f"{name}: columns differ from the model: {sorted(set(public) ^ set(columns))}"
            )
        result.append({column: public.get(column) for column in columns})
    return result


def _added(columns: list[str], original: list[str] | None) -> frozenset:
    """Input: a table's columns in this data model and in DM1 (None when DM1 has no such table). Output: the columns DM2 added."""
    return frozenset(columns) - frozenset(original or ())


def build_batch(
    cfg: GeneratorConfig, batch: int, parts: int = 1
) -> dict[tuple[str, str], list[dict]]:
    """Input: a recipe, a batch number from 0 counted over all parts, and how many parts are planned.

    Output: (area, table or feed) -> rows. parts only limits which batch numbers are accepted; it has
    no effect on the rows. Raises ValueError for a batch number outside the plan, and GenerationError
    when a pattern cannot be planted.
    """
    cfg.validate()
    if not 0 <= batch <= cfg.batches * parts:
        raise ValueError(f"batch must be 0 to {cfg.batches * parts}")
    typologies = model.typologies()
    ref = reference.build(cfg, typologies)
    # DM1 is the default and gives exactly the columns it always did. The c6 profile writes DM2: its extra columns are
    # filled where this step has content for them and left empty otherwise (D-144, D-150).
    c6 = cfg.profile == "c6"
    original_feeds = model.feed_columns()
    feeds, answers = model.feed_columns(cfg.data_model), {}
    new_feeds = {name: [] for name in feeds if name not in original_feeds}
    if batch == 0:
        landing = {**ref.rows, **new_feeds}
        if c6:
            landing["watchlist_alias"] = reference.base_list_extras(cfg, ref.rows["watchlist_entry"])
            landing["commodity_price_history"] = prices.history_rows(cfg)
    else:
        cell = build_cell(cfg, ref, batch)
        ledger = Ledger(cell)
        part = cfg.locate(batch)[0] + 1
        aliases: list[dict] = []
        if c6:
            answers, aliases = plant_c6(ledger, part)
        else:
            answers = plant(ledger, plan(cfg, [code for code, _ in typologies], part)[batch])
        add_background(ledger, cfg.payments_per_batch)
        history = add_history(ledger)
        landing = {
            **_party_rows(cell),
            **_equipment_rows(cell),
            **history,
            "payment_transaction": ledger.payments,
            "digital_session": ledger.sessions,
            "trade_invoice": ledger.invoices,
            "shipment": ledger.shipments,
            "crypto_event": ledger.crypto_events,
            "watchlist_entry": ledger.watchlist,
        }
        if c6:
            landing["watchlist_alias"] = aliases
            referenced = {e["linked_transaction_id"] for e in ledger.crypto_events} | {
                r["transaction_id"] for r in history["legacy_alert_transaction"]
            } | {p["reversal_of_transaction_id"] for p in ledger.payments}
            on_time, late = posting.split_late(cfg, ledger, referenced)
            landing["payment_transaction"] = on_time
            if late:
                landing["payment_transaction" + LATE] = late
            # a record that points at a late payment arrives with it, so what is known at the cut-off holds together
            waiting = {p["transaction_id"] for p in late}
            followers = [e for e in ledger.crypto_events if e["linked_transaction_id"] in waiting]
            if followers:
                landing["crypto_event"] = [e for e in ledger.crypto_events if e["linked_transaction_id"] not in waiting]
                landing["crypto_event" + LATE] = followers
            days = posting.lateness(ledger.payments)
            for record in answers["scenario_record"]:
                if record["record_type"] == "TRANSACTION" and record["record_id"] in days:
                    late_days = days[record["record_id"]]
                    record["arrived_late"], record["late_days"] = "true" if late_days > 0 else "false", str(late_days)
    output = {}
    for name, rows in landing.items():
        feed = name.removesuffix(LATE)
        optional = _added(feeds[feed], original_feeds.get(feed))
        output[(LANDING, name)] = _shuffled(cfg, batch, name, _ordered(rows, feeds[feed], feed, optional))
    for name, rows in answers.items():
        columns = model.answer_columns(name, cfg.data_model)
        original = model.answer_columns(name) if name in model.ANSWER_TABLES else None
        output[(ANSWERS, name)] = _ordered(rows, columns, name, _added(columns, original))
    return output
