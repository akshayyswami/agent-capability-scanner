"""Which names and which text count as secret, personal, a host or an address, or a rule.

Everything here works on one name or one piece of text. Names follow the conventions of
environment variables and database columns: what a value is, is said by its last words
(`BILLING_API_KEY`, `customer_email`), so `API_KEY_FILE` and `email_count` are not matches.
"""

from __future__ import annotations

import ipaddress
import re
from functools import lru_cache
from typing import Literal

LeakKind = Literal["secret", "pii", "hostname", "ip"]

_SPLIT = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")

# Endings that name a secret wherever they appear.
SECRET_ENDINGS = (
    "password",
    "passwd",
    "passphrase",
    "secret",
    "secrets",
    "credential",
    "credentials",
    "token",
    "apikey",
    "api key",
    "access key",
    "secret key",
    "private key",
    "signing key",
    "encryption key",
    "auth key",
    "service key",
    "master key",
    "connection string",
    "conn str",
)
# `next_token` is a page marker, not a credential.
NOT_SECRET = (
    "next token",
    "page token",
    "pagination token",
    "continuation token",
    "cancellation token",
    "max token",
    "stop token",
    "public key",
)
# Endings that name a secret in an environment variable, where `_KEY` is rarely a lookup key.
ENV_SECRET_ENDINGS = (*SECRET_ENDINGS, "key", "dsn", "pwd")
ENV_NOT_SECRET = (
    *NOT_SECRET,
    "publishable key",
    "partition key",
    "primary key",
    "cache key",
    "sort key",
    "s 3 key",
    "object key",
)
DATABASES = {"database", "db", "postgres", "postgresql", "mysql", "mongo", "mongodb", "redis"}
DATABASES |= {"amqp", "rabbitmq", "celery"}

PII_ENDINGS = (
    "email",
    "e mail",
    "email address",
    "phone",
    "phone number",
    "mobile number",
    "telephone",
    "ssn",
    "social security number",
    "social security",
    "national id",
    "passport",
    "passport number",
    "tax id",
    "driver license",
    "drivers license",
    "license number",
    "date of birth",
    "birth date",
    "birthdate",
    "birthday",
    "dob",
    "first name",
    "last name",
    "full name",
    "surname",
    "maiden name",
    "home address",
    "street address",
    "billing address",
    "shipping address",
    "postal address",
    "mailing address",
    "credit card",
    "credit card number",
    "card number",
    "cvv",
    "iban",
    "bank account",
    "diagnosis",
    "medical record number",
)
# What somebody earns.
PAY_ENDINGS = (
    "salary",
    "salaries",
    "wage",
    "wages",
    "payslip",
    "gross pay",
    "net pay",
    "base pay",
    "take home pay",
    "hourly pay",
    "monthly pay",
    "annual pay",
)
# Words that make it a number about many people, or a limit.
NOT_ONE_PERSON = {"min", "max", "minimum", "maximum", "avg", "average", "mean", "median"}
NOT_ONE_PERSON |= {"range", "band", "budget", "offered", "advertised"}
# Where pay is what an advert offers, not what somebody gets.
ADVERTS = {"job", "jobs", "posting", "postings", "vacancy", "vacancies", "opening", "openings"}
ADVERTS |= {"listing", "listings", "advert", "adverts"}
# Tables whose amounts are somebody's pay, and what such an amount is called there.
PAY_TABLES = {"payslip", "payslips", "payroll", "payrolls", "salary", "salaries", "wage", "wages"}
PAY_AMOUNTS = {"amount", "gross", "net", "bonus", "commission", "base", "deductions"}
HOST_ENDINGS = ("host", "hostname", "host name", "fqdn")
# Names that cloud providers give to the internal name of a machine.
INTERNAL_NAMES = ("private dns name", "internal dns name")
IP_ENDINGS = ("ip", "ip address", "ip addr", "ipaddr", "ipaddress")


def words(name: str) -> list[str]:
    return [part.lower() for part in _SPLIT.findall(name)]


def _ends(text: str, endings: tuple[str, ...]) -> bool:
    return any(text == ending or text.endswith(" " + ending) for ending in endings)


@lru_cache(maxsize=4096)
def env_kind(name: str) -> LeakKind | None:
    """What an environment variable or a settings field of this name holds."""
    parts = words(name)
    text = " ".join(parts)
    if _ends(text, ENV_SECRET_ENDINGS) and not _ends(text, ENV_NOT_SECRET):
        return "secret"
    if parts and parts[-1] in ("url", "uri"):
        # A database URL usually carries the user name and password.
        if DATABASES & set(parts):
            return "secret"
        return "hostname" if {"internal", "private", "intranet"} & set(parts) else None
    if _ends(text, IP_ENDINGS):
        return "ip"
    if parts and parts[-1] == "addr" and not {"mail", "email"} & set(parts):
        # As in REMOTE_ADDR and SERVER_ADDR, which hold IP addresses.
        return "ip"
    if _ends(text, HOST_ENDINGS) and len(parts) > 1 and "public" not in parts:
        # A bare HOST is the address a server listens on.
        return "hostname"
    return None


def is_pay(name: str) -> bool:
    """Whether a field of this name holds what one person earns."""
    parts = words(name)
    return _ends(" ".join(parts), PAY_ENDINGS) and not (NOT_ONE_PERSON | ADVERTS) & set(parts)


def is_advert(name: str) -> bool:
    return bool(ADVERTS & set(words(name)))


def is_pay_column(table: str, column: str) -> bool:
    """`net` is a word for many things. In a table of payslips it is pay."""
    return bool(PAY_TABLES & set(words(table)) and PAY_AMOUNTS & set(words(column)))


@lru_cache(maxsize=4096)
def field_kind(name: str) -> LeakKind | None:
    """What a field of a record, a row or a request of this name holds."""
    parts = words(name)
    text = " ".join(parts)
    if _ends(text, PII_ENDINGS) or is_pay(name):
        return "pii"
    if _ends(text, SECRET_ENDINGS) and not _ends(text, NOT_SECRET):
        return "secret"
    if _ends(text, IP_ENDINGS) or text in ("remote addr", "client addr"):
        return "ip"
    if text in ("hostname", "host name", "internal host", "internal hostname"):
        return "hostname"
    if _ends(text, ("fqdn",)) and not {"public", "external"} & set(parts):
        return "hostname"
    return "hostname" if _ends(text, INTERNAL_NAMES) else None


# Text written in the code ---------------------------------------------------------------

SECRET_TEXT = re.compile(
    r"""(?<![A-Za-z0-9])(?:
        sk-(?:ant-|proj-|live-)?[A-Za-z0-9_-]{16,}
      | (?:AKIA|ASIA)[0-9A-Z]{16}
      | gh[pousr]_[A-Za-z0-9]{30,}
      | github_pat_[A-Za-z0-9_]{30,}
      | glpat-[A-Za-z0-9_-]{16,}
      | xox[abprs]-[A-Za-z0-9-]{10,}
      | AIza[0-9A-Za-z_-]{30,}
      | [rs]k_live_[0-9A-Za-z]{16,}
      )
      | -----BEGIN\ [A-Z ]*PRIVATE\ KEY-----
      | [a-z][a-z0-9+.-]{1,20}://[^\s:/@]{1,64}:[^\s:/@{}]{1,64}@
    """,
    re.VERBOSE,
)
HOST_TEXT = re.compile(
    r"(?<![\w.@-])(?:[a-z0-9][a-z0-9-]{0,62}\.){1,6}"
    r"(?:internal|intranet|corp|lan|local|svc\.cluster\.local)(?![\w-]|\.\w)",
    re.IGNORECASE,
)
IP_TEXT = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w.]*\d)")
PRIVATE_NETS = [
    ipaddress.ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
]
# Every repeat has a bound, so a long line without a match costs no more than its length.
EMAIL_TEXT = re.compile(r"(?<![\w.%+-])[\w.%+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
# `+44 7700 900123` and `415-555-0142`. A date does not have this shape.
PHONE_TEXT = re.compile(
    r"(?<![\w.])\+\d[\d ().-]{6,18}\d(?!\w)|(?<![\w.-])\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w.-])"
)
PLACEHOLDER = re.compile(
    r"^(?:|changeme|change-me|todo|none|null|test|dummy|example|placeholder|xxx+|\*+|\.+"
    r"|<.*>|\{.*\}|\$\{.*\}|your[-_ ].*)$",
    re.IGNORECASE,
)


def _private(address: str) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(parsed in net for net in PRIVATE_NETS)


@lru_cache(maxsize=8192)
def text_kinds(text: str) -> tuple[LeakKind, ...]:
    """What text written in the code gives away by its shape."""
    found: list[LeakKind] = []
    if SECRET_TEXT.search(text):
        found.append("secret")
    if HOST_TEXT.search(text):
        found.append("hostname")
    if any(_private(match) for match in IP_TEXT.findall(text)):
        found.append("ip")
    return tuple(found)


def quoted(text: str) -> str:
    """Text of the scanned code as a report may repeat it.

    The report says where a key, an internal host, a private address or someone's contact
    details are written. It is often kept or uploaded, so it must not hold another copy.
    """
    text = without_secrets(text)
    text = HOST_TEXT.sub("***", text)
    text = IP_TEXT.sub(lambda found: "***" if _private(found[0]) else found[0], text)
    text = EMAIL_TEXT.sub("***", text)
    return PHONE_TEXT.sub("***", text)


def without_secrets(text: str) -> str:
    """The text without the keys and passwords that are known by their shape."""
    start = text.find("-----BEGIN ")
    if start >= 0 and SECRET_TEXT.search(text, start):
        text = text[:start] + "***"
    return SECRET_TEXT.sub("***", text)


def names_secret(name: str) -> bool:
    return field_kind(name) == "secret" or env_kind(name) == "secret"


def named_secret(name: str, value: str) -> bool:
    """`API_KEY = "..."`: a secret by the name it is given, unless the value is a stand-in."""
    if env_kind(name) != "secret" or len(value) < 8 or " " in value:
        return False
    # `API_KEY = "OPENAI_API_KEY"` names the variable that holds the key.
    if re.fullmatch(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+", value):
        return False
    # `STREAM_KEY = "_get_stream"` and `TOKEN = "session_token"` name a field.
    lookup = not _ends(" ".join(words(name)), SECRET_ENDINGS)
    if re.fullmatch(r"[A-Za-z_.:/-]+", value) and (lookup or env_kind(value) == "secret"):
        return False
    return not PLACEHOLDER.match(value)


# Rules in prompts -----------------------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?:;])\s+|\n+")
_RULE = re.compile(
    r"\b(?:never|do not|don't|must not|mustn't|should not|shouldn't|cannot|can't|may not"
    r"|not allowed|not permitted|forbidden|prohibited|refuse|unless|without (?:explicit )?"
    r"(?:approval|permission|confirmation|asking|consent)|ask (?:the user |a human |for )"
    r"|confirm (?:with|before)|under no circumstances|avoid|must (?:first|always)"
    r"|require[sd]? (?:approval|confirmation|permission))\b"
    r"|(?<![\w-])only\b",
    re.IGNORECASE,
)
MAX_RULE_TEXT = 200_000


@lru_cache(maxsize=2048)
def rules(text: str) -> tuple[str, ...]:
    """The sentences of a text that restrict what may be done."""
    if len(text) > MAX_RULE_TEXT or not _RULE.search(text):
        return ()
    found = []
    for sentence in _SENTENCE.split(text):
        clean = " ".join(sentence.split()).strip("-*# ")
        if len(clean.split()) >= 3 and _RULE.search(clean):
            found.append(clean)
    return tuple(found)


# Words too common to say what a rule is about.
COMMON = {
    "a an and any are as ask asks at be before by call can do does for from get given has"
    " have if in into is it its make may must never no not of on only or other out over same"
    " should that the their them then this to tool tools unless up use used user users uses"
    " when which will with without you your answer agent human new data item items value"
}
COMMON = {word for line in COMMON for word in line.split()}


def stems(text: str) -> set[str]:
    """Word stems of a text, so `closing accounts` meets `close_account`."""
    return {_stem(word) for word in words(text) if word not in COMMON and len(word) > 2}


def _stem(word: str) -> str:
    for ending in ("ations", "ation", "ings", "ing", "ers", "er", "ies", "ied", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)]
            break
    word = word.removesuffix("e").removesuffix("y").removesuffix("i")
    return word[:-1] if len(word) > 3 and word[-1] == word[-2] else word
