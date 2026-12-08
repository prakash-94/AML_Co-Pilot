"""Bronze and Silver under data model DM2 (D-144, D-148): loading, identifier tokens and privacy.

DM1 stays the default and unchanged: the existing Bronze and Silver tests cover it, and the first group of
tests here shows that every default call still gives what DM1 always gave. A small c6 dataset (the dry-run
recipe) is generated, released, loaded into Bronze and built into Silver on the local stand-in, with the DM2
contracts. Nothing here uses Databricks, a migration or a full-size dataset.

The generator's c6 data hold identifiers and aliases since step 5; the tests of the token rules add a few made-up
rows of their own, like the practice area does, so each rule has a case.
"""

import hashlib
import json
import re
import shutil
from dataclasses import replace

import pytest

from aml_platform import model
from aml_platform.bronze import Places as BronzePlaces
from aml_platform.bronze import contract as bronze_contract
from aml_platform.bronze import loader, release
from aml_platform.bronze import tables as bronze_tables
from aml_platform.cloud import DATASETS
from aml_platform.cloud import job as cloud_job
from aml_platform.generator import writer
from aml_platform.generator.config import C6_DRY
from aml_platform.silver import Places, checks, contract, load, transform, values
from aml_platform.silver import tables as silver_tables
from aml_platform.silver.local import SilverSpark

BASELINE = json.load(open(__file__.replace("test_platform_c6_contracts.py", "dm1_baseline.json"), encoding="utf-8"))  # noqa: SIM115
KEY = "unit-test-key-not-a-secret"
CATALOG = DATASETS["normal"]["catalog"]
BRONZE2, SILVER2 = BronzePlaces(CATALOG, data_model="DM2"), Places(CATALOG, data_model="DM2")
NOW = "2026-12-06T10:00:00Z"
NEW_FEEDS = {"watchlist_alias", "commodity_price_history"}
NEW_SILVER = {"silver.watchlist_alias", "silver.commodity_price_history"}
EVAL_TABLES = ("scenario", "scenario_entity", "scenario_record", "scenario_template", "scenario_link")
# These tests are about loading, not about statistics, so they use half the payments of the dry run to stay quick.
SMALL = replace(C6_DRY, payments=5000)

# Two raw identifiers that exist nowhere else, so a search for them proves where they are.
PERSON_ID, COMPANY_ID = "ZZ-PERSON-ID-4471-RAW", "ZZ-COMPANY-REG-9902-RAW"


# ---------- DM1 is still what it was ----------


def test_every_default_call_still_gives_dm1():
    assert bronze_contract.feeds() == bronze_contract.feeds("DM1") == BASELINE["feeds"]
    assert bronze_contract.required() == bronze_contract.required("DM1")
    assert bronze_contract.keys() == bronze_contract.keys("DM1")
    assert bronze_contract.links() == bronze_contract.links("DM1")
    assert contract.units() == contract.units("DM1") and contract.decimals() == contract.decimals("DM1")
    assert BronzePlaces("c").data_model == Places("c").data_model == "DM1"
    assert BronzePlaces.practice("c").data_model == Places.practice("c").data_model == "DM1"
    assert BronzePlaces("c") == BronzePlaces("c", data_model="DM1") and Places("c") == Places("c", data_model="DM1")


def test_the_dm1_silver_tables_are_the_27_it_always_had():
    expected = sorted(full for full, t in model.tables("DM1").items() if t["source_feed"])
    assert sorted(p.full for p in contract.tables()) == expected and len(expected) == 27
    assert not NEW_SILVER & set(expected)
    assert all(col.by is None for part in contract.tables() for col in part.columns)  # no typed token in DM1


def test_a_dm1_release_list_is_read_exactly_as_before(tmp_path):
    body = {"release_format": 1, "part": 1, "source_files": [
        {"path": "location/batch=0000/part-0000.parquet", "feed": "location", "rows": 1, "bytes": 5, "sha256": "a" * 64}]}
    (tmp_path / "part=0001.json").write_text(json.dumps(body), encoding="utf-8")
    entries = release.read_releases(tmp_path)
    assert entries == [{**body["source_files"][0], "part": 1}]  # no data_model key is added for DM1
    with pytest.raises(release.ReleaseError, match="DM1"):
        release.read_releases(tmp_path, "DM2")  # a DM1 list is never read as DM2


def test_a_dm2_release_list_is_never_read_as_dm1(tmp_path):
    body = {"release_format": 1, "part": 1, "data_model": "DM2", "source_files": [
        {"path": "watchlist_alias/batch=0000/part-0000.parquet", "feed": "watchlist_alias", "rows": 0, "bytes": 5, "sha256": "b" * 64}]}
    (tmp_path / "part=0001.json").write_text(json.dumps(body), encoding="utf-8")
    assert release.read_releases(tmp_path, "DM2")[0]["data_model"] == "DM2"
    with pytest.raises(release.ReleaseError, match="DM2"):
        release.read_releases(tmp_path)


# ---------- the DM2 contracts add only the approved things ----------


def test_the_dm2_feeds_are_dm1_plus_the_approved_additions():
    old, new = bronze_contract.feeds("DM1"), bronze_contract.feeds("DM2")
    assert set(new) - set(old) == NEW_FEEDS
    assert all(new[feed][: len(cols)] == cols for feed, cols in old.items())
    assert sorted(f for f in old if new[f] != old[f]) == ["business", "watchlist_entry"]  # only these two feeds grow
    assert new["watchlist_entry"][-5:] == ["identifier_type", "identifier_value", "alias_group_id", "program_code", "program_name"]
    assert new["business"][-1] == "registration_identifier"


def test_the_dm2_silver_tables_are_dm1_plus_two_new_ones():
    old = [p.full for p in contract.tables("DM1")]
    new = [p.full for p in contract.tables("DM2")]
    assert set(new) - set(old) == NEW_SILVER and set(old) <= set(new) and len(new) == 29
    assert contract.decimals("DM2") == contract.decimals("DM1")  # no new number type to register
    order = [u.feed for u in contract.units("DM2")]
    assert order.index("watchlist_entry") < order.index("watchlist_alias") and order.index("commodity") < order.index("commodity_price_history")


def test_the_dm2_required_values_keys_and_links_cover_the_new_feeds():
    assert bronze_contract.keys("DM2")["watchlist_alias"] == ["alias_id"]
    assert ("watchlist_alias", "watchlist_entry_id", "watchlist_entry", "watchlist_entry_id") in bronze_contract.links("DM2")
    assert ("commodity_price_history", "hs_code", "commodity", "hs_code") in bronze_contract.links("DM2")
    assert "identifier_value" not in bronze_contract.required("DM2")["watchlist_entry"]  # optional: DM1 data stay valid
    assert "registration_identifier" not in bronze_contract.required("DM2")["business"]


def test_only_a_listed_identifier_has_a_typed_domain():
    typed = {(p.full, c.name): c.by for p in contract.tables("DM2") for c in p.columns if c.by}
    assert typed == contract.TYPED_TOKENS
    entry = next(p for p in contract.tables("DM2") if p.full == "silver.watchlist_entry")
    column = next(c for c in entry.columns if c.name == "identifier_token")
    assert (column.how, column.raw) == ("token", "identifier_value")
    assert dict(column.by[1]) == {"NATIONAL_ID": "national_id", "COMPANY_REGISTRATION": "registration_identifier"}
    registration = next(c for p in contract.tables("DM2") for c in p.columns if c.name == "registration_id_token")
    assert (registration.how, registration.raw, registration.by) == ("token", "registration_identifier", None)


def test_evaluation_only_tables_are_in_no_bronze_or_silver_contract():
    for data_model in ("DM1", "DM2"):
        assert not set(EVAL_TABLES) & set(bronze_contract.feeds(data_model))
        assert not any(".scenario" in p.full or p.full.startswith("eval.") for p in contract.tables(data_model))
        assert all(model.tables(data_model)[p.full]["schema"] != "eval" for p in contract.tables(data_model))
    assert all(t["source_feed"] is None for full, t in model.tables("DM2").items() if t["schema"] == "eval")


# ---------- a small c6 dataset through Bronze and Silver ----------


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """One accepted part of the small c6 dataset (generated once)."""
    base = tmp_path_factory.mktemp("c6_made")
    layout = cloud_job.layout_for(str(base), CATALOG)
    writer.generate(SMALL, layout, parts=1, save_by="part")
    writer.accept_parts(layout, SMALL, 1, "CHK_TEST")
    return base


class Stack:
    """A stand-in with the small c6 data released and loaded into Bronze, and Silver built from it."""

    def __init__(self, tmp_path, made):
        self.volumes = tmp_path / "volumes"
        shutil.copytree(made, self.volumes)
        self.layout = cloud_job.layout_for(str(self.volumes), CATALOG)
        self.spark = SilverSpark(self.volumes)
        self.run_sql = cloud_job.sql_runner(self.spark)
        self.releases = tmp_path / "releases"
        bronze_tables.provision(self.run_sql, BRONZE2, ["landing.releases"])
        transform.register(self.spark, KEY)
        silver_tables.provision(self.run_sql, SILVER2)
        release.publish(self.layout, SMALL, self.releases, 1)
        self.loaded = loader.load(self.spark, self.run_sql, BRONZE2, self.layout.landing, self.releases, code_version="t")
        self.first = load.build(self.run_sql, SILVER2, "SLV_T1", NOW)

    def one(self, query: str):
        """Output: the first value of the first row of a query."""
        return next(iter(self.run_sql(query)[0].values()))

    def rows(self, table: str) -> list[dict]:
        """Output: every row of a table (full name)."""
        return self.run_sql(f"SELECT * FROM {table}")


@pytest.fixture(scope="module")
def clean(tmp_path_factory, made):
    """Silver built from the generated c6 data alone. Tests must not change it."""
    stack = Stack(tmp_path_factory.mktemp("c6_clean"), made)
    stack.results = checks.run(stack.run_sql, SILVER2)
    stack.value_results = values.run(stack.run_sql, SILVER2)
    return stack


def test_the_dm2_release_is_marked_and_lists_only_input_files(clean):
    entries = release.read_releases(clean.releases, "DM2")
    assert entries and {e["data_model"] for e in entries} == {"DM2"}
    assert {e["feed"] for e in entries} <= set(bronze_contract.feeds("DM2"))
    assert not any(e["path"].startswith(("eval", "scenario")) for e in entries)
    assert {e["feed"] for e in entries} >= NEW_FEEDS  # the new feeds are released
    assert sum(e["rows"] for e in entries if e["feed"] == "watchlist_alias") > 0  # filled from step 5 (D-150)
    assert sum(e["rows"] for e in entries if e["feed"] == "commodity_price_history") > 0  # filled from step 7 (D-153)
    with pytest.raises(release.ReleaseError):
        release.read_releases(clean.releases)  # DM1 refuses it


def test_bronze_loads_the_dm2_data_with_its_new_columns(clean):
    assert clean.loaded["status"] == "SUCCEEDED" and clean.loaded["rows_loaded"] > 0
    names = {r["tableName"] for r in clean.run_sql(f"SHOW TABLES IN {CATALOG}.bronze")}
    assert {f"{feed}_raw" for feed in bronze_contract.feeds("DM2")} <= names and not any("scenario" in n for n in names)
    assert clean.one(f"SELECT count(*) FROM {BRONZE2.table('watchlist_alias')}") > 0
    assert clean.one(f"SELECT count(*) FROM {BRONZE2.table('commodity_price_history')}") > 0
    columns = {r["col_name"] for r in clean.run_sql(f"DESCRIBE TABLE {BRONZE2.table('watchlist_entry')}")}
    assert {"identifier_type", "identifier_value", "alias_group_id", "program_code", "program_name"} <= columns
    assert clean.one(f"SELECT count(*) FROM {BRONZE2.table('watchlist_entry')} WHERE identifier_value IS NOT NULL") > 0
    assert clean.one(f"SELECT count(*) FROM {BRONZE2.table('business')} WHERE registration_identifier IS NULL") == 0


def test_silver_holds_every_bronze_row_including_the_alias_rows(clean):
    assert clean.one(f"SELECT count(*) FROM {SILVER2.table('silver.watchlist_alias')}") == clean.one(
        f"SELECT count(*) FROM {BRONZE2.table('watchlist_alias')}") > 0
    assert clean.one(f"SELECT count(*) FROM {SILVER2.table('silver.commodity_price_history')}") == clean.one(
        f"SELECT count(*) FROM {BRONZE2.table('commodity_price_history')}") > 0
    assert clean.one(f"SELECT count(*) FROM {SILVER2.table('silver.payment_transaction')}") == clean.one(
        f"SELECT count(*) FROM {BRONZE2.table('payment_transaction')}")
    assert clean.one(f"SELECT count(*) FROM {SILVER2.quarantine}") == 0
    silver_columns = {r["col_name"] for r in clean.run_sql(f"DESCRIBE TABLE {SILVER2.table('silver.watchlist_entry')}")}
    assert {"identifier_type", "identifier_token", "alias_group_id", "program_code", "program_name"} <= silver_columns
    assert "identifier_value" not in silver_columns  # the raw column never reaches Silver


def test_all_silver_checks_and_value_comparisons_pass_on_the_clean_dm2_data(clean):
    assert checks.failed(clean.results) == []
    assert [r.rule_id for r in clean.value_results if not r.passed] == []
    assert any(r.rule_id == "token_mapping:national_id" for r in clean.value_results)
    assert any(r.rule_id == "token_is_not_a_raw_value:registration_id_token" for r in clean.results)


def test_no_evaluation_table_exists_in_any_layer_of_the_stand_in(clean):
    for schema in ("bronze", "silver", "silver_restricted", "monitoring", "audit"):
        found = {r["tableName"] for r in clean.run_sql(f"SHOW TABLES IN {CATALOG}.{schema}")}
        assert not {n for n in found if "scenario" in n or n.startswith("eval")}, schema
    assert not [p for p in clean.layout.landing.iterdir() if "scenario" in p.name or p.name.startswith("eval")]


def test_no_generated_raw_identifier_reaches_silver_or_the_run_records(clean):
    raw = set()
    for feed, column in (("business", "registration_identifier"), ("watchlist_entry", "identifier_value"), ("customer", "national_id")):
        raw |= {r[column] for r in clean.run_sql(f"SELECT {column} FROM {BRONZE2.table(feed)} WHERE {column} IS NOT NULL")}
    assert len(raw) > 500  # companies, individuals and listed identifiers of the generated data
    for schema in ("silver", "silver_restricted", "monitoring", "audit"):
        for found in clean.run_sql(f"SHOW TABLES IN {CATALOG}.{schema}"):
            for row in clean.run_sql(f"SELECT * FROM {CATALOG}.{schema}.{found['tableName']}"):
                assert not raw & {v for v in row.values() if isinstance(v, str)}, f"{schema}.{found['tableName']}"


# ---------- late arrivals: a later release, loaded after the first one (step 6, D-152) ----------


@pytest.fixture(scope="module")
def arrived(tmp_path_factory, made):
    """The data loaded as known at the cut-off, then the late release loaded and Silver built again."""
    stack = Stack(tmp_path_factory.mktemp("c6_late_load"), made)
    stack.at_cut_off = {
        feed: {r["record_hash"] for r in stack.run_sql(f"SELECT record_hash FROM {BRONZE2.table(feed)}")}
        for feed in ("payment_transaction", "crypto_event")
    }
    stack.payments_at_cut_off = {r["transaction_id"]: r["posted_ts"] for r in stack.rows(SILVER2.table("silver.payment_transaction"))}
    stack.published = release.publish(stack.layout, SMALL, stack.releases, 1, late=True)
    stack.again = loader.load(stack.spark, stack.run_sql, BRONZE2, stack.layout.landing, stack.releases, code_version="t")
    stack.second = load.build(stack.run_sql, SILVER2, "SLV_T9", NOW)
    stack.results = checks.run(stack.run_sql, SILVER2)
    return stack


def test_the_late_release_adds_rows_and_changes_none_already_loaded(arrived):
    assert arrived.published["late"] == [1] and arrived.again["status"] == "SUCCEEDED" and arrived.again["rows_loaded"] > 0
    now = {r["record_hash"] for r in arrived.run_sql(f"SELECT record_hash FROM {BRONZE2.table('payment_transaction')}")}
    assert arrived.at_cut_off["payment_transaction"] < now and len(now) == SMALL.payments
    after = {r["transaction_id"]: r["posted_ts"] for r in arrived.rows(SILVER2.table("silver.payment_transaction"))}
    assert len(after) == SMALL.payments > len(arrived.payments_at_cut_off)
    assert all(after[k] == v for k, v in arrived.payments_at_cut_off.items())


def test_what_arrived_late_was_recorded_after_the_period_and_everything_then_checks_out(arrived):
    new = arrived.run_sql(f"SELECT posted_ts, event_ts FROM {SILVER2.table('silver.payment_transaction')} "
                          f"WHERE to_date(posted_ts) > '{SMALL.period_end.isoformat()}'")
    assert new and all(str(r["event_ts"])[:10] <= SMALL.period_end.isoformat() for r in new)
    assert len(new) == SMALL.payments - len(arrived.payments_at_cut_off)
    assert arrived.one(f"SELECT count(*) FROM {SILVER2.quarantine}") == 0
    assert checks.failed(arrived.results) == []


# ---------- identifier tokens and privacy ----------


def bronze_row(feed: str, values_: dict) -> dict:
    """Input: a DM2 feed and some values. Output: one Bronze row, the way the practice area makes them."""
    columns = bronze_contract.feeds("DM2")[feed]
    row = {c: values_.get(c) for c in columns}
    digest = hashlib.sha256(json.dumps([feed, [row[c] for c in columns]]).encode()).hexdigest()
    return {**row, "batch_id": "TEST_IDS", "source_system": "synthetic_test", "source_file": "test/identifiers.parquet",
            "ingestion_timestamp": "2026-12-06T10:00:00Z", "ingestion_status": "OK", "record_hash": digest, "rescued_data": None}


def entry(entry_id: str, kind: str | None, value: str | None, **more) -> dict:
    """Output: the values of one made-up list entry."""
    return {"watchlist_entry_id": entry_id, "list_name": "MADE_UP_LIST", "entry_type": "PERSON", "listed_name": f"Name {entry_id}",
            "listed_date": "2026-01-01", "identifier_type": kind, "identifier_value": value, **more}


@pytest.fixture(scope="module")
def identifiers(tmp_path_factory, made):
    """The clean data plus made-up rows that carry identifiers, built into Silver. Tests must not change it."""
    stack = Stack(tmp_path_factory.mktemp("c6_ids"), made)
    stack.customer_national_id = stack.one(f"SELECT national_id FROM {BRONZE2.table('customer')} WHERE national_id IS NOT NULL LIMIT 1")
    business = next(iter(stack.run_sql(f"SELECT * FROM {BRONZE2.table('business')} LIMIT 1")))
    commodity = stack.one(f"SELECT hs_code FROM {BRONZE2.table('commodity')} LIMIT 1")
    rows = {
        "business": [bronze_row("business", {**business, "business_id": "BUS_ID_TEST", "registration_identifier": COMPANY_ID})],
        "watchlist_entry": [
            bronze_row("watchlist_entry", entry("W1", "NATIONAL_ID", stack.customer_national_id)),
            bronze_row("watchlist_entry", entry("W2", "COMPANY_REGISTRATION", COMPANY_ID, entry_type="ORGANIZATION")),
            bronze_row("watchlist_entry", entry("W3", "COMPANY_REGISTRATION", stack.customer_national_id)),
            bronze_row("watchlist_entry", entry("W4", "NATIONAL_ID", stack.customer_national_id, alias_group_id="G1")),
            bronze_row("watchlist_entry", entry("W5", "PASSPORT", PERSON_ID)),
            bronze_row("watchlist_entry", entry("W6", "NATIONAL_ID", None)),
            bronze_row("watchlist_entry", entry("W7", None, PERSON_ID + "-NO-TYPE")),
            bronze_row("watchlist_entry", entry("W8", None, None)),
        ],
        "watchlist_alias": [bronze_row("watchlist_alias", {"alias_id": "AL1", "watchlist_entry_id": "W1", "alias_name": "Other Name", "alias_kind": "ALIAS"})],
        "commodity_price_history": [
            bronze_row("commodity_price_history", {"price_history_id": "PH1", "hs_code": commodity, "effective_from": "2026-01-01", "currency_code": "usd",
                                                   "price_low": "1.0000", "price_typical": "2.0000", "price_high": "3.0000", "source": "made-up desk",
                                                   "provenance": "SYNTHETIC_BASELINE"}),
            bronze_row("commodity_price_history", {"price_history_id": "PH2", "hs_code": commodity, "effective_from": "2026-02-01", "currency_code": "USD",
                                                   "price_low": "5.0000", "price_typical": "2.0000", "price_high": "3.0000", "source": "made-up desk",
                                                   "provenance": "SYNTHETIC_BASELINE"}),
        ],
    }
    stack.hashes = {r["watchlist_entry_id"]: r["record_hash"] for r in rows["watchlist_entry"]}
    for feed, feed_rows in rows.items():
        bronze_tables.append(stack.spark, stack.run_sql, BRONZE2.table(feed), bronze_tables.bronze_table(feed, "DM2")[0], feed_rows)
    stack.second = load.build(stack.run_sql, SILVER2, "SLV_T2", NOW)
    stack.results = checks.run(stack.run_sql, SILVER2)
    stack.value_results = values.run(stack.run_sql, SILVER2)
    return stack


def token_of(stack: Stack, entry_id: str):
    """Output: the Silver token of one made-up list entry (None when it has none or is not in Silver)."""
    found = stack.run_sql(f"SELECT identifier_token FROM {SILVER2.table('silver.watchlist_entry')} WHERE watchlist_entry_id = '{entry_id}'")
    return found[0]["identifier_token"] if found else "NOT IN SILVER"


def test_equal_identifiers_of_the_same_type_give_equal_tokens_across_tables(identifiers):
    pii = identifiers.one(f"SELECT national_id_token FROM {SILVER2.table('silver_restricted.customer_pii')} "
                          f"WHERE national_id_token = '{transform.make_token(KEY)(identifiers.customer_national_id, 'national_id')}' LIMIT 1")
    assert token_of(identifiers, "W1") == pii == transform.make_token(KEY)(identifiers.customer_national_id, "national_id")
    registration = identifiers.one(f"SELECT registration_id_token FROM {SILVER2.table('silver.business')} WHERE business_id = 'BUS_ID_TEST'")
    assert token_of(identifiers, "W2") == registration == transform.make_token(KEY)(COMPANY_ID, "registration_identifier")
    assert token_of(identifiers, "W4") == token_of(identifiers, "W1")  # the same number listed twice


def test_different_identifier_types_use_separate_token_domains(identifiers):
    same_text = transform.make_token(KEY)(identifiers.customer_national_id, "registration_identifier")
    assert token_of(identifiers, "W3") == same_text != token_of(identifiers, "W1")  # the same text as another type is another token
    assert transform.make_token(KEY)("12345", "national_id") != transform.make_token(KEY)("12345", "registration_identifier")


def test_an_entry_with_no_identifier_has_no_token_and_loads(identifiers):
    assert token_of(identifiers, "W8") is None


def test_an_unusable_identifier_is_quarantined_and_never_silently_dropped(identifiers):
    for bad in ("W5", "W6", "W7"):
        assert token_of(identifiers, bad) == "NOT IN SILVER", bad
    held = {r["record_hash"]: r["rule_id"] for r in identifiers.run_sql(f"SELECT record_hash, rule_id FROM {SILVER2.quarantine} WHERE feed_name = 'watchlist_entry'")}
    assert set(held) == {identifiers.hashes[w] for w in ("W5", "W6", "W7")}
    assert held[identifiers.hashes["W7"]] == "TOKEN_DOMAIN:identifier_token"  # a value with no type
    assert held[identifiers.hashes["W5"]].startswith(("TOKEN_DOMAIN", "CHECK:watchlist_entry"))
    assert held[identifiers.hashes["W6"]].startswith("CHECK:watchlist_entry")  # a type with no value


def test_the_new_tables_load_and_their_rules_hold(identifiers):
    assert identifiers.one(f"SELECT count(*) FROM {SILVER2.table('silver.watchlist_alias')} WHERE alias_id = 'AL1'") == 1
    ranges = {r["price_history_id"] for r in identifiers.rows(SILVER2.table("silver.commodity_price_history"))}
    assert "PH1" in ranges and "PH2" not in ranges  # PH2 has a low above its typical price; the rest are the made ranges (D-153)
    row = next(r for r in identifiers.rows(SILVER2.table("silver.commodity_price_history")) if r["price_history_id"] == "PH1")
    assert row["currency_code"] == "USD"  # currency codes are tidied like every other


def test_every_check_and_the_token_comparison_still_pass_with_identifiers(identifiers):
    not_passed = [r for r in identifiers.results if not r.passed]
    assert [r for r in not_passed if r.severity == "BLOCK"] == []  # nothing that blocks use of the data
    # the only warnings are the rows held in quarantine on purpose: three bad list entries and one bad price range
    assert {(r.table, r.rule_id, r.rows_failed) for r in not_passed} == {
        ("silver.watchlist_entry", "rows_held_in_quarantine", 3), ("silver.commodity_price_history", "rows_held_in_quarantine", 1)}
    assert [r.rule_id for r in identifiers.value_results if not r.passed] == []
    mapping = {r.rule_id: r for r in identifiers.value_results}
    assert mapping["token_mapping:national_id"].rows_checked > mapping["token_mapping:registration_identifier"].rows_checked > 0
    # the list's tokens are compared together with the customers' and the companies' tokens of the same domain
    assert "token_mapping:identifier_value" not in mapping


def cells(stack: Stack, schema: str):
    """Output: every cell of every table of a schema, as text."""
    out = []
    for r in stack.run_sql(f"SHOW TABLES IN {CATALOG}.{schema}"):
        for row in stack.rows(f"{CATALOG}.{schema}.{r['tableName']}"):
            out.extend(str(v) for v in row.values() if v is not None)
    return out


def test_no_raw_identifier_is_in_silver_or_in_any_record(identifiers):
    raw = (identifiers.customer_national_id, COMPANY_ID, PERSON_ID)
    for schema in ("silver", "monitoring", "audit"):
        text = "\n".join(cells(identifiers, schema))
        assert not [x for x in raw if x in text], schema
    restricted = {r["tableName"]: identifiers.rows(f"{CATALOG}.silver_restricted.{r['tableName']}") for r in identifiers.run_sql(f"SHOW TABLES IN {CATALOG}.silver_restricted")}
    for name, rows in restricted.items():
        if name == "quarantine_record":
            continue
        assert not [x for x in raw if x in "\n".join(str(v) for row in rows for v in row.values())], name
    held = "\n".join(str(r) for r in restricted["quarantine_record"])
    # the quarantine is the restricted place for rows that could not be trusted; it never holds a loaded identifier
    assert identifiers.customer_national_id not in held and COMPANY_ID not in held


def test_no_raw_identifier_is_in_the_results_the_build_and_the_checks_return(identifiers):
    text = json.dumps([identifiers.first, identifiers.second], default=str) + "\n".join(str(r) for r in identifiers.results + identifiers.value_results)
    assert not [x for x in (identifiers.customer_national_id, COMPANY_ID, PERSON_ID) if x in text]


def test_the_raw_identifier_names_appear_nowhere_in_gold_detection_or_the_cloud_code():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "aml_platform"
    raw_names = ("identifier_value", "registration_identifier")
    token_names = ("identifier_token", "registration_id_token")
    def names_in(text: str, names: tuple) -> list[str]:
        """Output: which of the names appear as whole words (bank_identifier_token is another column)."""
        return [n for n in names if re.search(rf"(?<![A-Za-z0-9_]){n}(?![A-Za-z0-9_])", text)]

    for folder in ("gold", "detection", "cloud", "quality"):
        for path in (root / folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert not names_in(text, raw_names), path.name
            if folder in ("gold", "cloud", "quality"):
                assert not names_in(text, token_names), path.name
    screening = (root / "detection" / "screening.py").read_text(encoding="utf-8")
    assert "identifier_token" in screening and "registration_id_token" in screening  # the screening step reads tokens only


def test_gold_still_reads_none_of_the_new_silver_tables():
    from aml_platform.gold import SILVER_READ

    assert not {"watchlist_alias", "commodity_price_history", "watchlist_entry"} & set(SILVER_READ)


def test_an_unknown_identifier_type_gives_no_token_in_the_stand_in_function(identifiers):
    sql = transform.typed(next(c for c in contract.unit("watchlist_entry", "DM2").main.columns if c.name == "identifier_token"), "p.`v`", "p")
    row = identifiers.run_sql(f"SELECT {sql} AS t FROM (SELECT '{PERSON_ID}' AS `v`, 'PASSPORT' AS `identifier_type`) p")[0]
    assert row["t"] is None
    ok = identifiers.run_sql(f"SELECT {sql} AS t FROM (SELECT '{PERSON_ID}' AS `v`, 'NATIONAL_ID' AS `identifier_type`) p")[0]
    assert ok["t"] == transform.make_token(KEY)(PERSON_ID, "national_id")
