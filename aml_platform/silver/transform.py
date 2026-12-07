"""How one raw text value becomes a typed Silver value (D-096).

Each function takes the text exactly as Bronze holds it and returns a value, or None when the text
is not a valid value of that type. They are registered as functions the SQL can call, in the
stand-in and in Databricks, so both run exactly the same rules and the rules can be tested alone.
A blank or missing value is None and is judged later (required or not); a value that is present
but wrong is told apart by the caller, so it is never turned into a wrong value.
"""

import hashlib
import hmac
import re
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from aml_platform.silver import contract

DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)  # ASCII: other scripts' digits are not dates
NUMBER = re.compile(r"[+-]?\d+(\.\d+)?", re.ASCII)
INTEGER = re.compile(r"[+-]?\d+", re.ASCII)
STAMP = re.compile(
    r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(\.\d{1,6})?(Z|[+-]\d{2}:?\d{2})?", re.ASCII
)
INT_LIMIT = 2**31  # a Silver INT is a 32-bit number
LATEST_OFFSET_HOURS = 14  # no real time zone is further from UTC than this
# Values whose capital letters mean nothing, so equal values still match once tokenised.
LOWER_FIELDS = frozenset({"email"})


def text(value) -> str | None:
    """Input: raw text. Output: it without surrounding spaces; None for missing or blank."""
    if value is None:
        return None
    return str(value).strip() or None


def code(value) -> str | None:
    """Input: raw text. Output: a country or currency code in capitals; None for missing or blank."""
    found = text(value)
    return found.upper() if found else None


def to_date(value) -> date | None:
    """Input: raw text. Output: a date for exactly yyyy-mm-dd; None otherwise (also for 2026-02-30)."""
    found = text(value)
    if not found or not DATE.fullmatch(found):
        return None
    try:
        return date.fromisoformat(found)
    except ValueError:
        return None


def to_int(value) -> int | None:
    """Input: raw text. Output: a 32-bit whole number; None for anything else, such as 12.5 or 1e3."""
    found = text(value)
    if not found or not INTEGER.fullmatch(found):
        return None
    number = int(found)
    return number if -INT_LIMIT <= number < INT_LIMIT else None


def to_bool(value) -> bool | None:
    """Input: raw text. Output: True or False for 'true' or 'false' in any capitals; None otherwise."""
    found = (text(value) or "").lower()
    return {"true": True, "false": False}.get(found)


def to_decimal(value, precision: int, scale: int) -> Decimal | None:
    """Input: raw text and the column's precision and scale. Output: the exact number, or None.

    Plain digits only (no commas, no exponent). A value with more decimals than the column keeps is
    refused unless the extra decimals are zeros: rounding would change the money silently.
    """
    found = text(value)
    if not found or not NUMBER.fullmatch(found):
        return None
    number = Decimal(found)
    try:
        exact = number.quantize(Decimal(1).scaleb(-scale))
    except InvalidOperation:
        return None
    if exact != number or len(str(abs(int(exact)))) > precision - scale:
        return None
    return exact


def _offset(zone: str) -> timezone | None:
    """Input: 'Z' or '+hh:mm' or '+hhmm'. Output: that offset as a time zone; None if impossible."""
    if zone == "Z":
        return UTC
    sign = -1 if zone[0] == "-" else 1
    digits = zone[1:].replace(":", "")
    hours, minutes = int(digits[:2]), int(digits[2:])
    if minutes > 59 or hours > LATEST_OFFSET_HOURS:
        return None
    return timezone(sign * timedelta(hours=hours, minutes=minutes))


def to_timestamp(value) -> datetime | None:
    """Input: raw text. Output: the moment in UTC, or None.

    Z or a +hh:mm style offset is required: a time with no zone is not guessed (D-097).
    """
    found = text(value)
    match = STAMP.fullmatch(found) if found else None
    if not match or not match[4]:
        return None
    zone = _offset(match[4])
    if zone is None:
        return None
    try:
        local = datetime.fromisoformat(f"{match[1]}T{match[2]}{match[3] or ''}")
    except ValueError:
        return None
    return local.replace(tzinfo=zone).astimezone(UTC)


def timestamp_has_no_zone(value) -> bool:
    """Input: raw text. Output: True for a real date and time that carries no time zone."""
    found = text(value)
    match = STAMP.fullmatch(found) if found else None
    if not match or match[4]:
        return False
    try:
        datetime.fromisoformat(f"{match[1]}T{match[2]}{match[3] or ''}")
    except ValueError:
        return False
    return True


def make_decimal(precision: int, scale: int):
    """Input: a column's precision and scale. Output: the function that reads such a number."""

    def silver_decimal(value):
        """Input: raw text. Output: the number as that column keeps it, or None."""
        return to_decimal(value, precision, scale)

    return silver_decimal


def make_token(key: str):
    """Input: the secret key. Output: the function that turns a personal value into a token.

    The token is a keyed fingerprint (HMAC-SHA256): the same value always gives the same token, so
    rows can still be matched, but without the key the value cannot be found again (D-099). The
    field name is part of what is fingerprinted, so an e-mail address never matches a phone number.
    A value with no field (an unknown identifier type) gets no token at all.
    """
    secret = key.encode()

    def silver_token(value, field):
        """Input: raw text and the name of its field. Output: the token; None for a blank value."""
        found = text(value)
        if found is None or field is None:
            return None
        if field in LOWER_FIELDS:
            found = found.lower()
        return hmac.new(secret, f"{field}:{found}".encode(), hashlib.sha256).hexdigest()

    return silver_token


def functions(key: str) -> list[tuple[str, object, str]]:
    """Input: the secret key. Output: (SQL name, function, Spark return type) for every function."""
    found = [
        ("silver_text", text, "string"),
        ("silver_code", code, "string"),
        ("silver_date", to_date, "date"),
        ("silver_int", to_int, "int"),
        ("silver_bool", to_bool, "boolean"),
        ("silver_ts", to_timestamp, "timestamp"),
        ("silver_ts_naive", timestamp_has_no_zone, "boolean"),
        ("silver_token", make_token(key), "string"),
    ]
    for precision, scale in contract.decimals():
        found.append(
            (f"silver_dec_{precision}_{scale}", make_decimal(precision, scale), f"decimal({precision},{scale})")
        )
    return found


def worker_pickler():
    """Output: the library Spark uses to send Python functions to its workers; None outside Databricks."""
    try:
        from pyspark import cloudpickle  # only exists where Spark is
    except ImportError:
        return None
    return cloudpickle


def register(spark, key: str, pickler=None) -> None:
    """Input: a Spark session, the secret key and, in Databricks, the library that sends functions to
    workers. Makes every function callable from SQL.

    The workers do not have this code: the uploaded folder is on the main computer only. So these
    functions are sent to them whole, not by name; sending them by name made the first Databricks
    run fail with "No module named 'aml_platform'" (C-052).
    """
    if pickler is not None:
        pickler.register_pickle_by_value(sys.modules[__name__])
    for name, function, kind in functions(key):
        spark.udf.register(name, function, kind)


def token_domain(col: contract.Col, alias: str) -> str:
    """Input: a token column and the alias of the raw row. Output: SQL for the token's field name (domain).

    Usually the raw column's name; for a listed identifier it follows the identifier's type (D-148).
    """
    if col.by is None:
        return f"'{col.raw}'"
    type_column, domains = col.by
    cases = " ".join(f"WHEN '{kind}' THEN '{domain}'" for kind, domain in domains)
    return f"CASE silver_text({alias}.`{type_column}`) {cases} END"


def typed(col: contract.Col, ref: str, alias: str = "b") -> str:
    """Input: a Silver column, the SQL that reads its raw text and the alias of the raw row. Output: SQL for the typed value."""
    if col.how == "decimal":
        precision, scale = map(int, contract.DECIMAL.fullmatch(col.kind).groups())
        return f"silver_dec_{precision}_{scale}({ref})"
    if col.how == "token":
        return f"silver_token({ref}, {token_domain(col, alias)})"
    names = {
        "text": "silver_text",
        "code": "silver_code",
        "date": "silver_date",
        "timestamp": "silver_ts",
        "int": "silver_int",
        "bool": "silver_bool",
    }
    return f"{names[col.how]}({ref})"


def derived(feed: str) -> list[tuple[str, str]]:
    """Input: a feed. Output: (column, SQL) for the columns Silver works out from the typed ones.

    The SQL reads the typed columns of the row as v.name. The payment's dollar amount and exchange
    rate day come from the rate table and are added separately (load.py).
    """
    return {
        "payment_transaction": [("event_date", "to_date(v.`event_ts`)")],
        "digital_session": [("session_date", "to_date(v.`session_ts`)")],
        "crypto_event": [("event_date", "to_date(v.`event_ts`)")],
        "kyc_profile": [("is_current", "(v.`valid_to` IS NULL)")],
        "customer": [
            (
                "address_token",
                "silver_token(concat_ws('|', v.`street_address`, v.`postal_code`), 'address')",
            )
        ],
        "investigation_case_history": [("case_origin", f"'{contract.CASE_ORIGIN}'")],
    }.get(feed, [])
