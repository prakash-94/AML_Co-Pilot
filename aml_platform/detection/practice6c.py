"""The stage 6C practice world: a few dozen made-up rows with hand-worked answers (D-142).

It extends the Gold practice world (aml_platform.gold.practice) with the situations the new features
and rules must get right, each small enough to check by hand:

- late arrivals and a reversal: payments recorded 3 and 44 days after they happened, one undone;
- a ring of three accounts opened in one week, sharing a device, each receiving from three payers and
  passing 95% to one hub within a day;
- ownership: a company owned through two chains (60% effective), a circle of two companies, and a
  company with 60% of its ownership not recorded;
- a crypto chain with a mixer: fiat in, a self-hosted wallet, an unknown wallet, a mixing service,
  an exchange, fiat out;
- trade: an invoice priced 2.5 times the usual and shipped in part, paid in part by a company that is
  not the buyer before anything shipped; an overpaid invoice; a duplicated invoice.

Every id starts with V so nothing collides with the older practice world. The answers are in EXPECTED
and are checked by tests against the rows and, for what Gold already calculates, against Gold.
"""

from aml_platform.gold import practice
from aml_platform.gold.practice import (
    _account,
    _customer,
    _firm,
    _holder,
    _move,
    _owner,
    _party,
    _pay,
    _session,
    _wallet,
)

DEVICE = "VDEV1"

# What a person worked out by hand from the rows below. F1 means Gold already calculates it; F2 means a
# 6C feature will have to give exactly this.
EXPECTED = {
    # the ring (F1: senders_30d, shared devices; F2: forwarded_share_24h and shared destination)
    "ring_accounts": ("VA2", "VA3", "VA4"),
    "ring_in_usd": 3000.0,
    "ring_out_usd": 2850.0,
    "ring_forwarded_share": 0.95,
    "ring_senders_30d": 3,
    "ring_shared_device_customers": 2,  # each customer shares the device with the other two
    "ring_shared_destination_customers": 2,
    # late data: transaction -> (event day, recorded day, lag in days)
    "late": {"VL1": ("2026-05-10", "2026-05-13", 3), "VL2": ("2026-05-12", "2026-06-25", 44)},
    "reversal": {"VR1": "2026-05-16"},  # the payment undone and the day the undoing was recorded
    # ownership: owner -> company -> effective share counting chains (F2)
    "effective_ownership": {("VC5", "VB1"): 0.60, ("VC5", "VB2"): 1.0, ("VC5", "VB6"): 0.40},
    "unresolved_ownership": {"VB1": 0.40, "VB6": 0.60},
    "circular_companies": ("VB4", "VB5"),
    # crypto: hops from the customer's wallet, the share that reaches the mixer, dwell hours (F2)
    "crypto_chain": ("VW1", "VW2", "VW3", "VW5"),
    "crypto_mixer_hop_value": 9800.0,
    "crypto_first_dwell_hours": 10.0,
    # trade (F2): price, shipped and paid shares, payer, overpayment, duplicates
    "invoice": {
        "VINV1": {"price_ratio": 2.5, "band": "ABOVE", "shipped_share": 0.4, "paid_usd": 20000.0, "paid_share": 0.8,
                  "payer_is_buyer": False, "unrelated_payers": 1, "paid_before_shipment_days": 5, "overpaid_usd": 0.0},
        "VINV2": {"price_ratio": 1.0, "band": "IN", "shipped_share": 1.0, "paid_usd": 1400.0, "paid_share": 1.4,
                  "payer_is_buyer": True, "unrelated_payers": 0, "overpaid_usd": 400.0},
        "VINV4": {"price_ratio": 0.5, "band": "BELOW", "shipped_share": 0.0, "paid_usd": 0.0, "paid_share": 0.0,
                  "payer_is_buyer": False, "unrelated_payers": 0, "overpaid_usd": 0.0},
    },
    "duplicate_invoices": ("VINV2", "VINV3"),
}


def _opened(account_id: str, day: str) -> dict:
    """Output: an account opened on a given day."""
    return {**_account(account_id), "opened_date": day}


def _event(number: str, when: str, kind: str, source: str, target: str, value: str, **more) -> dict:
    """Output: a crypto event at an exact time, with extra columns such as the linked payment."""
    return {**_move(number, when[:10], kind, source, target, value), "event_ts": when, **more}


def _invoice(number: str, issued: str, seller: str, buyer: str, quantity: str, price: str, total: str) -> dict:
    """Output: an invoice for the practice commodity."""
    return {"invoice_id": number, "invoice_number": number, "issue_date": issued, "seller_business_id": seller,
            "buyer_business_id": buyer, "hs_code": "990002", "quantity": quantity, "unit_price": price,
            "total_amount": total, "currency_code": "USD"}


def _shipped(number: str, invoice: str, sent: str, quantity: str, value: str) -> dict:
    """Output: a shipment against an invoice."""
    return {"shipment_id": number, "invoice_id": invoice, "ship_date": sent, "origin_country_code": "US",
            "destination_country_code": "US", "transport_mode": "ROAD", "shipped_quantity": quantity,
            "declared_value_usd": value, "shipment_status": "DELIVERED"}


def additions() -> dict[str, list[dict]]:
    """Output: Silver table -> the rows the stage 6C world adds to the older practice world."""
    ring = [("2", "2026-05-01"), ("3", "2026-05-03"), ("4", "2026-05-05")]
    payments = [
        # late arrivals and a reversal, on VA1 (customer VC1)
        _pay("VL1", "2026-05-10", "09:00:00", "WIRE", "4000.00", originator_counterparty_id="CPV1", beneficiary_account_id="VA1", posted="2026-05-13 09:00:00"),
        _pay("VL2", "2026-05-12", "09:00:00", "WIRE", "2500.00", originator_counterparty_id="CPV1", beneficiary_account_id="VA1", posted="2026-06-25 09:00:00"),
        _pay("VL3", "2026-05-11", "09:00:00", "WIRE", "1200.00", originator_counterparty_id="CPV1", beneficiary_account_id="VA1"),
        _pay("VR1", "2026-05-14", "09:00:00", "WIRE", "1500.00", originator_counterparty_id="CPV1", beneficiary_account_id="VA1", transaction_status="REVERSED"),
        _pay("VR2", "2026-05-16", "09:00:00", "WIRE", "1500.00", originator_account_id="VA1", beneficiary_counterparty_id="CPV1", reversal_of_transaction_id="VR1"),
    ]
    for number, _ in ring:  # the ring: three payments in from three different payers, then 95% to one hub within a day
        account = f"VA{number}"
        payments += [
            _pay(f"VR{number}1", "2026-05-20", "10:00:00", "WIRE", "1000.00", originator_counterparty_id=f"CPV{number}1", beneficiary_account_id=account),
            _pay(f"VR{number}2", "2026-05-20", "11:00:00", "WIRE", "1000.00", originator_counterparty_id=f"CPV{number}2", beneficiary_account_id=account),
            _pay(f"VR{number}3", "2026-05-21", "08:00:00", "WIRE", "1000.00", originator_counterparty_id=f"CPV{number}3", beneficiary_account_id=account),
            _pay(f"VR{number}F", "2026-05-21", "14:00:00", "WIRE", "2850.00", originator_account_id=account, beneficiary_counterparty_id="CPVH"),
        ]
    payments += [
        # the crypto chain's fiat ends
        _pay("VPC1", "2026-05-05", "09:00:00", "WIRE", "10000.00", originator_account_id="VA6", beneficiary_counterparty_id="CPVX"),
        _pay("VPC2", "2026-05-07", "16:00:00", "WIRE", "9300.00", originator_counterparty_id="CPVX", beneficiary_account_id="VA6"),
        # trade: the buyer's account VA8 and a third party's VA9 pay the seller's VA7
        _pay("VP1", "2026-05-15", "10:00:00", "WIRE", "15000.00", originator_account_id="VA9", beneficiary_account_id="VA7", invoice_id="VINV1"),
        _pay("VP2", "2026-05-25", "10:00:00", "WIRE", "5000.00", originator_account_id="VA8", beneficiary_account_id="VA7", invoice_id="VINV1"),
        _pay("VP3", "2026-05-26", "10:00:00", "WIRE", "1400.00", originator_account_id="VA8", beneficiary_account_id="VA7", invoice_id="VINV2"),
    ]
    return {
        "customer": [
            *(_customer(c) for c in ("VC1", "VC2", "VC3", "VC4", "VC5", "VC6")),
            _customer("VCB1", "BUSINESS", "VB1"), _customer("VCB7", "BUSINESS", "VB7"),
            _customer("VCB8", "BUSINESS", "VB8"), _customer("VCB9", "BUSINESS", "VB9"),
        ],
        "account": [
            _account("VA1"), *(_opened(f"VA{n}", d) for n, d in ring), _account("VA5"), _account("VA6"),
            _account("VA7"), _account("VA8"), _account("VA9"),
        ],
        "account_holder": [
            _holder("VA1", "VC1"), _holder("VA2", "VC2"), _holder("VA3", "VC3"), _holder("VA4", "VC4"),
            _holder("VA5", "VCB1"), _holder("VA6", "VC6"), _holder("VA7", "VCB7"), _holder("VA8", "VCB8"), _holder("VA9", "VCB9"),
        ],
        "business": [
            *(_firm(f"VB{n}", "2024-01-01", "US") for n in (1, 2, 3, 4, 5, 6)),
            *(_firm(f"VB{n}", "2022-01-01", "US") for n in (7, 8, 9)),
        ],
        "business_ownership": [
            _owner(101, "VB1", "2025-01-01", owner_business_id="VB2", ownership_percent="60.00"),
            _owner(102, "VB2", "2025-01-01", owner_customer_id="VC5", ownership_percent="50.00"),
            _owner(103, "VB2", "2025-01-01", owner_business_id="VB3", ownership_percent="50.00"),
            _owner(104, "VB3", "2025-01-01", owner_customer_id="VC5", ownership_percent="100.00"),
            _owner(105, "VB4", "2025-01-01", owner_business_id="VB5", ownership_percent="100.00"),
            _owner(106, "VB5", "2025-01-01", owner_business_id="VB4", ownership_percent="100.00"),
            _owner(107, "VB6", "2025-01-01", owner_customer_id="VC5", ownership_percent="40.00"),
        ],
        "counterparty": [
            _party("CPV1", "BUSINESS", "2020-01-01"),
            *(_party(f"CPV{n}{k}", "BUSINESS", "2020-01-01") for n in (2, 3, 4) for k in (1, 2, 3)),
            _party("CPVH", "BUSINESS", "2026-05-20"), _party("CPVX", "CRYPTO_EXCHANGE", "2020-01-01", category_code="CRYPTO_SERVICES"),
        ],
        "digital_session": [_session(f"VS{n}", f"VC{n}", DEVICE, "IP1", f"2026-05-{14 + n}") for n in (2, 3, 4)],
        "payment_transaction": payments,
        "crypto_wallet": [
            _wallet("VW1", "SELF_HOSTED", owner_customer_id="VC6"), _wallet("VW2", "UNKNOWN"), _wallet("VW3", "MIXING_SERVICE"),
            _wallet("VW4", "EXCHANGE", owner_counterparty_id="CPVX"), _wallet("VW5", "EXCHANGE", owner_counterparty_id="CPVX"),
        ],
        "crypto_event": [
            _event("VE1", "2026-05-05 10:00:00", "BUY", "VW4", "VW1", "10000.00", linked_transaction_id="VPC1"),
            _event("VE2", "2026-05-05 20:00:00", "TRANSFER", "VW1", "VW2", "9900.00"),
            _event("VE3", "2026-05-06 02:00:00", "TRANSFER", "VW2", "VW3", "9800.00"),
            _event("VE4", "2026-05-07 09:00:00", "TRANSFER", "VW3", "VW5", "9500.00"),
            _event("VE5", "2026-05-07 15:00:00", "SELL", "VW5", "VW4", "9300.00", linked_transaction_id="VPC2"),
        ],
        "commodity": [{"hs_code": "990002", "description": "Practice goods two", "unit": "ITEM", "reference_unit_price_usd": "100.0000",
                       "reference_price_low_usd": "80.0000", "reference_price_high_usd": "120.0000"}],
        "fx_rate": [
            {"rate_date": day, "from_currency": "USD", "to_currency": "USD", "rate": "1.00000000", "rate_source": "practice"}
            for day in ("2026-05-12", "2026-05-13", "2026-05-14")  # Gold drops an invoice on a day with no rate row, even in dollars
        ],
        "trade_invoice": [
            _invoice("VINV1", "2026-05-12", "VB7", "VB8", "100.000", "250.0000", "25000.00"),
            _invoice("VINV2", "2026-05-12", "VB7", "VB8", "10.000", "100.0000", "1000.00"),
            _invoice("VINV3", "2026-05-13", "VB7", "VB8", "10.000", "100.0000", "1000.00"),
            _invoice("VINV4", "2026-05-14", "VB7", "VB8", "20.000", "50.0000", "1000.00"),  # priced below the band
        ],
        "shipment": [_shipped("VSH1", "VINV1", "2026-05-20", "40.000", "10000.00"), _shipped("VSH2", "VINV2", "2026-05-22", "10.000", "1000.00")],
    }


def world(real: dict[str, list[dict]] | None = None) -> dict[str, list[dict]]:
    """Input: the older practice rows (or None for today's). Output: them with the 6C rows added."""
    base = real if real is not None else practice.rows()
    extra = additions()
    return {name: [*base.get(name, []), *extra.get(name, [])] for name in {*base, *extra}}


# Reference calculations, written plainly so a person can check them. Gold's F2 features must agree.
def effective_ownership(links: list[dict], owner: str, company: str, depth: int = 4) -> float:
    """Input: ownership rows, an owner id and a company id. Output: the share the owner holds in the company,
    counting chains (shares multiplied along a chain and added over chains), up to `depth` steps. A circle
    cannot add to a chain it is already on.
    """
    def walk(target: str, seen: tuple, left: int) -> float:
        """Output: the owner's share of one company, adding up the chains below it."""
        total = 0.0
        for row in links:
            if row["business_id"] != target:
                continue
            share = float(row.get("ownership_percent") or 0) / 100
            holder = row.get("owner_customer_id") or row.get("owner_business_id")
            if holder == owner:
                total += share
            elif row.get("owner_business_id") and left > 1 and holder not in seen:
                total += share * walk(holder, (*seen, holder), left - 1)
        return total
    return round(walk(company, (company,), depth), 6)


def chain(events: list[dict], start_wallet: str) -> list[str]:
    """Input: crypto events and a wallet. Output: the wallets reached by following transfers out of it, in order."""
    path, here = [start_wallet], start_wallet
    while True:
        step = [e for e in events if e["from_wallet_id"] == here and e["event_type"] == "TRANSFER" and e["to_wallet_id"] not in path]
        if not step:
            return path
        here = min(step, key=lambda e: e["event_ts"])["to_wallet_id"]
        path.append(here)


def circular(links: list[dict], company: str) -> bool:
    """Input: ownership rows and a company id. Output: whether following the owning companies leads back to it."""
    stack, seen = [company], set()
    while stack:
        here = stack.pop()
        for row in links:
            holder = row.get("owner_business_id")
            if row["business_id"] == here and holder:
                if holder == company:
                    return True
                if holder not in seen:
                    seen.add(holder)
                    stack.append(holder)
    return False
