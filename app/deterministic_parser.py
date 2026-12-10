"""Deterministic Rule Language §1.7 English-to-AST parser for Night Watch."""

from __future__ import annotations

import re
from typing import Any

from app.facts import BUILTIN_FACTS, FEATURE_SPECS

VALID_REASON_CODES: frozenset[str] = frozenset(
    {
        "ACCOUNT_TAKEOVER",
        "MULE_ACTIVITY",
        "SOCIAL_ENGINEERING_SCAM",
        "CARD_TESTING",
        "DORMANT_REACTIVATION",
        "NONE",
    }
)

_EVENT_TYPE_ALIASES: dict[str, str] = {
    "session_start": "SESSION_START",
    "session start": "SESSION_START",
    "session_end": "SESSION_END",
    "session end": "SESSION_END",
    "rules_update": "RULES_UPDATE",
    "rules update": "RULES_UPDATE",
    "login": "LOGIN",
    "sign in": "LOGIN",
    "sign-in": "LOGIN",
    "device_change": "DEVICE_CHANGE",
    "device change": "DEVICE_CHANGE",
    "sim_swap": "SIM_SWAP",
    "sim swap": "SIM_SWAP",
    "password_reset": "PASSWORD_RESET",
    "password reset": "PASSWORD_RESET",
    "beneficiary_add": "BENEFICIARY_ADD",
    "beneficiary add": "BENEFICIARY_ADD",
    "beneficiary addition": "BENEFICIARY_ADD",
    "transfer": "TRANSFER",
    "outgoing transfer": "TRANSFER",
    "bank transfer": "TRANSFER",
    "mfs_cashout": "MFS_CASHOUT",
    "mfs cashout": "MFS_CASHOUT",
    "mfs cash-out": "MFS_CASHOUT",
    "cashout": "MFS_CASHOUT",
    "cash-out": "MFS_CASHOUT",
    "card_txn": "CARD_TXN",
    "card txn": "CARD_TXN",
    "card transaction": "CARD_TXN",
    "card payment": "CARD_TXN",
    "bill_pay": "BILL_PAY",
    "bill pay": "BILL_PAY",
    "bill payment": "BILL_PAY",
    "salary_credit": "SALARY_CREDIT",
    "salary credit": "SALARY_CREDIT",
    "remittance_in": "REMITTANCE_IN",
    "remittance in": "REMITTANCE_IN",
    "incoming remittance": "REMITTANCE_IN",
    "analyst_verdict": "ANALYST_VERDICT",
    "analyst verdict": "ANALYST_VERDICT",
}

_PLAIN_ENUM_VALUES: dict[str, dict[str, str]] = {
    "event.type": _EVENT_TYPE_ALIASES,
    "event.rail": {
        "npsb": "NPSB",
        "beftn": "BEFTN",
        "rtgs": "RTGS",
        "internal": "INTERNAL",
        "internal rail": "INTERNAL",
        "internal transfer": "INTERNAL",
        "npsb rail": "NPSB",
        "beftn rail": "BEFTN",
        "rtgs rail": "RTGS",
    },
    "event.entry_mode": {
        "online": "ONLINE",
        "online card payment": "ONLINE",
        "online payment": "ONLINE",
        "pos": "POS",
        "in-person pos": "POS",
        "point of sale": "POS",
        "point-of-sale": "POS",
        "in person": "POS",
    },
    "event.verdict": {
        "fraud": "FRAUD",
        "fraudulent": "FRAUD",
        "legit": "LEGIT",
        "legitimate": "LEGIT",
    },
    "event.customer.segment": {
        "student": "STUDENT",
        "student customer": "STUDENT",
        "salaried": "SALARIED",
        "salaried customer": "SALARIED",
        "business": "BUSINESS",
        "business customer": "BUSINESS",
        "elderly": "ELDERLY",
        "elderly customer": "ELDERLY",
        "expat_family": "EXPAT_FAMILY",
        "expat family": "EXPAT_FAMILY",
        "expat family customer": "EXPAT_FAMILY",
        "general": "GENERAL",
        "general customer": "GENERAL",
    },
    "event.customer.age_band": {
        "18-25": "18-25",
        "18 to 25": "18-25",
        "26-35": "26-35",
        "26 to 35": "26-35",
        "36-45": "36-45",
        "36 to 45": "36-45",
        "46-59": "46-59",
        "46 to 59": "46-59",
        "60+": "60+",
        "60 or more": "60+",
        "60 and over": "60+",
        "60 or older": "60+",
    },
}

_REASON_PHRASES: tuple[tuple[str, str], ...] = (
    ("ACCOUNT_TAKEOVER", "ACCOUNT_TAKEOVER"),
    ("account takeover", "ACCOUNT_TAKEOVER"),
    ("MULE_ACTIVITY", "MULE_ACTIVITY"),
    ("mule activity", "MULE_ACTIVITY"),
    ("SOCIAL_ENGINEERING_SCAM", "SOCIAL_ENGINEERING_SCAM"),
    ("social engineering scam", "SOCIAL_ENGINEERING_SCAM"),
    ("social-engineering scam", "SOCIAL_ENGINEERING_SCAM"),
    ("social engineering", "SOCIAL_ENGINEERING_SCAM"),
    ("CARD_TESTING", "CARD_TESTING"),
    ("card testing", "CARD_TESTING"),
    ("card-testing", "CARD_TESTING"),
    ("DORMANT_REACTIVATION", "DORMANT_REACTIVATION"),
    ("dormant reactivation", "DORMANT_REACTIVATION"),
    ("dormant-account reactivation", "DORMANT_REACTIVATION"),
    ("dormant account reactivation", "DORMANT_REACTIVATION"),
    ("with no fraud reason", "NONE"),
    ("no fraud reason", "NONE"),
    ("without a fraud reason", "NONE"),
    ("reason none", "NONE"),
    ("NONE", "NONE"),
)

_WORD_NUMBERS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "twenty-five": 25,
    "thirty": 30,
    "forty-five": 45,
    "sixty": 60,
    "ninety": 90,
}


class DeterministicParseError(Exception):
    """Raised when English text cannot be unambiguously parsed under §1.7."""


def _mask_quoted_strings(text: str) -> tuple[str, list[str]]:
    """Replace double-quoted JSON-like strings with __QSTR_i__ placeholders."""
    strings: list[str] = []
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            j = i + 1
            buf: list[str] = []
            closed = False
            while j < n:
                c = text[j]
                if c == "\\" and j + 1 < n:
                    nxt = text[j + 1]
                    if nxt in ('"', "\\", "/"):
                        buf.append(nxt)
                    elif nxt == "n":
                        buf.append("\n")
                    elif nxt == "t":
                        buf.append("\t")
                    else:
                        buf.append(nxt)
                    j += 2
                    continue
                if c == '"':
                    closed = True
                    j += 1
                    break
                buf.append(c)
                j += 1
            if not closed:
                raise DeterministicParseError("Unclosed double quote in rule text")
            idx = len(strings)
            strings.append("".join(buf))
            out.append(f"__QSTR_{idx}__")
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out), strings


def _extract_stop_and_trim(masked: str) -> tuple[str, bool]:
    """Extract trailing stop directive and strip it from the rule text."""
    s = masked.strip()

    stop_true_patterns = [
        r"(?:[.;,]\s*(?:and\s+)?)?(?:once\s+(?:that|this|it)\s+matches\s*,?\s*)?(?:don't|do\s+not)\s+check\s+any\s+(?:further|other|more|remaining)\s+rules\.?\s*$",
        r"(?:[.;,]\s*|\s+and\s+)(?:stop\s+checking\s+(?:any\s+)?(?:further|other|remaining|the\s+rest(?:\s+of\s+the)?)\s+rules|stop\s+evaluating\s+further\s+rules|stop\s+there|stop\s+immediately)\.?\s*$",
    ]
    for pat in stop_true_patterns:
        m = re.search(pat, s, flags=re.IGNORECASE)
        if m:
            return s[: m.start()].strip(), True

    stop_false_patterns = [
        r"(?:[.;,]\s*(?:and\s+)?|\s+and\s+)(?:then\s+)?(?:keep|continue)\s+checking\s+(?:the\s+rest(?:\s+of\s+the\s+rules)?|(?:any\s+)?(?:further|other|remaining)\s+rules)\.?\s*$",
        r"(?:[.;,]\s*(?:and\s+)?)(?:do\s+not|don't)\s+stop\s+checking(?:\s+further\s+rules)?\.?\s*$",
    ]
    for pat in stop_false_patterns:
        m = re.search(pat, s, flags=re.IGNORECASE)
        if m:
            return s[: m.start()].strip(), False

    return s, False


def _split_condition_and_outcome(masked: str) -> tuple[str, str]:
    """Split masked rule text (with stop stripped) into (condition_str, outcome_str)."""
    s = masked.strip().rstrip(".").strip()

    # Case 1: Outcome-first ("Decline it as ... when ...", "Hold it ... if ...", "Approve it ... when ...")
    m_first = re.match(
        r"^(?:please\s+)?((?:decline|hold|approve)\b.+?)\s+\b(?:when|whenever|if|where|on\s+any\s+event\s+where|for\s+any\s+event\s+where|provided(?:\s+that)?)\s+(.+)$",
        s,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_first:
        return m_first.group(2).strip(), m_first.group(1).strip()

    # Case 2: Outcome-last ("If ..., then decline it as ...", "When ..., hold it as ...")
    # Find the LAST occurrence of a top-level outcome separator before decline/hold/approve.
    outcome_sep_patterns = [
        r"(?:,\s*|\s+)\bthen\s+((?:we\s+|you\s+should\s+)?(?:decline|hold|approve)\b.+)$",
        r"[;—–]\s*((?:then\s+)?(?:decline|hold|approve)\b.+)$",
        r"\.\s*((?:then\s+)?(?:decline|hold|approve)\s+(?:it|this|the\b).+)$",
        r",\s*((?:decline|hold|approve)\s+(?:it|this|the\s+(?:event|transaction|transfer|payment|cashout|request))\b.+)$",
    ]
    for pat in outcome_sep_patterns:
        # Use greedy prefix match so we split on the LAST valid outcome marker
        m_last = re.match(r"^(.+?)" + pat, s, flags=re.IGNORECASE | re.DOTALL)
        if m_last:
            cond_part = m_last.group(1).strip()
            out_part = m_last.group(2).strip()
            # Strip leading "if" / "when" / "whenever" / "for any event where" from condition
            cond_part = re.sub(
                r"^(?:if|when|whenever|where|for\s+any\s+(?:event|transaction)\s+where|on\s+any\s+(?:event|transaction)\s+where)\s+",
                "",
                cond_part,
                flags=re.IGNORECASE,
            ).strip()
            return cond_part, out_part

    raise DeterministicParseError(
        f"Could not separate condition and outcome in rule text: {masked!r}"
    )


def _parse_outcome(outcome_str: str, strings: list[str]) -> dict[str, Any]:
    """Parse decision, reason, and freeze from an outcome clause."""
    # Unmask any quoted reason code if present
    unmasked = outcome_str
    for idx, val in enumerate(strings):
        unmasked = unmasked.replace(f"__QSTR_{idx}__", val)

    low = unmasked.lower()
    m_dec = re.search(r"\b(decline|hold|approve)\b", low)
    if not m_dec:
        raise DeterministicParseError(f"Missing decision verb in outcome: {unmasked!r}")
    decision = m_dec.group(1).upper()

    # Check freeze
    has_negated_freeze = bool(
        re.search(
            r"\b(?:do\s+not|don't|without|never)\s+freez(?:e|ing)\b",
            low,
        )
    )
    has_freeze = not has_negated_freeze and bool(
        re.search(r"\bfreez(?:e|ing)\b", low)
    )
    if has_freeze and decision != "DECLINE":
        raise DeterministicParseError(
            f"freeze=True is invalid for non-DECLINE decision {decision}"
        )

    # Extract reason
    reason: str | None = None
    norm_text = re.sub(r"\s+", " ", unmasked).strip()
    for phrase, code in _REASON_PHRASES:
        if phrase.isupper():
            if re.search(rf"\b{re.escape(phrase)}\b", norm_text):
                reason = code
                break
        else:
            if re.search(rf"\b{re.escape(phrase)}\b", norm_text, flags=re.IGNORECASE):
                reason = code
                break

    if reason is None:
        # Check if "as <something>" was written with an invalid reason
        if re.search(r"\bas\s+\w+", low):
            raise DeterministicParseError(
                f"Unrecognized fraud reason in outcome: {unmasked!r}"
            )
        if decision == "APPROVE":
            reason = "NONE"
        else:
            raise DeterministicParseError(
                f"Missing fraud reason for {decision} outcome: {unmasked!r}"
            )

    return {
        "decision": decision,
        "reason": reason,
        "freeze": bool(has_freeze and decision == "DECLINE"),
    }


# ---------------------------------------------------------------------------
# Fact / Feature Resolution from English Phrases
# ---------------------------------------------------------------------------


def _extract_window_minutes(s: str) -> int | None:
    """Extract window duration in minutes from phrases like 'in the last 45 minutes' or '2 hours'."""
    m_min = re.search(
        r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|twenty-five|thirty|forty-five|sixty|ninety)\s*(?:-|\s)?\s*(?:minute|min)s?\b",
        s,
    )
    if m_min:
        tok = m_min.group(1)
        return int(tok) if tok.isdigit() else _WORD_NUMBERS[tok]

    m_hr = re.search(r"\b(\d+|one|two)\s*(?:-|\s)?\s*hours?\b", s)
    if m_hr:
        tok = m_hr.group(1)
        hrs = int(tok) if tok.isdigit() else _WORD_NUMBERS[tok]
        return hrs * 60

    return None


def _detect_include_current(s: str) -> bool | None:
    """Return True if phrase explicitly includes current event, False if explicitly excludes, None if unspecified."""
    if re.search(
        r"\b(?:including\s+(?:this|the\s+current)\s+(?:one|event|transaction|transfer|payment|cashout|card\s+transaction)|including\s+current|with\s+this\s+(?:one|event|transaction|transfer)|counting\s+this\s+(?:one|event|transaction|transfer))\b",
        s,
    ):
        return True
    if re.search(
        r"\b(?:excluding\s+(?:this|the\s+current)|not\s+counting\s+(?:this|the\s+current)|before\s+this\s+(?:one|event|transaction|transfer|payment|cashout)|prior\s+to\s+this\s+(?:one|event|transaction|transfer)|earlier\s+(?:transfers|transactions|payments|cashouts|events))\b",
        s,
    ):
        return False
    return None


def _slugify_unknown(s: str) -> str:
    cleaned = re.sub(r"__qstr_\d+__", "", s.lower())
    cleaned = re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")
    words = [
        w
        for w in cleaned.split("_")
        if w not in {"the", "of", "in", "on", "for", "this", "that", "a", "an", "to", "from", "is", "whether"}
    ]
    slug = "_".join(words[:5]) or "fact"
    return f"unknown.{slug}"


def resolve_english_fact_name(raw_subject: str) -> str:
    """Map an English fact/feature noun phrase to its exact §2 keyword or unknown.<slug>."""
    subj = raw_subject.strip().strip(",;:.")
    subj = re.sub(
        r"^(?:whether\s+|if\s+|that\s+|the\s+fact\s+that\s+)",
        "",
        subj,
        flags=re.IGNORECASE,
    ).strip()

    # 0. Direct canonical identifier check (event.*, builtin fact, or f.*)
    direct = subj.strip("`'\"")
    if direct.startswith("event.") and len(direct) > 6 and " " not in direct:
        return direct
    if direct in BUILTIN_FACTS or direct in FEATURE_SPECS:
        return direct
    if direct.startswith("f.") and " " not in direct:
        return f"unknown.{direct[2:]}"
    if direct.startswith("unknown.") and " " not in direct:
        return direct

    s = re.sub(r"\s+", " ", subj.lower()).strip()

    # Check explicit unknown risk/score/model concepts early
    if any(
        kw in s
        for kw in (
            "risk score",
            "ml score",
            "fraud score",
            "credit score",
            "ip address",
            "ip_address",
            "browser fingerprint",
            "latitude",
            "longitude",
            "chargeback",
        )
    ):
        return _slugify_unknown(s)

    win = _extract_window_minutes(s)
    inc = _detect_include_current(s)

    # ------------------------------------------------------------------
    # 1. Minutes-since features & built-in mins_since_beneficiary_add
    # ------------------------------------------------------------------
    if re.search(r"\b(?:minutes|mins|time)\s+since\b", s) or (
        ("minutes" in s or "mins" in s) and "beneficiary" in s and ("add" in s or "since" in s)
    ):
        if "beneficiary" in s:
            return "counterparty.mins_since_beneficiary_add"
        if "sim swap" in s or "sim_swap" in s or "sim-swap" in s:
            return "f.mins_since_sim_swap"
        if "device change" in s or "device_change" in s or "changed device" in s:
            return "f.mins_since_device_change"
        if "password reset" in s or "password_reset" in s or "reset" in s:
            return "f.mins_since_reset"
        if "failed login" in s or "login failure" in s or ("fail" in s and "login" in s) or s.endswith("fail"):
            return "f.mins_since_fail"
        if "login" in s:
            return "f.mins_since_login"
        if any(
            k in s
            for k in (
                "outgoing",
                "money-out",
                "money out",
                "debit",
                "payment",
                "spending",
                "outflow",
            )
        ):
            return "f.mins_since_out"
        return _slugify_unknown(s)

    # Early non-windowed built-in check for 'how many days ago ... first paid/seen'
    # so 'how many' doesn't misroute into windowed count features!
    if "day" in s and any(
        k in s
        for k in (
            "first seen",
            "first_seen",
            "first paid",
            "first sent",
            "first transfer",
        )
    ):
        return "counterparty.first_seen_days"

    # ------------------------------------------------------------------
    # 2. Windowed historical features (whenever a minute/hour window is present)
    # ------------------------------------------------------------------
    if win is not None or re.search(
        r"\b(?:count\s+of|number\s+of|how\s+many|sum\s+of|total\s+amount|total\s+outgoing|maximum|largest|highest|distinct|different|unique)\b",
        s,
    ):
        # Distinct agents on MFS cashouts
        if "agent" in s:
            if win == 90 and inc is not False:
                return "f.agents_90m"
            return _slugify_unknown(s)

        # Bill payments count
        if "bill" in s and win is not None:
            if win == 20 and inc is not True:
                return "f.bills_20m"
            return _slugify_unknown(s)

        # Distinct senders / payers to counterparty
        if any(
            k in s
            for k in (
                "sender",
                "payer",
                "accounts sending",
                "accounts paying",
                "accounts that transferred",
                "accounts that sent",
                "different accounts to this",
                "distinct accounts to this",
            )
        ) or ("counterparty" in s and "distinct" in s and "account" in s) or (
            "payee" in s and "distinct" in s and "account" in s
        ):
            if win == 15 and inc is not False:
                return "f.senders_15m"
            if win == 30 and inc is not False:
                return "f.cp_senders_30m"
            if win == 60:
                if inc is True:
                    return "f.senders_to_cp_60m"
                return "f.payers_60m"
            return _slugify_unknown(s)

        # Card windowed features
        if "card" in s and win is not None:
            if "small" in s or "100" in s:
                if win == 10 and inc is not True:
                    return "f.small_card_10m"
                return _slugify_unknown(s)
            if any(k in s for k in ("max", "largest", "highest", "biggest")):
                if win == 120 and inc is not False:
                    return "f.card_max_120m"
                if win == 30 and inc is not True:
                    return "f.card_max_30m"
                return _slugify_unknown(s)
            # Card count
            if inc is True:
                return _slugify_unknown(s)
            if win == 5:
                return "f.card_cnt_5m"
            if win == 10:
                return "f.card_count_10m"
            if win == 15:
                return "f.card_txn_15m"
            if win == 30:
                return "f.card_30m"
            return _slugify_unknown(s)

        # Failed logins windowed features
        if ("fail" in s or "unsuccessful" in s) and ("login" in s or "sign" in s or "attempt" in s):
            if inc is True:
                return _slugify_unknown(s)
            if "device" in s and "customer" not in s:
                if win == 30:
                    return "f.dev_fail_30m"
                return _slugify_unknown(s)
            if win == 20:
                return "f.failed_logins_20m"
            if win == 25:
                return "f.failed_25m"
            if win == 30:
                return "f.failed_logins_30m"
            if win == 45:
                return "f.failed_logins_45m"
            if win == 60:
                return "f.failed_logins_60m"
            return _slugify_unknown(s)

        # Device-grouped / distinct devices features
        if any(k in s for k in ("distinct device", "different device", "unique device", "devices used by")):
            if win == 60 and inc is not True:
                return "f.devices_60m"
            return _slugify_unknown(s)

        if "device" in s and any(
            k in s
            for k in (
                "distinct customer",
                "different customer",
                "unique customer",
                "different people",
                "distinct people",
                "people on this device",
                "customers on this device",
                "users on this device",
            )
        ):
            if win == 60 and inc is not True:
                return "f.dev_people_60m"
            return _slugify_unknown(s)

        if "device" in s and any(k in s for k in ("10000", "10,000", "big", "large")):
            if win == 60 and inc is not True:
                return "f.dev_big_60m"
            return _slugify_unknown(s)

        # MFS cashout windowed features
        if "cashout" in s or "cash-out" in s or "cash out" in s or ("mfs" in s and win is not None):
            if any(k in s for k in ("max", "largest", "highest", "biggest")):
                if win == 45 and inc is not True:
                    return "f.cash_max_45m"
                return _slugify_unknown(s)
            if inc is True:
                return _slugify_unknown(s)
            if win == 60 and ("customer" in s or "account" not in s):
                return "f.cash_count_60m"
            if win == 10:
                return "f.cashouts_10m"
            return _slugify_unknown(s)

        # Outgoing sum to NEW counterparties/payees
        if ("new" in s and ("payee" in s or "counterparty" in s or "recipient" in s)) and any(
            k in s for k in ("sum", "total", "amount")
        ):
            if win == 90 and inc is not True:
                return "f.out_new_sum_90m"
            return _slugify_unknown(s)

        # Customer sum across transfers & logins (f.cust_amt_60m)
        if "customer" in s and any(k in s for k in ("sum", "total")) and (
            "login" in s or ("transfer" in s and "account" not in s)
        ):
            if win == 60 and inc is not True:
                return "f.cust_amt_60m"
            return _slugify_unknown(s)

        # Max transfer amount on account
        if "transfer" in s and any(k in s for k in ("max", "largest", "highest", "biggest")):
            if win == 60 and inc is not True:
                return "f.tr_max_60m"
            return _slugify_unknown(s)

        # Sum of outgoing money-out events on account
        if any(k in s for k in ("sum", "total")) and any(
            k in s
            for k in (
                "outgoing",
                "money-out",
                "money out",
                "outflow",
                "spent",
                "spending",
                "payment",
                "debit",
            )
        ):
            if win == 30 and inc is True:
                return "f.out_sum_30m_inc"
            if inc is True:
                return _slugify_unknown(s)
            if win == 15:
                return "f.out_sum_15m"
            if win == 30:
                return "f.out_sum_30m"
            if win == 60:
                return "f.out_sum_60m"
            if win == 90:
                return "f.out_sum_90m"
            return _slugify_unknown(s)

        # Count of outgoing money-out events on account
        if any(k in s for k in ("count", "number of", "how many")) or (
            win is not None
            and any(
                k in s
                for k in ("outgoing", "money-out", "money out", "payment", "outflow", "debit")
            )
        ):
            if inc is True:
                return _slugify_unknown(s)
            if win == 10:
                return "f.out_count_10m"
            if win == 15:
                return "f.out_count_15m"
            if win == 20:
                return "f.out_count_20m"
            if win == 25:
                return "f.out_count_25m"
            if win == 30:
                return "f.out_count_30m"
            if win == 60:
                return "f.out_cnt_60m"
            return _slugify_unknown(s)

        if win is not None:
            return _slugify_unknown(s)

    # ------------------------------------------------------------------
    # 3. Latest-value historical features (no window)
    # ------------------------------------------------------------------
    if any(k in s for k in ("latest", "last", "previous", "most recent", "prior")):
        if "memo" in s or "note" in s:
            if any(
                k in s
                for k in ("cashout", "cash-out", "outgoing", "money-out", "money out")
            ):
                return "f.last_out_memo"
            return "f.last_memo"
        if "reset" in s and "method" in s:
            return "f.last_reset_method"
        if "new device" in s or "new_device_id" in s or ("device" in s and "change" in s):
            return "f.new_device"

    # ------------------------------------------------------------------
    # 4. Built-in Facts (8)
    # ------------------------------------------------------------------
    if "balance" in s or any(
        k in s
        for k in (
            "could still spend",
            "can still spend",
            "spendable",
            "available funds",
        )
    ):
        return "account.balance"
    if "hour" in s and (
        "dhaka" in s
        or "clock" in s
        or "local" in s
        or "day" in s
        or "transaction" in s
        or "txn" in s
        or "event" in s
        or s in ("the hour", "hour")
    ):
        return "txn.hour"
    if any(
        h in s
        for h in (
            "home geo",
            "home location",
            "home city",
            "home district",
            "home region",
            "home area",
        )
    ) and (
        any(
            k in s
            for k in (
                "match",
                "same",
                "is home",
                "at home",
                "from home",
                "geo is home",
                "transaction",
                "txn",
                "this event",
                "outside",
                "different",
            )
        )
        or re.search(
            r"\b(?:in|at|from)\s+(?:the\s+|their\s+)?(?:customer'?s?\s+)?home\b", s
        )
    ):
        return "txn.geo_is_home"
    if any(
        k in s
        for k in (
            "percent of",
            "percentage of",
            "pct of",
            "% of",
            "percentage",
            "percent",
        )
    ) and ("monthly" in s or "average" in s or "avg" in s):
        return "txn.amount_pct_of_monthly_avg"
    if ("payee" in s or "counterparty" in s or "recipient" in s) and (
        "is new" in s
        or "new payee" in s
        or "new counterparty" in s
        or "never seen" in s
        or "never paid" in s
    ):
        return "counterparty.is_new"
    if "day" in s and any(
        k in s
        for k in (
            "first seen",
            "first_seen",
            "first paid",
            "first sent",
            "first transfer",
        )
    ):
        return "counterparty.first_seen_days"
    if ("payee" in s or "counterparty" in s or "recipient" in s or "beneficiary" in s) and (
        "confirmed fraud" in s
        or "fraudster" in s
        or "fraudulent" in s
        or "known fraud" in s
        or ("confirmed" in s and "fraud" in s)
        or ("analyst" in s and "fraud" in s)
    ):
        return "counterparty.confirmed_fraud"

    # ------------------------------------------------------------------
    # 5. Direct Event Fields (event.*)
    # ------------------------------------------------------------------
    if "customer" in s or s.startswith("their "):
        if "segment" in s:
            return "event.customer.segment"
        if "age band" in s or "age_band" in s or "age group" in s:
            return "event.customer.age_band"
        if "account age" in s or "account_age_days" in s:
            return "event.customer.account_age_days"
        if "last active" in s or "last_active_days" in s or "inactive" in s or "dormant" in s or "dormancy" in s:
            return "event.customer.last_active_days"
        if "average monthly" in s or "avg_monthly_out" in s or "monthly average" in s or "monthly outgoing" in s:
            return "event.customer.avg_monthly_out"
        if "home geo" in s or "home_geo" in s or "home location" in s:
            return "event.customer.home_geo"
        if "customer id" in s or s in ("customer.id", "the customer's id", "customer's id"):
            return "event.customer.id"

    if "counterparty" in s or "payee" in s or "recipient" in s:
        if "first seen" in s or "first_seen" in s:
            return "event.counterparty.first_seen"
        if "bank" in s:
            return "event.counterparty.bank"
        if "name" in s:
            return "event.counterparty.name"
        if "account" in s or "id" in s:
            return "event.counterparty.account_id"

    if "beneficiary" in s:
        if "bank" in s:
            return "event.beneficiary.bank"
        if "name" in s:
            return "event.beneficiary.name"
        return "event.beneficiary.account_id"

    if "merchant" in s:
        if "category" in s or "mcc" in s:
            return "event.merchant.category"
        if "country" in s:
            return "event.merchant.country"
        return "event.merchant.id"

    if "entry mode" in s or "entry_mode" in s:
        return "event.entry_mode"
    if "biller category" in s or "biller_category" in s or "biller" in s:
        return "event.biller_category"
    if "source country" in s or "source_country" in s:
        return "event.source_country"
    if "salary source" in s or s in ("source", "the source", "employer"):
        return "event.source"
    if "old device" in s or "old_device_id" in s or "previous device" in s:
        return "event.old_device_id"
    if "new device" in s or "new_device_id" in s:
        return "event.new_device_id"
    if "agent id" in s or "agent_id" in s or s in ("agent", "the agent"):
        return "event.agent_id"
    if "card id" in s or "card_id" in s or s in ("card", "the card"):
        return "event.card_id"
    if "rail" in s:
        return "event.rail"
    if "memo" in s or "payment note" in s or s in ("note", "the note"):
        return "event.memo"
    if "reset method" in s or s in ("method", "the method", "the password reset method"):
        return "event.method"
    if "login succeeded" in s or "login success" in s or s in ("success", "whether login succeeded"):
        return "event.success"
    if "verdict" in s:
        return "event.verdict"
    if "ref_seq" in s or "referenced seq" in s or "reference seq" in s:
        return "event.ref_seq"
    if "device id" in s or "device_id" in s or s in ("device", "the device", "this device"):
        return "event.device_id"
    if "home geo" in s or "home_geo" in s:
        return "event.customer.home_geo"
    if "geo" in s or "location" in s:
        return "event.geo"
    if "amount" in s:
        return "event.amount"
    if "account id" in s or "account_id" in s or s in ("account", "the account"):
        return "event.account_id"
    if "event type" in s or "transaction type" in s or s in ("type", "the type", "the event"):
        return "event.type"
    if "session id" in s or "session_id" in s:
        return "event.session_id"
    if "received_at" in s or "received at" in s:
        return "event.received_at"
    if "timestamp" in s or s == "ts":
        return "event.ts"
    if s in ("seq", "sequence", "sequence number", "the sequence number"):
        return "event.seq"
    if "age band" in s or "age group" in s:
        return "event.customer.age_band"
    if "segment" in s:
        return "event.customer.segment"
    if "account age" in s:
        return "event.customer.account_age_days"
    if "last active" in s or "dormant" in s or "inactive" in s:
        return "event.customer.last_active_days"

    return _slugify_unknown(s)


# ---------------------------------------------------------------------------
# Literal & List Value Parsing
# ---------------------------------------------------------------------------


def _parse_scalar_value(raw_val: str, fact_name: str, strings: list[str]) -> Any:
    """Parse a scalar RHS value according to §1.7 strict typing & enum aliases."""
    v = raw_val.strip().rstrip(".,;").strip()

    # Explicit type cast: 'the string __QSTR_0__'
    m_str_cast = re.match(
        r"^(?:the\s+)?string\s+(__QSTR_(\d+)__)$", v, flags=re.IGNORECASE
    )
    if m_str_cast:
        return strings[int(m_str_cast.group(2))]

    # Direct quoted string placeholder
    m_qstr = re.match(r"^__QSTR_(\d+)__$", v)
    if m_qstr:
        return strings[int(m_qstr.group(1))]

    # Explicit type cast: 'the number 1' / 'the integer 42'
    m_num_cast = re.match(
        r"^(?:the\s+)?(?:number|integer|int)\s+(-?[\d,]+)$", v, flags=re.IGNORECASE
    )
    if m_num_cast:
        return int(m_num_cast.group(1).replace(",", ""))

    low = v.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low == "null" or low == "none":
        return None

    # Check known enum aliases BEFORE stripping numbers (e.g., age_band "60+", "18-25")
    if fact_name in _PLAIN_ENUM_VALUES:
        cleaned_enum = re.sub(r"^(?:a|an|the)\s+", "", low).strip()
        if cleaned_enum in _PLAIN_ENUM_VALUES[fact_name]:
            return _PLAIN_ENUM_VALUES[fact_name][cleaned_enum]

    # Numeric value with optional units ("50,000 Taka", "30 minutes", "15 days", "200%")
    m_num = re.match(
        r"^(-?[\d,]+)(?:\s*(?:taka|bdt|tk|minutes?|mins?|days?|%|percent|hours?|times?|events?|transactions?|transfers?|payments?|attempts?|logins?|accounts?|senders?|devices?|agents?))?$",
        low,
    )
    if m_num:
        return int(m_num.group(1).replace(",", ""))

    if low in _WORD_NUMBERS:
        return _WORD_NUMBERS[low]

    # Global plain enum fallback (e.g. RTGS, ONLINE, POS, ELDERLY, FRAUD, LEGIT)
    cleaned = re.sub(r"^(?:a|an|the)\s+", "", low).strip()
    for enum_table in _PLAIN_ENUM_VALUES.values():
        if cleaned in enum_table:
            return enum_table[cleaned]

    # Unmask any embedded placeholder if present, else return raw token if uppercase code
    if re.match(r"^[A-Z0-9_+-]+$", v):
        return v

    raise DeterministicParseError(
        f"Cannot parse scalar literal {raw_val!r} for fact {fact_name!r}"
    )


def _parse_list_values(raw_list: str, fact_name: str, strings: list[str]) -> list[Any]:
    """Parse a list of values from phrases like '__QSTR_0__, __QSTR_1__, or __QSTR_2__' or 'an empty list'."""
    s = raw_list.strip().rstrip(".").strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1].strip()

    if not s or re.search(
        r"\b(?:empty\s+list|no\s+values|nothing\s+at\s+all|\(empty\)|\(none\))\b",
        s,
        flags=re.IGNORECASE,
    ):
        return []

    # Split on commas, and leading "or " / "and " on the final item
    parts_raw = re.split(r"\s*,\s*|\s+\b(?:or|and)\b\s+", s)
    items: list[Any] = []
    for p in parts_raw:
        tok = p.strip()
        if not tok:
            continue
        tok = re.sub(r"^(?:or|and)\s+", "", tok, flags=re.IGNORECASE).strip()
        if not tok:
            continue
        items.append(_parse_scalar_value(tok, fact_name, strings))
    return items


# ---------------------------------------------------------------------------
# Atomic Leaf & Recursive Boolean Condition Parser
# ---------------------------------------------------------------------------

# Ordered from most-specific multi-word operator phrases to general 'is' / 'equals'
_LEAF_OPERATOR_PATTERNS: tuple[tuple[str, str], ...] = (
    # is_missing
    (
        r"^(.+?)\s+(?:is\s+missing\s+or\s+null|is\s+null\s+or\s+missing|is\s+missing|is\s+null|is\s+not\s+present|has\s+no\s+value)$",
        "is_missing",
    ),
    # contains_any
    (
        r"^(.+?)\s+contains\s+any\s+of(?:\s+these|\s+the\s+following)?(?:\s*,\s*ignoring\s+case|\s+case-insensitively)?(?:(?=\s*:)|\b)\s*:?\s*(.+)$",
        "contains_any",
    ),
    # in / not_in (including empty list phrases!)
    (
        r"^(.+?)\s+(?:is\s+none\s+of(?:\s+these|\s+the\s+following)?\b|is\s+not\s+one\s+of(?:\s+these|\s+the\s+following)?\b|is\s+not\s+in\b)\s*:?\s*(.+)$",
        "not_in",
    ),
    (
        r"^(.+?)\s+(?:is\s+one\s+of(?:\s+these|\s+the\s+following)?\b|is\s+in(?:\s+the\s+list)?\b)\s*:?\s*(.+)$",
        "in",
    ),
    # gte / lte with trailing 'or more' / 'or less'
    (
        r"^(.+?)\s+(?:is\s+|equals\s+)?(-?[\d,]+\s*(?:taka|bdt|tk|minutes?|mins?|days?|%|percent|hours?)?|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty-five|sixty|ninety)\b)\s+or\s+more$",
        "gte",
    ),
    (
        r"^(.+?)\s+(?:is\s+|equals\s+)?(-?[\d,]+\s*(?:taka|bdt|tk|minutes?|mins?|days?|%|percent|hours?)?|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty-five|sixty|ninety)\b)\s+or\s+(?:less|fewer)$",
        "lte",
    ),
    # gte / lte with prefix 'at least' / 'no more than' / 'at most'
    (
        r"^(.+?)\s+(?:is\s+)?(?:at\s+least|greater\s+than\s+or\s+equal\s+to|no\s+less\s+than|not\s+less\s+than|>=)\s+(.+)$",
        "gte",
    ),
    (
        r"^(.+?)\s+(?:is\s+)?(?:no\s+more\s+than|at\s+most|less\s+than\s+or\s+equal\s+to|not\s+more\s+than|not\s+greater\s+than|<=)\s+(.+)$",
        "lte",
    ),
    # gt / lt
    (
        r"^(.+?)\s+(?:is\s+(?:strictly\s+)?(?:more|greater|higher|larger|bigger)\s+than|exceeds|is\s+above|is\s+over|>)\s+(.+)$",
        "gt",
    ),
    (
        r"^(.+?)\s+(?:is\s+(?:strictly\s+)?(?:less|fewer|lower|smaller)\s+than|is\s+below|is\s+under|<)\s+(.+)$",
        "lt",
    ),
    # neq
    (
        r"^(.+?)\s+(?:is\s+not\s+equal\s+to|does\s+not\s+equal|is\s+something\s+other\s+than|differs\s+from|!=)\s+(.+)$",
        "neq",
    ),
    # eq (explicit 'equals' / 'is equal to' before bare 'is')
    (
        r"^(.+?)\s+(?:is\s+equal\s+to|equals|==)\s+(.+)$",
        "eq",
    ),
)


def _parse_atomic_leaf(clause: str, strings: list[str]) -> dict[str, Any]:
    """Parse a single atomic English condition into a leaf AST dict."""
    s = clause.strip().strip(".").strip()
    # Strip leading numbering/bullets like "(1)", "1.", "a)", "- "
    s = re.sub(r"^(?:\(\d+\)|\([a-zA-Z]\)|\d+[.)]|[a-zA-Z]\)|[-•*])\s*", "", s).strip()
    low_pre = re.sub(r"\s+", " ", s.lower()).strip()

    # 0. Pre-intercept natural-English phrasing that would otherwise collide with numeric/generic regexes!
    # Age band phrasing: "the customer is aged 60 or more", "customer is aged 18 to 25"
    m_aged = re.match(
        r"^(?:the\s+)?customer\s+is\s+(?:aged\s+|in\s+age\s+band\s+)?(18\s*(?:-|to)\s*25|26\s*(?:-|to)\s*35|36\s*(?:-|to)\s*45|46\s*(?:-|to)\s*59|60\+|60\s+or\s+(?:more|older)|60\s+and\s+(?:over|above))$",
        low_pre,
    )
    if m_aged:
        raw_band = re.sub(r"\s+", " ", m_aged.group(1)).strip()
        raw_band = re.sub(r"\s*-\s*", "-", raw_band)
        band_val = _PLAIN_ENUM_VALUES["event.customer.age_band"][raw_band]
        return {"fact": "event.customer.age_band", "op": "eq", "value": band_val}

    # Customer segment phrasing: "the customer is an elderly customer", "the customer is salaried"
    m_seg = re.match(
        r"^(?:the\s+)?customer\s+is\s+(?:a\s+|an\s+|in\s+the\s+)?(student|salaried|business|elderly|expat[\s_]family|general)(?:\s+customer|\s+segment)?$",
        low_pre,
    )
    if m_seg:
        seg_key = m_seg.group(1).replace("_", " ")
        return {
            "fact": "event.customer.segment",
            "op": "eq",
            "value": _PLAIN_ENUM_VALUES["event.customer.segment"][seg_key],
        }

    # Rail phrasing: "the transfer is sent by RTGS", "it is sent via internal transfer"
    m_rail_sent = re.match(
        r"^(?:this|it|the\s+transfer|the\s+payment|the\s+transaction)\s+(?:is\s+|was\s+)?(?:sent\s+(?:by|via|over|through)|uses(?:\s+the)?)\s+(npsb|beftn|rtgs|internal(?:\s+transfer|\s+rail)?)(?:\s+rail)?$",
        low_pre,
    )
    if m_rail_sent:
        r_key = m_rail_sent.group(1).strip()
        return {
            "fact": "event.rail",
            "op": "eq",
            "value": _PLAIN_ENUM_VALUES["event.rail"][r_key],
        }

    # Entry mode phrasing: "this is an online card payment", "the card payment is at a point of sale"
    if re.match(
        r"^(?:this\s+is\s+an\s+online\s+card\s+(?:payment|transaction)|(?:the\s+)?card\s+(?:payment|transaction)\s+(?:is|was)\s+online)$",
        low_pre,
    ):
        return {"fact": "event.entry_mode", "op": "eq", "value": "ONLINE"}
    if re.match(
        r"^(?:this\s+is\s+a\s+(?:pos|point[\s-]of[\s-]sale)\s+card\s+(?:payment|transaction)|(?:the\s+)?card\s+(?:payment|transaction)\s+(?:is|was)\s+(?:at\s+a\s+)?(?:pos|point[\s-]of[\s-]sale))$",
        low_pre,
    ):
        return {"fact": "event.entry_mode", "op": "eq", "value": "POS"}

    # Confirmed fraudster phrasing: "the payee has been confirmed as a fraudster by the bank's analysts"
    if re.search(
        r"^(?:the\s+|this\s+)?(?:payee|counterparty|recipient)\s+(?:is|was|has\s+been)\s+not\s+.*?\b(?:confirmed|known)\b.*?\bfraud",
        low_pre,
    ):
        return {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": False}
    if re.search(
        r"^(?:the\s+|this\s+)?(?:payee|counterparty|recipient)\s+(?:is|was|has\s+been)\s+.*?\b(?:confirmed|flagged|marked|known)\b.*?\bfraud",
        low_pre,
    ):
        return {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True}

    # Home geo / city / district natural phrasing without explicit '= true/false'
    if any(
        h in low_pre
        for h in (
            "home geo",
            "home location",
            "home city",
            "home district",
            "home region",
            "home area",
        )
    ):
        if not re.search(r"\b(?:equals|is\s+equal\s+to|is\s+not\s+equal\s+to|is\s+one\s+of|is\s+none\s+of|is\s+missing|__qstr_)\b", low_pre):
            if re.search(
                r"\b(?:outside|not\s+in|not\s+from|not\s+the\s+same\s+as|away\s+from|different\s+from)\b",
                low_pre,
            ):
                return {"fact": "txn.geo_is_home", "op": "eq", "value": False}
            if re.search(
                r"\b(?:same\s+as|matches|from\s+(?:the\s+|their\s+)?(?:customer'?s?\s+)?home|in\s+(?:the\s+|their\s+)?(?:customer'?s?\s+)?home|at\s+(?:the\s+|their\s+)?(?:customer'?s?\s+)?home)\b",
                low_pre,
            ):
                return {"fact": "txn.geo_is_home", "op": "eq", "value": True}

    # 1. Explicit operator patterns (excluding bare 'is' so boolean shorthands don't collide)
    for pat, op in _LEAF_OPERATOR_PATTERNS:
        m = re.match(pat, s, flags=re.IGNORECASE)
        if m:
            subj = m.group(1).strip()
            fact_name = resolve_english_fact_name(subj)
            if op == "is_missing":
                return {"fact": fact_name, "op": "is_missing", "value": True}
            rhs = m.group(2).strip()
            if op in ("in", "not_in", "contains_any"):
                val = _parse_list_values(rhs, fact_name, strings)
            else:
                val = _parse_scalar_value(rhs, fact_name, strings)
            return {"fact": fact_name, "op": op, "value": val}

    low = re.sub(r"\s+", " ", s.lower()).strip()

    # 2. Natural-English boolean & event-type shorthands
    # Event type shorthands: "this is a transfer", "the event is an MFS cashout"
    m_ev_type = re.match(
        r"^(?:this|it|the\s+event|the\s+transaction|this\s+event|this\s+transaction)\s+is\s+(?:a|an)\s+(.+)$",
        low,
    )
    if m_ev_type:
        ev_phrase = m_ev_type.group(1).strip()
        if ev_phrase in _EVENT_TYPE_ALIASES:
            return {
                "fact": "event.type",
                "op": "eq",
                "value": _EVENT_TYPE_ALIASES[ev_phrase],
            }

    if re.match(
        r"^(?:the\s+)?(?:payee|counterparty|recipient)\s+is\s+(?:brand\s+)?new(?:\s+to\s+this\s+customer|\s+never\s+seen\s+before)?$",
        low,
    ):
        return {"fact": "counterparty.is_new", "op": "eq", "value": True}
    if re.match(
        r"^(?:the\s+)?(?:payee|counterparty|recipient)\s+is\s+(?:not\s+new|known|already\s+known)$",
        low,
    ):
        return {"fact": "counterparty.is_new", "op": "eq", "value": False}

    if re.match(
        r"^(?:the\s+)?(?:payee|counterparty|recipient)\s+(?:is|has\s+been)\s+(?:a\s+)?confirmed\s+fraud(?:\s+payee|\s+account)?$",
        low,
    ):
        return {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True}
    if re.match(
        r"^(?:the\s+)?(?:payee|counterparty|recipient)\s+is\s+not\s+(?:a\s+)?confirmed\s+fraud(?:\s+payee|\s+account)?$",
        low,
    ):
        return {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": False}

    if re.search(r"\b(?:outside|not\s+in|away\s+from|different\s+from)\b", low) and (
        "home geo" in low or "home location" in low
    ):
        return {"fact": "txn.geo_is_home", "op": "eq", "value": False}
    if ("home geo" in low or "home location" in low) and re.search(
        r"\b(?:matches|is\s+the\s+customer's|in\s+the\s+customer's|from\s+the\s+customer's|at\s+home)\b",
        low,
    ):
        return {"fact": "txn.geo_is_home", "op": "eq", "value": True}

    if low in ("the login succeeded", "the login was successful", "login succeeded"):
        return {"fact": "event.success", "op": "eq", "value": True}
    if low in ("the login failed", "the login was unsuccessful", "login failed"):
        return {"fact": "event.success", "op": "eq", "value": False}

    # 3. Bare 'is not' / 'is' comparisons (e.g. 'the transfer rail is RTGS', 'customer segment is not ELDERLY')
    m_is_not = re.match(r"^(.+?)\s+is\s+not\s+(.+)$", s, flags=re.IGNORECASE)
    if m_is_not:
        fact_name = resolve_english_fact_name(m_is_not.group(1))
        val = _parse_scalar_value(m_is_not.group(2), fact_name, strings)
        return {"fact": fact_name, "op": "neq", "value": val}

    m_is = re.match(r"^(.+?)\s+is\s+(.+)$", s, flags=re.IGNORECASE)
    if m_is:
        fact_name = resolve_english_fact_name(m_is.group(1))
        val = _parse_scalar_value(m_is.group(2), fact_name, strings)
        return {"fact": fact_name, "op": "eq", "value": val}

    raise DeterministicParseError(f"Could not parse atomic condition: {clause!r}")


def _split_numbered_items(body: str) -> list[str] | None:
    """Split '(1) A, (2) B, and (3) C' or '(a) A; (b) B' into items if numbered markers exist."""
    markers = list(
        re.finditer(r"(?:^|[,;]\s*|\s+(?:and|or)\s+|\s+)(\(\d+\)|\([a-z]\))(?=\s)", body, flags=re.IGNORECASE)
    )
    if len(markers) >= 2:
        items: list[str] = []
        for idx, m in enumerate(markers):
            start = m.end()
            end = markers[idx + 1].start() if idx + 1 < len(markers) else len(body)
            piece = body[start:end].strip().rstrip(",;").strip()
            piece = re.sub(r"\s+(?:and|or)$", "", piece, flags=re.IGNORECASE).strip()
            if piece:
                items.append(piece)
        if len(items) >= 2:
            return items
    return None


def _try_validated_conjunction_split(
    s: str,
    conj: str,
    strings: list[str],
    depth: int,
    *,
    require_punctuation: bool = False,
) -> list[dict[str, Any]] | None:
    """Split s on top-level `conj` ('and' or 'or') only at boundaries yielding valid conditions."""
    if conj == "or":
        pattern = r"[,;]\s*\bor\b\s+" if require_punctuation else r"(?:[,;]\s*|\s+)\bor\b\s+"
    else:
        pattern = (
            r"[,;]\s*\band\b(?:\s+also|\s+on\s+top\s+of\s+(?:both|all)\s+of\s+those\s*,?)?\s+"
            if require_punctuation
            else r"(?:[,;]\s*|\s+)\band\b(?:\s+also|\s+on\s+top\s+of\s+(?:both|all)\s+of\s+those\s*,?)?\s+"
        )
    matches = list(re.finditer(pattern, s, flags=re.IGNORECASE))
    if not matches:
        return None

    # Filter out 'or'/'and' spans that clearly belong inside leaf operators, paired brackets, or list tails
    valid_spans: list[tuple[int, int]] = []
    for m in matches:
        left_ctx = s[: m.start()].lower()
        right_ctx = s[m.end() :].lower()

        if conj == "or":
            # Skip 'or' belonging to an inner '... and either B or C'
            if not left_ctx.lstrip().startswith("either ") and re.search(
                r"\band\s+either\b", left_ctx
            ):
                continue
            # "is missing or null"
            if left_ctx.endswith("is missing") and right_ctx.startswith("null"):
                continue
            # "<number> or more / less"
            if right_ctx.startswith(("more", "less", "fewer")) and re.search(
                r"(?:\d|zero|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty-five|sixty|ninety)\s*$",
                left_ctx,
            ):
                continue
            # "transfer or mfs cashout"
            if left_ctx.endswith(("transfer", "transfers")) and right_ctx.startswith(
                "mfs cashout"
            ):
                continue

        if conj == "and":
            # Skip 'and' belonging to an inner '... or both B and C'
            if not left_ctx.lstrip().startswith("both ") and re.search(
                r"\bor\s+both\b", left_ctx
            ):
                continue
            # "logins and (outgoing )?transfers" / "transfers and mfs cashouts"
            if left_ctx.endswith(("login", "logins")) and right_ctx.startswith(
                ("transfer", "outgoing transfer")
            ):
                continue
            if left_ctx.endswith(("transfer", "transfers")) and right_ctx.startswith(
                "mfs cashout"
            ):
                continue

        # Inside a list literal after 'is one of:' / 'is none of:' / 'contains any of...:'
        # if right_ctx starts with a bare quoted string or scalar with no verb!
        if re.match(r"^__qstr_\d+__\s*(?:$|[,;.]|\s+(?:and|or)\b)", right_ctx):
            continue

        valid_spans.append((m.start(), m.end()))

    if not valid_spans:
        return None

    # Greedy left-to-right segmentation where every segment must parse cleanly!
    parsed_parts: list[dict[str, Any]] = []
    seg_start = 0
    for sp_start, sp_end in valid_spans:
        candidate = s[seg_start:sp_start].strip().rstrip(",;").strip()
        if not candidate:
            continue
        try:
            node = _parse_condition(candidate, strings, depth + 1)
            parsed_parts.append(node)
            seg_start = sp_end
        except DeterministicParseError:
            # This 'and'/'or' was internal to a multi-word subject/clause; keep accumulating!
            continue

    if not parsed_parts:
        return None

    tail = s[seg_start:].strip().rstrip(",;.").strip()
    try:
        tail_node = _parse_condition(tail, strings, depth + 1)
    except DeterministicParseError:
        return None

    parsed_parts.append(tail_node)
    return parsed_parts if len(parsed_parts) >= 2 else None


def _parse_condition(cond_str: str, strings: list[str], depth: int = 1) -> dict[str, Any]:
    """Recursively parse an English condition block into an AST node."""
    if depth > 6:
        raise DeterministicParseError("Condition nesting depth exceeds maximum limit")

    s = cond_str.strip().rstrip(".").strip()
    # Strip balanced outer parentheses if they wrap the entire expression
    while s.startswith("(") and s.endswith(")"):
        inner = s[1:-1].strip()
        # Verify parentheses are actually balanced across inner
        bal = 0
        balanced = True
        for ch in inner:
            if ch == "(":
                bal += 1
            elif ch == ")":
                bal -= 1
                if bal < 0:
                    balanced = False
                    break
        if balanced and bal == 0:
            s = inner
        else:
            break

    low = re.sub(r"\s+", " ", s.lower()).strip()

    # 1. Empty all / any groups
    if re.search(
        r"\ball\s+of\s+(?:an\s+empty\s+list(?:\s+of\s+conditions)?|no\s+conditions)\b",
        low,
    ) or re.match(r"^all\s+of\s+these(?:\s+hold)?\s*:\s*(?:\(none\)|\(empty\)|none)?$", low):
        return {"all": []}

    if re.search(
        r"\bany(?:\s+one)?\s+of\s+(?:an\s+empty\s+list(?:\s+of\s+conditions)?|no\s+conditions)\b",
        low,
    ) or re.match(
        r"^any(?:\s+one)?\s+of\s+these(?:\s+hold)?\s*:\s*(?:\(none\)|\(empty\)|none)?$",
        low,
    ):
        return {"any": []}

    # 2. Explicit "and on top of both/all of those, <C>" outer conjunction
    m_ontop = re.match(
        r"^(.+?)\s*,?\s+and\s+on\s+top\s+of\s+(?:both|all)\s+of\s+those\s*,?\s+(.+)$",
        s,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_ontop:
        left_node = _parse_condition(m_ontop.group(1), strings, depth + 1)
        right_node = _parse_condition(m_ontop.group(2), strings, depth + 1)
        if "all" in left_node:
            return {"all": [*left_node["all"], right_node]}
        return {"all": [left_node, right_node]}

    # 3. Explicit colon group headers: "all of these:", "any one of these:", "three things come together:"
    m_all_hdr = re.match(
        r"^(?:all\s+of\s+(?:these|the\s+following)(?:\s+conditions)?(?:\s+hold|\s+are\s+true|\s+apply)?|(?:every\s+one\s+of\s+these)|(?:two|three|four|five|\d+)\s+things\s+(?:come\s+together|hold|are\s+true|happen))\s*:\s*(.+)$",
        s,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_all_hdr:
        body = m_all_hdr.group(1).strip()
        numbered = _split_numbered_items(body)
        if numbered:
            return {
                "all": [_parse_condition(item, strings, depth + 1) for item in numbered]
            }
        # Otherwise split by semicolons/newlines or 'and'
        semi_parts = [p.strip() for p in re.split(r"\s*;\s*|\n+", body) if p.strip()]
        if len(semi_parts) >= 2:
            cleaned = [
                re.sub(r"^(?:and|or)\s+", "", p, flags=re.IGNORECASE).strip()
                for p in semi_parts
            ]
            return {
                "all": [_parse_condition(item, strings, depth + 1) for item in cleaned]
            }
        and_nodes = _try_validated_conjunction_split(body, "and", strings, depth)
        if and_nodes:
            return {"all": and_nodes}
        return {"all": [_parse_condition(body, strings, depth + 1)]}

    m_any_hdr = re.match(
        r"^(?:any(?:\s+one)?\s+of\s+(?:these|the\s+following)(?:\s+conditions)?(?:\s+holds?|\s+is\s+true|\s+are\s+true|\s+applies)?|at\s+least\s+one\s+of\s+(?:these|the\s+following)(?:\s+holds?|\s+is\s+true)?)\s*:\s*(.+)$",
        s,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_any_hdr:
        body = m_any_hdr.group(1).strip()
        numbered = _split_numbered_items(body)
        if numbered:
            return {
                "any": [_parse_condition(item, strings, depth + 1) for item in numbered]
            }
        semi_parts = [p.strip() for p in re.split(r"\s*;\s*|\n+", body) if p.strip()]
        if len(semi_parts) >= 2:
            cleaned = [
                re.sub(r"^(?:or|and)\s+", "", p, flags=re.IGNORECASE).strip()
                for p in semi_parts
            ]
            return {
                "any": [_parse_condition(item, strings, depth + 1) for item in cleaned]
            }
        or_nodes = _try_validated_conjunction_split(body, "or", strings, depth)
        if or_nodes:
            return {"any": or_nodes}
        return {"any": [_parse_condition(body, strings, depth + 1)]}

    # 4. Explicit "either <A> or <B>" / "both <A> and <B>"
    if re.match(r"^either\s+", s, flags=re.IGNORECASE):
        inner = re.sub(r"^either\s+", "", s, flags=re.IGNORECASE).strip()
        or_nodes = _try_validated_conjunction_split(inner, "or", strings, depth)
        if or_nodes:
            return {"any": or_nodes}

    if re.match(r"^both\s+", s, flags=re.IGNORECASE):
        inner = re.sub(r"^both\s+", "", s, flags=re.IGNORECASE).strip()
        and_nodes = _try_validated_conjunction_split(inner, "and", strings, depth)
        if and_nodes:
            return {"all": and_nodes}

    # 5. Negation prefix ("it is not the case that <X>")
    m_not = re.match(
        r"^(?:it\s+is\s+not\s+the\s+case\s+that|it's\s+not\s+the\s+case\s+that|it\s+is\s+not\s+true\s+that|it\s+is\s+false\s+that|not\s*:)\s+(.+)$",
        s,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_not:
        neg_body = m_not.group(1).strip()
        wraps_explicit_group = bool(
            re.match(
                r"^(?:\(|both\b|either\b|all\s+of\b|any\b|(?:two|three|four|five|\d+)\s+things\b)",
                neg_body,
                flags=re.IGNORECASE,
            )
        )
        if not wraps_explicit_group and re.search(
            r"[,;]\s*(?:and|or)\b", s, flags=re.IGNORECASE
        ):
            # Let punctuated outer ', or' / ', and' split run first so
            # "it is not the case that A, and B" parses as all(not(A), B)
            or_outer = _try_validated_conjunction_split(
                s, "or", strings, depth, require_punctuation=True
            )
            if or_outer:
                return {"any": or_outer}
            and_outer = _try_validated_conjunction_split(
                s, "and", strings, depth, require_punctuation=True
            )
            if and_outer:
                return {"all": and_outer}
        return {"not": _parse_condition(neg_body, strings, depth + 1)}

    # 6. Numbered list without header
    numbered_plain = _split_numbered_items(s)
    if numbered_plain:
        # Determine connector ("or" vs default "and")
        if re.search(r"\)\s*[^()]+,\s*or\s*\(\d+\)", s, flags=re.IGNORECASE):
            return {
                "any": [
                    _parse_condition(item, strings, depth + 1)
                    for item in numbered_plain
                ]
            }
        return {
            "all": [
                _parse_condition(item, strings, depth + 1) for item in numbered_plain
            ]
        }

    # 7. Validated prose splits: punctuated (', or' then ', and') bind looser than unpunctuated ('or' then 'and')
    p_or = _try_validated_conjunction_split(
        s, "or", strings, depth, require_punctuation=True
    )
    if p_or:
        return {"any": p_or}

    p_and = _try_validated_conjunction_split(
        s, "and", strings, depth, require_punctuation=True
    )
    if p_and:
        return {"all": p_and}

    or_split = _try_validated_conjunction_split(s, "or", strings, depth)
    if or_split:
        return {"any": or_split}

    and_split = _try_validated_conjunction_split(s, "and", strings, depth)
    if and_split:
        return {"all": and_split}

    # 8. Atomic leaf condition
    return _parse_atomic_leaf(s, strings)


def parse_rule_deterministic(rule_id: str, text: str) -> dict[str, Any]:
    """Deterministically compile a §1.7 English rule text into {id, when, then, stop}."""
    if type(text) is not str or not text.strip():
        raise DeterministicParseError("Rule text must be a non-empty string")

    masked, strings = _mask_quoted_strings(text.strip())
    without_stop, stop_flag = _extract_stop_and_trim(masked)
    cond_str, outcome_str = _split_condition_and_outcome(without_stop)

    then_block = _parse_outcome(outcome_str, strings)
    when_block = _parse_condition(cond_str, strings, depth=1)

    return {
        "id": rule_id,
        "when": when_block,
        "then": then_block,
        "stop": stop_flag,
    }
