"""Stage 6C-2 step 6 (D-152): when the bank records a payment, what arrives late, and that earlier files never change.

Built in memory or in temporary folders from the c6 recipes; the load into Bronze and Silver uses the local stand-in.
"""

import hashlib
import json
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from aml_platform.bronze import release
from aml_platform.generator import posting, writer
from aml_platform.generator.batches import LATE, build_batch
from aml_platform.generator.config import C6_DEV, C6_DRY, HALF_PART
from aml_platform.quality import c6, loader

DEV_B = replace(C6_DEV, seed=62000001)
PAYMENTS = ("landing", "payment_transaction")
LATE_PAYMENTS = ("landing", "payment_transaction" + LATE)


def day(text: str) -> date:
    """Output: the date of a time stamp."""
    return date.fromisoformat(text[:10])


def delay(row: dict) -> int:
    """Output: days from a payment's event to its recording."""
    return (day(row["posted_ts"]) - day(row["event_ts"])).days


@pytest.fixture(scope="module", params=[C6_DEV, DEV_B], ids=["seed_a", "seed_b"])
def made(request):
    """The recipe, six batches of one development dataset and the outside parties' feeds, built in memory."""
    cfg = request.param
    batches = [build_batch(cfg, b, 3) for b in range(1, 7)]
    banks = {r["counterparty_id"]: r["bank_identifier"] for out in batches for r in out[("landing", "counterparty")]}
    return cfg, batches, banks


def rows(made, late: bool | None = None) -> list[dict]:
    """Output: the posted payments of the batches: all of them, only the late file's, or only the ordinary file's."""
    keys = [PAYMENTS, LATE_PAYMENTS] if late is None else [LATE_PAYMENTS if late else PAYMENTS]
    return [r for out in made[1] for key in keys for r in out.get(key, []) if r["posted_ts"]]


def from_new_feed(made, row: dict) -> bool:
    """Output: True for a payment the late-connected feed sends in its catch-up."""
    return made[2].get(row["originator_counterparty_id"]) == posting.NEW_FEED_BANK and day(row["posted_ts"]) > made[0].period_end


def slow(made, row: dict) -> bool:
    """Output: True for a payment with a party of a slow feed."""
    return any(made[2].get(row[k]) in posting.SLOW_BANKS for k in ("originator_counterparty_id", "beneficiary_counterparty_id"))


# ---------- the approved mixture ----------


def test_the_posting_delays_are_within_3_points_of_85_12_and_3(made):
    found = c6.mixture([delay(r) for r in rows(made) if not from_new_feed(made, r)])
    assert abs(found["same day"] - 0.85) <= 0.03
    assert abs(found["1 to 3 days"] - 0.12) <= 0.03
    assert abs(found["4 to 15 days"] - 0.03) <= 0.03


def test_nothing_is_recorded_before_it_happens_or_more_than_15_days_late_except_the_catch_up(made):
    for r in rows(made):
        assert r["posted_ts"] >= r["event_ts"]
        assert delay(r) <= (posting.BACKFILL_DAYS if from_new_feed(made, r) else 15)


def band_of(days: int) -> tuple[int, int]:
    """Output: the delay band a number of days falls in."""
    return posting.SHORT_DAYS if days <= posting.SHORT_DAYS[1] else posting.LONG_DAYS


def test_a_late_record_is_made_on_a_business_day_unless_the_whole_band_is_closed(made):
    late = [r for r in rows(made) if delay(r) > 0 and not from_new_feed(made, r) and not r["reversal_of_transaction_id"]]
    closed = [r for r in late if not posting.business_day(day(r["posted_ts"]))]
    for r in closed:  # for example after 31 December: a holiday and then a weekend
        first, last = band_of(delay(r))
        assert not any(posting.business_day(day(r["event_ts"]) + timedelta(days=d)) for d in range(first, last + 1))
    assert late and len(closed) / len(late) < 0.02


def test_weekend_and_holiday_events_are_recorded_late_more_often(made):
    delayed, total = Counter(), Counter()
    for r in rows(made):
        if from_new_feed(made, r) or slow(made, r):
            continue
        closed = not posting.business_day(day(r["event_ts"]))
        total[closed] += 1
        delayed[closed] += delay(r) > 0
    assert 1.5 <= (delayed[True] / total[True]) / (delayed[False] / total[False]) <= 2.5


def test_payments_of_the_two_slow_feeds_are_always_two_to_five_business_days_late(made):
    found = [r for r in rows(made) if slow(made, r) and not from_new_feed(made, r) and not r["reversal_of_transaction_id"]]
    assert found and all(2 <= delay(r) <= 7 for r in found)  # 2 to 5 days, or the next business day when none falls open
    assert sum(2 <= delay(r) <= 5 for r in found) / len(found) > 0.99


def test_the_feeds_are_few_parties_and_depend_only_on_the_party():
    ids = [f"CPY_{i:05d}" for i in range(4000)]
    found = Counter(posting.feed_bank(C6_DEV, i) for i in ids)
    assert 0.01 <= (found[posting.SLOW_BANKS[0]] + found[posting.SLOW_BANKS[1]]) / 4000 <= 0.03
    assert 0.01 <= found[posting.NEW_FEED_BANK] / 4000 <= 0.03
    assert [posting.feed_bank(C6_DEV, i) for i in ids[:50]] == [posting.feed_bank(C6_DEV, i) for i in ids[:50]]


# ---------- the cut-off and the later release ----------


def test_the_ordinary_file_holds_what_was_recorded_by_the_cut_off_and_the_late_file_the_rest(made):
    cfg = made[0]
    assert rows(made, late=False) and rows(made, late=True)
    assert all(day(r["posted_ts"]) <= cfg.period_end for r in rows(made, late=False))
    assert all(day(r["posted_ts"]) > cfg.period_end for r in rows(made, late=True))
    assert all(day(r["event_ts"]) <= cfg.period_end for r in rows(made))  # nothing happens after the period


def test_what_is_known_at_the_cut_off_points_at_nothing_that_has_not_arrived(made):
    for out in made[1]:
        waiting = {r["transaction_id"] for r in out.get(LATE_PAYMENTS, [])}
        assert not waiting & {e["linked_transaction_id"] for e in out[("landing", "crypto_event")]}
        assert not waiting & {r["reversal_of_transaction_id"] for r in out[PAYMENTS]}
        assert not waiting & {r["transaction_id"] for r in out[("landing", "legacy_alert_transaction")]}
        followers = out.get(("landing", "crypto_event" + LATE), [])
        assert all(e["linked_transaction_id"] in waiting for e in followers)


def test_the_late_connected_feed_sends_up_to_60_days_at_once_and_nothing_points_at_what_it_held(made):
    cfg = made[0]
    held = [r for r in rows(made, late=True) if from_new_feed(made, r)]
    assert held and {r["posted_ts"] for r in held} == {f"{(cfg.period_end + timedelta(days=1)).isoformat()}T06:00:00Z"}
    assert all(0 <= (cfg.period_end - day(r["event_ts"])).days < posting.BACKFILL_DAYS for r in held)
    assert max(delay(r) for r in held) > 15
    ids = {r["transaction_id"] for r in held}
    for out in made[1]:
        pointed = {e["linked_transaction_id"] for e in out[("landing", "crypto_event")] + out.get(("landing", "crypto_event" + LATE), [])} | {
            r["transaction_id"] for r in out[("landing", "legacy_alert_transaction")]
        } | {r["reversal_of_transaction_id"] for r in out[PAYMENTS]}
        assert not ids & pointed
    assert all(r["session_id"] is None and r["invoice_id"] is None for r in held)


def test_a_reversal_is_never_recorded_before_the_payment_it_undoes(made):
    by_id = {r["transaction_id"]: r for r in rows(made)}
    undone = [(r, by_id[r["reversal_of_transaction_id"]]) for r in by_id.values() if r["reversal_of_transaction_id"] in by_id]
    assert undone and all(reversal["posted_ts"] >= original["posted_ts"] for reversal, original in undone)


def test_the_answer_key_says_which_scenario_payments_arrived_late_and_by_how_much(made):
    recorded = {r["transaction_id"]: delay(r) for r in rows(made)}
    seen = 0
    for out in made[1]:
        for record in out[("eval", "scenario_record")]:
            if record["record_type"] != "TRANSACTION":
                assert record["arrived_late"] is None and record["late_days"] is None
                continue
            days = recorded.get(record["record_id"])
            expected = (None, None) if days is None else ("true" if days else "false", str(days))
            assert (record["arrived_late"], record["late_days"]) == expected
            seen += days is not None and days > 0
    assert seen > 0


def test_scenario_payments_are_late_about_as_often_as_other_payments(made):
    planted = {r["record_id"] for out in made[1] for r in out[("eval", "scenario_record")] if r["record_type"] == "TRANSACTION"}
    groups = {True: [], False: []}
    for r in rows(made):
        if not from_new_feed(made, r):
            groups[r["transaction_id"] in planted].append(delay(r) > 0)
    share = {k: sum(v) / len(v) for k, v in groups.items()}
    assert abs(share[True] - share[False]) <= 0.05


# ---------- only the recorded date changes, and the first generator not at all ----------


def test_only_when_a_payment_is_recorded_changes_everything_else_is_as_before(monkeypatch):
    with_delays = build_batch(C6_DRY, 1)
    monkeypatch.setattr(posting, "posted", lambda cfg, ident, event, same_day, slow_: max(event, same_day.replace(
        year=event.year, month=event.month, day=event.day, hour=23, minute=59, second=59) if same_day.date() > event.date() else same_day))
    monkeypatch.setattr(posting, "NEW_FEED_BANK", "nobody")
    without = build_batch(C6_DRY, 1)
    strip = lambda out: sorted(
        json.dumps({k: v for k, v in r.items() if k != "posted_ts"}, sort_keys=True)
        for key in (PAYMENTS, LATE_PAYMENTS) for r in out.get(key, [])
    )
    assert strip(with_delays) == strip(without)
    assert with_delays[("landing", "digital_session")] == without[("landing", "digital_session")]
    assert with_delays[("eval", "scenario")] == without[("eval", "scenario")]


def test_the_first_generator_has_no_late_file_and_records_the_same_day_or_the_next():
    out = build_batch(HALF_PART, 1)
    assert LATE_PAYMENTS not in out
    assert all(delay(r) <= 1 and day(r["posted_ts"]) <= HALF_PART.period_end for r in out[PAYMENTS] if r["posted_ts"])
    banks = {r["bank_identifier"] for r in out[("landing", "counterparty")]}
    assert not banks & {*posting.SLOW_BANKS, posting.NEW_FEED_BANK}


def test_the_same_batch_is_recorded_the_same_way_every_time():
    assert build_batch(C6_DRY, 2) == build_batch(C6_DRY, 2)


def test_the_cut_off_chances_keep_the_mixture_over_a_whole_calendar():
    days = [C6_DEV.period_start + timedelta(days=d) for d in range(C6_DEV.period_days)]
    short = sum(posting.delay_chances(C6_DEV, d)[0] for d in days) / len(days)
    long = sum(posting.delay_chances(C6_DEV, d)[1] for d in days) / len(days)
    assert short + posting.SLOW_PAYMENT_SHARE / 2 == pytest.approx(posting.SHORT, abs=1e-9)
    assert long + posting.SLOW_PAYMENT_SHARE / 2 == pytest.approx(posting.LONG, abs=1e-9)
    morning = datetime.fromisoformat("2026-06-01T10:00:00")
    assert posting.posted(C6_DEV, "TXN_X", morning, morning + timedelta(hours=20), slow=False) >= morning


# ---------- files and releases: a later part or release never changes an earlier one ----------


def digests(folder) -> dict[str, str]:
    """Output: every data file under a dataset -> its fingerprint."""
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*.parquet")}


@pytest.fixture(scope="module")
def grown(tmp_path_factory):
    """A c6 dry run made as one part, accepted, then grown to two parts. Output: (folder, files after one part)."""
    folder = tmp_path_factory.mktemp("c6_late") / "dataset"
    writer.generate(C6_DRY, folder, parts=1)
    writer.accept_parts(writer.Layout.of(folder), C6_DRY, 1, "CHK_TEST")
    first = digests(folder / "landing") | digests(folder / "eval")
    writer.generate(C6_DRY, folder, parts=2)
    writer.accept_parts(writer.Layout.of(folder), C6_DRY, 2, "CHK_TEST2")
    return folder, first


def test_adding_a_part_leaves_every_earlier_file_as_it_was_late_files_included(grown):
    folder, first = grown
    now = digests(folder / "landing") | digests(folder / "eval")
    assert any(name.endswith(writer.LATE_FILE) for name in first)
    assert all(now[name] == digest for name, digest in first.items())
    assert len(now) > len(first)


def test_a_part_is_released_without_its_late_rows_and_they_come_in_a_later_release(grown, tmp_path):
    layout = writer.Layout.of(grown[0])
    folder = tmp_path / "releases"
    release.publish(layout, C6_DRY, folder, 1)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    first = release.read_releases(folder, "DM2")
    assert list(before) == ["part=0001.json"] and not [e for e in first if e["path"].endswith(writer.LATE_FILE)]
    result = release.publish(layout, C6_DRY, folder, 1, late=True)
    assert result["late"] == [1] and result["published"] == []
    assert (folder / "part=0001.json").read_bytes() == before["part=0001.json"]  # never rewritten
    both = release.read_releases(folder, "DM2")
    added = both[len(first):]
    assert both[: len(first)] == first and added and all(e["path"].endswith(writer.LATE_FILE) for e in added)
    assert release.publish(layout, C6_DRY, folder, 1, late=True)["late"] == []  # asking again changes nothing


def test_a_late_release_without_its_part_is_refused(grown, tmp_path):
    layout = writer.Layout.of(grown[0])
    folder = tmp_path / "releases"
    release.publish(layout, C6_DRY, folder, 1, late=True)
    (folder / "late-part=0001.json").rename(folder / "late-part=0007.json")
    with pytest.raises(release.ReleaseError):
        release.read_releases(folder, "DM2")


def test_the_checker_reads_the_ordinary_and_the_late_files_together(grown):
    data = loader.load(grown[0], "DM2")
    assert data.one("SELECT count(*) FROM silver_payment_transaction") == 2 * C6_DRY.payments
    results = {r.rule_id: r for r in c6.rules(data)}
    for rule in ("posting_delay_mixture_within_3_points", "only_the_late_connected_feed_is_over_15_days_late",
                 "a_reversal_is_never_recorded_before_its_payment", "late_flags_match_the_recorded_dates"):
        assert results[rule].rows_failed == 0 and results[rule].rows_checked > 0, rule


@pytest.mark.parametrize(
    "damage, rule",
    [
        ("UPDATE silver_payment_transaction SET posted_ts = event_ts", "posting_delay_mixture_within_3_points"),
        ("UPDATE silver_payment_transaction SET posted_ts = '2030-01-01T00:00:00Z' WHERE rowid % 7 = 0",
         "only_the_late_connected_feed_is_over_15_days_late"),
        ("UPDATE silver_payment_transaction SET posted_ts = '2020-01-01T00:00:00Z' WHERE reversal_of_transaction_id IS NOT NULL",
         "a_reversal_is_never_recorded_before_its_payment"),
        ("UPDATE eval_scenario_record SET late_days = 99 WHERE record_type = 'TRANSACTION'", "late_flags_match_the_recorded_dates"),
    ],
)
def test_the_lateness_rules_notice_broken_data(grown, damage, rule):
    data = loader.load(grown[0], "DM2")
    data.db.execute(damage)
    assert next(r for r in c6.rules(data) if r.rule_id == rule).rows_failed > 0
