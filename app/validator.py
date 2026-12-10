"""Strict manual JSON request validator for Night Watch POST /decide."""

from __future__ import annotations

from datetime import date, datetime
import json
import re
from typing import Any

VALID_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "SESSION_START",
        "SESSION_END",
        "RULES_UPDATE",
        "LOGIN",
        "DEVICE_CHANGE",
        "SIM_SWAP",
        "PASSWORD_RESET",
        "BENEFICIARY_ADD",
        "TRANSFER",
        "MFS_CASHOUT",
        "CARD_TXN",
        "BILL_PAY",
        "SALARY_CREDIT",
        "REMITTANCE_IN",
        "ANALYST_VERDICT",
    }
)

MONEY_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "TRANSFER",
        "MFS_CASHOUT",
        "CARD_TXN",
        "BILL_PAY",
        "SALARY_CREDIT",
        "REMITTANCE_IN",
    }
)

VALID_RAILS: frozenset[str] = frozenset({"NPSB", "BEFTN", "RTGS", "INTERNAL"})
VALID_ENTRY_MODES: frozenset[str] = frozenset({"ONLINE", "POS"})
VALID_VERDICTS: frozenset[str] = frozenset({"FRAUD", "LEGIT"})
VALID_SEGMENTS: frozenset[str] = frozenset(
    {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
)
VALID_AGE_BANDS: frozenset[str] = frozenset(
    {"18-25", "26-35", "36-45", "46-59", "60+"}
)

ENVELOPE_REQUIRED_FIELDS: tuple[str, ...] = (
    "session_id",
    "seq",
    "type",
    "ts",
    "received_at",
)

EVENT_REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "SESSION_START": ("config",),
    "SESSION_END": (),
    "RULES_UPDATE": ("rules",),
    "ANALYST_VERDICT": ("ref_seq", "verdict"),
    "BENEFICIARY_ADD": ("customer", "beneficiary"),
    "BILL_PAY": ("customer", "account_id", "amount", "biller_category"),
    "CARD_TXN": ("customer", "account_id", "amount", "card_id", "merchant", "entry_mode"),
    "DEVICE_CHANGE": ("customer", "old_device_id", "new_device_id"),
    "LOGIN": ("customer", "device_id", "geo", "success"),
    "MFS_CASHOUT": ("customer", "account_id", "amount", "agent_id", "geo"),
    "PASSWORD_RESET": ("customer", "device_id", "method"),
    "REMITTANCE_IN": ("customer", "account_id", "amount", "source_country"),
    "SALARY_CREDIT": ("customer", "account_id", "amount", "source"),
    "SIM_SWAP": ("customer",),
    "TRANSFER": (
        "customer",
        "account_id",
        "amount",
        "rail",
        "device_id",
        "geo",
        "counterparty",
    ),
}

CUSTOMER_REQUIRED_FIELDS: tuple[str, ...] = (
    "id",
    "segment",
    "age_band",
    "account_age_days",
    "last_active_days",
    "avg_monthly_out",
    "home_geo",
)

COUNTERPARTY_NON_NULL_FIELDS: tuple[str, ...] = ("account_id", "bank", "name")
BENEFICIARY_REQUIRED_FIELDS: tuple[str, ...] = ("account_id", "bank", "name")
MERCHANT_REQUIRED_FIELDS: tuple[str, ...] = ("id", "category", "country")
CONFIG_REQUIRED_FIELDS: tuple[str, ...] = (
    "night_start",
    "night_end",
    "hold_capacity_per_hour",
    "gap_timeout_ms",
    "accounts",
    "rules",
)
ACCOUNT_REQUIRED_FIELDS: tuple[str, ...] = ("account_id", "customer_id", "balance")

_TS_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00\Z")
_DATE_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")


class ValidationError(Exception):
    """Raised when an incoming request body violates the Night Watch contract."""

    def __init__(self, status_code: int, error_code: str) -> None:
        super().__init__(f"{status_code} {error_code}")
        self.status_code = status_code
        self.error_code = error_code


def is_strict_int(v: Any) -> bool:
    """Return True iff v is an exact int (rejecting bool and float)."""
    return type(v) is int


def is_strict_bool(v: Any) -> bool:
    """Return True iff v is an exact bool."""
    return type(v) is bool


def is_str(v: Any) -> bool:
    """Return True iff v is a str."""
    return type(v) is str


def is_valid_timestamp(v: Any) -> bool:
    """Validate YYYY-MM-DDTHH:MM:SS+06:00 format and calendar date/time."""
    if type(v) is not str or not _TS_RE.match(v):
        return False
    try:
        datetime.fromisoformat(v)
        return True
    except ValueError:
        return False


def is_valid_date(v: Any) -> bool:
    """Validate YYYY-MM-DD format and calendar date."""
    if type(v) is not str or not _DATE_RE.match(v):
        return False
    try:
        date.fromisoformat(v)
        return True
    except ValueError:
        return False


def _reject_json_constant(val: str) -> Any:
    raise ValueError(f"Non-standard JSON constant: {val}")


def _require_non_null_fields(obj: dict[str, Any], fields: tuple[str, ...]) -> None:
    for field in fields:
        if field not in obj or obj[field] is None:
            raise ValidationError(400, "MISSING_FIELD")


def _check_nested_missing_fields(event_type: str, data: dict[str, Any]) -> None:
    """Check required fields inside nested dict blocks when those blocks are dicts."""
    if "customer" in EVENT_REQUIRED_FIELDS[event_type] and type(data["customer"]) is dict:
        _require_non_null_fields(data["customer"], CUSTOMER_REQUIRED_FIELDS)

    if event_type == "TRANSFER" and type(data["counterparty"]) is dict:
        cp = data["counterparty"]
        _require_non_null_fields(cp, COUNTERPARTY_NON_NULL_FIELDS)
        if "first_seen" not in cp:
            raise ValidationError(400, "MISSING_FIELD")

    if event_type == "BENEFICIARY_ADD" and type(data["beneficiary"]) is dict:
        _require_non_null_fields(data["beneficiary"], BENEFICIARY_REQUIRED_FIELDS)

    if event_type == "CARD_TXN" and type(data["merchant"]) is dict:
        _require_non_null_fields(data["merchant"], MERCHANT_REQUIRED_FIELDS)

    if event_type == "SESSION_START" and type(data["config"]) is dict:
        cfg = data["config"]
        _require_non_null_fields(cfg, CONFIG_REQUIRED_FIELDS)
        if type(cfg["accounts"]) is list:
            for acc in cfg["accounts"]:
                if type(acc) is dict:
                    _require_non_null_fields(acc, ACCOUNT_REQUIRED_FIELDS)


def _validate_customer(customer: Any) -> None:
    if type(customer) is not dict:
        raise ValidationError(400, "INVALID_FIELD")
    if not is_str(customer["id"]):
        raise ValidationError(400, "INVALID_FIELD")
    if not is_str(customer["segment"]) or customer["segment"] not in VALID_SEGMENTS:
        raise ValidationError(400, "INVALID_FIELD")
    if not is_str(customer["age_band"]) or customer["age_band"] not in VALID_AGE_BANDS:
        raise ValidationError(400, "INVALID_FIELD")
    if not (is_strict_int(customer["account_age_days"]) and customer["account_age_days"] >= 0):
        raise ValidationError(400, "INVALID_FIELD")
    if not (is_strict_int(customer["last_active_days"]) and customer["last_active_days"] >= 0):
        raise ValidationError(400, "INVALID_FIELD")
    if not (is_strict_int(customer["avg_monthly_out"]) and customer["avg_monthly_out"] >= 0):
        raise ValidationError(400, "INVALID_FIELD")
    if not is_str(customer["home_geo"]):
        raise ValidationError(400, "INVALID_FIELD")


def _validate_counterparty(counterparty: Any) -> None:
    if type(counterparty) is not dict:
        raise ValidationError(400, "INVALID_FIELD")
    if not (
        is_str(counterparty["account_id"])
        and is_str(counterparty["bank"])
        and is_str(counterparty["name"])
    ):
        raise ValidationError(400, "INVALID_FIELD")
    first_seen = counterparty["first_seen"]
    if first_seen is not None and not is_valid_date(first_seen):
        raise ValidationError(400, "INVALID_FIELD")


def _validate_beneficiary(beneficiary: Any) -> None:
    if type(beneficiary) is not dict:
        raise ValidationError(400, "INVALID_FIELD")
    if not (
        is_str(beneficiary["account_id"])
        and is_str(beneficiary["bank"])
        and is_str(beneficiary["name"])
    ):
        raise ValidationError(400, "INVALID_FIELD")


def _validate_merchant(merchant: Any) -> None:
    if type(merchant) is not dict:
        raise ValidationError(400, "INVALID_FIELD")
    if not (
        is_str(merchant["id"])
        and is_str(merchant["category"])
        and is_str(merchant["country"])
    ):
        raise ValidationError(400, "INVALID_FIELD")


def _validate_config(config: Any) -> None:
    if type(config) is not dict:
        raise ValidationError(400, "INVALID_FIELD")
    if not is_valid_timestamp(config["night_start"]):
        raise ValidationError(400, "INVALID_FIELD")
    if not is_valid_timestamp(config["night_end"]):
        raise ValidationError(400, "INVALID_FIELD")
    if not (
        is_strict_int(config["hold_capacity_per_hour"])
        and config["hold_capacity_per_hour"] >= 0
    ):
        raise ValidationError(400, "INVALID_FIELD")
    if not (is_strict_int(config["gap_timeout_ms"]) and config["gap_timeout_ms"] >= 0):
        raise ValidationError(400, "INVALID_FIELD")
    if type(config["accounts"]) is not list:
        raise ValidationError(400, "INVALID_FIELD")
    for acc in config["accounts"]:
        if type(acc) is not dict:
            raise ValidationError(400, "INVALID_FIELD")
        if not (is_str(acc["account_id"]) and is_str(acc["customer_id"])):
            raise ValidationError(400, "INVALID_FIELD")
        if not (is_strict_int(acc["balance"]) and acc["balance"] >= 0):
            raise ValidationError(400, "INVALID_FIELD")
    if type(config["rules"]) is not dict:
        raise ValidationError(400, "INVALID_FIELD")


def _validate_optional_memo(data: dict[str, Any]) -> None:
    if "memo" in data and data["memo"] is not None and not is_str(data["memo"]):
        raise ValidationError(400, "INVALID_FIELD")


def _validate_positive_amount(amount: Any) -> None:
    if not (is_strict_int(amount) and amount > 0):
        raise ValidationError(400, "INVALID_FIELD")


def _validate_event_fields(event_type: str, data: dict[str, Any]) -> None:
    if "customer" in EVENT_REQUIRED_FIELDS[event_type]:
        _validate_customer(data["customer"])

    if event_type == "SESSION_START":
        _validate_config(data["config"])
    elif event_type == "SESSION_END":
        pass
    elif event_type == "RULES_UPDATE":
        if type(data["rules"]) is not dict:
            raise ValidationError(400, "INVALID_FIELD")
    elif event_type == "ANALYST_VERDICT":
        if not (is_strict_int(data["ref_seq"]) and data["ref_seq"] >= 1):
            raise ValidationError(400, "INVALID_FIELD")
        if not is_str(data["verdict"]) or data["verdict"] not in VALID_VERDICTS:
            raise ValidationError(400, "INVALID_FIELD")
    elif event_type == "BENEFICIARY_ADD":
        _validate_beneficiary(data["beneficiary"])
    elif event_type == "BILL_PAY":
        if not is_str(data["account_id"]):
            raise ValidationError(400, "INVALID_FIELD")
        _validate_positive_amount(data["amount"])
        if not is_str(data["biller_category"]):
            raise ValidationError(400, "INVALID_FIELD")
    elif event_type == "CARD_TXN":
        if not (is_str(data["account_id"]) and is_str(data["card_id"])):
            raise ValidationError(400, "INVALID_FIELD")
        _validate_positive_amount(data["amount"])
        _validate_merchant(data["merchant"])
        if not is_str(data["entry_mode"]) or data["entry_mode"] not in VALID_ENTRY_MODES:
            raise ValidationError(400, "INVALID_FIELD")
    elif event_type == "DEVICE_CHANGE":
        if not (is_str(data["old_device_id"]) and is_str(data["new_device_id"])):
            raise ValidationError(400, "INVALID_FIELD")
    elif event_type == "LOGIN":
        if not (is_str(data["device_id"]) and is_str(data["geo"])):
            raise ValidationError(400, "INVALID_FIELD")
        if not is_strict_bool(data["success"]):
            raise ValidationError(400, "INVALID_FIELD")
    elif event_type == "MFS_CASHOUT":
        if not (
            is_str(data["account_id"])
            and is_str(data["agent_id"])
            and is_str(data["geo"])
        ):
            raise ValidationError(400, "INVALID_FIELD")
        _validate_positive_amount(data["amount"])
        _validate_optional_memo(data)
    elif event_type == "PASSWORD_RESET":
        if not (is_str(data["device_id"]) and is_str(data["method"])):
            raise ValidationError(400, "INVALID_FIELD")
    elif event_type == "REMITTANCE_IN":
        if not (is_str(data["account_id"]) and is_str(data["source_country"])):
            raise ValidationError(400, "INVALID_FIELD")
        _validate_positive_amount(data["amount"])
    elif event_type == "SALARY_CREDIT":
        if not (is_str(data["account_id"]) and is_str(data["source"])):
            raise ValidationError(400, "INVALID_FIELD")
        _validate_positive_amount(data["amount"])
    elif event_type == "SIM_SWAP":
        pass
    elif event_type == "TRANSFER":
        if not (
            is_str(data["account_id"])
            and is_str(data["device_id"])
            and is_str(data["geo"])
        ):
            raise ValidationError(400, "INVALID_FIELD")
        _validate_positive_amount(data["amount"])
        if not is_str(data["rail"]) or data["rail"] not in VALID_RAILS:
            raise ValidationError(400, "INVALID_FIELD")
        _validate_counterparty(data["counterparty"])
        _validate_optional_memo(data)


def validate_event(
    raw_body: bytes, known_sessions: dict[str, set[str]]
) -> dict[str, Any]:
    """Parse and strictly validate a raw POST /decide JSON body."""
    try:
        text = raw_body.decode("utf-8")
        data = json.loads(text, parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValidationError(400, "MALFORMED_JSON") from exc

    if type(data) is not dict:
        raise ValidationError(400, "MALFORMED_JSON")

    # 1. Envelope required fields
    _require_non_null_fields(data, ENVELOPE_REQUIRED_FIELDS)

    # 2. Event type check
    event_type = data["type"]
    if not is_str(event_type):
        raise ValidationError(400, "INVALID_FIELD")
    if event_type not in VALID_EVENT_TYPES:
        raise ValidationError(400, "UNKNOWN_TYPE")

    # 3. Event-specific & nested required fields
    _require_non_null_fields(data, EVENT_REQUIRED_FIELDS[event_type])
    _check_nested_missing_fields(event_type, data)

    # 4. Envelope field types & values
    session_id = data["session_id"]
    if not (is_str(session_id) and len(session_id) > 0):
        raise ValidationError(400, "INVALID_FIELD")
    if not (is_strict_int(data["seq"]) and data["seq"] >= 1):
        raise ValidationError(400, "INVALID_FIELD")
    if event_type == "SESSION_START" and data["seq"] != 1:
        raise ValidationError(400, "INVALID_FIELD")
    if not is_valid_timestamp(data["ts"]):
        raise ValidationError(400, "INVALID_FIELD")
    if not is_valid_timestamp(data["received_at"]):
        raise ValidationError(400, "INVALID_FIELD")

    # 5. Event-specific field types & values
    _validate_event_fields(event_type, data)

    # 6. Session & account lookup checks
    if event_type != "SESSION_START" and session_id not in known_sessions:
        raise ValidationError(400, "UNKNOWN_SESSION")

    if event_type in MONEY_EVENT_TYPES:
        valid_accounts = known_sessions[session_id]
        if data["account_id"] not in valid_accounts:
            raise ValidationError(400, "UNKNOWN_ACCOUNT")
        if event_type == "TRANSFER" and data["rail"] == "INTERNAL":
            if data["counterparty"]["account_id"] not in valid_accounts:
                raise ValidationError(400, "UNKNOWN_ACCOUNT")

    return data
