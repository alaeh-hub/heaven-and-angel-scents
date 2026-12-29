"""Small shared helpers used across route blueprints.

Centralizing form-value parsing here means every route gets the same
"bad input -> friendly flash message" behavior instead of a raw
ValueError bubbling up into an unhandled 500.
"""
import decimal
import hashlib
import hmac
import os
import re
import secrets
import string
import threading
import time
from datetime import datetime, timedelta, timezone

from flask import current_app, has_app_context, request, session

# Allowed bottle sizes; bulk is not a product but sold by mL at bulk_rate_settings.rate_per_ml.
PRODUCT_UNITS = ("85ML", "50ML", "10ML", "3ML")

# Same list, under the name the bottle-only code reads better with.
BOTTLE_UNITS = PRODUCT_UNITS

# Sale line units: a bottle size or BULK (a '<code>-BULK' label in sales only).
SALE_UNITS = PRODUCT_UNITS + ("BULK",)

# What the Base Cost of Goods page covers — every bottle size.
FORMULA_UNITS = BOTTLE_UNITS

# Every product is a fixed-size bottle (one of BOTTLE_UNITS), priced and
# costed the normal formula-driven way.
PRODUCT_CATEGORIES = ("Bottled",)

# Filename/SKU-safe suffix per unit, used by build_sku() and base_code_from_sku().
_PRODUCT_UNIT_SUFFIXES = {
    "85ML": "85ML",
    "50ML": "50ML",
    "10ML": "10ML",
    "3ML": "3ML",
    "BULK": "BULK",
}

# Base product code: letters, digits, hyphens; must fit products.sku VARCHAR(50) with a suffix.
_BASE_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-]{0,29}$")

# Sale and Refill need a positive price; Freebie is a giveaway always logged at 0 (not a payment method).
SALE_TYPES = ("Sale", "Refill", "Freebie")

# Cash is a register sale; Credit takes product now, owed by buyer_name.
PAYMENT_METHODS = ("Cash", "Credit")

MATERIAL_UNITS = ("Gram", "Milliliter", "Liter", "Gallon", "Piece")

# Batch size units, all converted to mL; a Gallon is 3,200 mL (the jug used), not the US 3,785 mL.
BATCH_VOLUME_UNITS = ("Milliliter", "Liter", "Gallon")

ML_PER_BATCH_UNIT = {
    "Milliliter": decimal.Decimal("1"),
    "Liter": decimal.Decimal("1000"),
    "Gallon": decimal.Decimal("3200"),
}


def compatible_material_units(unit):
    """Which units a material's *usage* can be logged in, given how it's
    stocked (raw_materials.unit) — e.g. a material bought by the Gallon
    still has its per-batch usage logged in whatever of Milliliter/Liter/
    Gallon is most natural (a few mL of fragrance oil out of a gallon jug),
    without the admin converting by hand. The volume trio converts freely
    via ML_PER_BATCH_UNIT; Gram/Piece have nothing to convert with, so only
    their own unit is offered. See bulk_batch_materials.qty_used_unit in
    schema.sql and create_bulk_batch() in routes/admin/.
    """
    if unit in ML_PER_BATCH_UNIT:
        return BATCH_VOLUME_UNITS
    return (unit,)


def convert_material_qty(qty, from_unit, to_unit):
    """Convert `qty` from `from_unit` to `to_unit` — both must be the same
    unit, or both must be one of the volume trio (see
    compatible_material_units). mL is the common base every volume unit
    converts through (ML_PER_BATCH_UNIT); a non-volume unit only ever
    "converts" to itself.
    """
    if from_unit == to_unit:
        return qty
    return qty * ML_PER_BATCH_UNIT[from_unit] / ML_PER_BATCH_UNIT[to_unit]


def bottle_size_ml(unit):
    """Pull the numeric mL size out of a BOTTLE_UNITS string, e.g.
    '85ML' -> Decimal('85'). Used for bulk-batch yield math (how many
    bottles of this size a batch's remaining_ml can still fill) and for
    deducting a batch's remaining_ml when a production run is logged
    against it (see production() in routes/admin/). BULK is not a
    BOTTLE_UNITS value so it never reaches here.
    """
    return decimal.Decimal(unit[:-2])

# Distributors resell down a chain; Resellers sell to end customers (see `partners`).
PARTNER_TYPES = ("Distributor", "Reseller")

# Deliberately permissive: only catches typos in the portal form; HQ verifies by contact.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
_PHONE_RE = re.compile(r"^[0-9+\-().\s]{7,30}$")


class ValidationError(ValueError):
    """Raised by the parse_* helpers on bad user input.

    Callers should catch this specifically, flash str(err), and
    redirect/re-render — messages are always hand-written and safe to
    show directly to the user.
    """


def business_now():
    """Return the current business wall-clock time as a naive datetime.

    MySQL connections use BUSINESS_TIMEZONE_OFFSET for every session, so
    Python-generated business dates must use that same configured offset
    instead of the host machine's local timezone.
    """
    raw_offset = (
        current_app.config.get("BUSINESS_TIMEZONE_OFFSET", "+08:00")
        if has_app_context()
        else os.environ.get("BUSINESS_TIMEZONE_OFFSET", "+08:00")
    )
    try:
        if (not isinstance(raw_offset, str) or len(raw_offset) != 6
                or raw_offset[0] not in ("+", "-") or raw_offset[3] != ":"):
            raise ValueError
        hours = int(raw_offset[1:3])
        minutes = int(raw_offset[4:6])
        if hours > 23 or minutes > 59:
            raise ValueError
        total_minutes = hours * 60 + minutes
        if raw_offset[0] == "-":
            total_minutes = -total_minutes
        business_timezone = timezone(timedelta(minutes=total_minutes))
    except (TypeError, ValueError):
        raise ValueError("BUSINESS_TIMEZONE_OFFSET must use the ±HH:MM format.") from None
    return datetime.now(business_timezone).replace(tzinfo=None)


def business_today():
    """Return today's date using the configured business timezone."""
    return business_now().date()


# The largest number any money or stock column holds safely.
MAX_NUMBER = 99_999_999


def _limit(value, field_label):
    if value > MAX_NUMBER:
        raise ValidationError(f"{field_label} is too large.")
    return value


def parse_positive_int(raw, field_label="Value"):
    """Parse a form value as a strictly positive integer (>= 1)."""
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ValidationError(f"{field_label} must be a whole number.") from None
    if value <= 0:
        raise ValidationError(f"{field_label} must be greater than zero.")
    return _limit(value, field_label)


def parse_non_negative_int(raw, field_label="Value"):
    """Parse a form value as an integer >= 0."""
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ValidationError(f"{field_label} must be a whole number.") from None
    if value < 0:
        raise ValidationError(f"{field_label} can't be negative.")
    return _limit(value, field_label)


def parse_non_negative_decimal(raw, field_label="Value"):
    """Parse a form value as a non-negative price/decimal.

    Returns a decimal.Decimal, not a float — money shouldn't round-trip
    through binary floating point on its way from a form field into a
    DECIMAL database column (a plain `float(str(raw))` can turn e.g.
    "19.99" into something that no longer prints back as exactly
    "19.99" once summed with other values).

    Explicitly rejects NaN/Infinity via is_finite() rather than relying
    on the < 0 check below to catch them: neither NaN nor Infinity is
    ever "< 0", so a value of "nan" or "inf" would otherwise sail
    straight through as a seemingly valid, non-negative price — and
    unlike float, comparing a Decimal NaN with < raises
    decimal.InvalidOperation, which would surface as a raw 500 instead
    of the friendly ValidationError every other bad input gets here.
    """
    try:
        value = decimal.Decimal(str(raw).strip())
    except (TypeError, ValueError, decimal.InvalidOperation):
        raise ValidationError(f"{field_label} must be a valid number.") from None
    if not value.is_finite():
        raise ValidationError(f"{field_label} must be a valid number.")
    if value < 0:
        raise ValidationError(f"{field_label} can't be negative.")
    return _limit(value, field_label)


def parse_positive_decimal(raw, field_label="Value"):
    """Parse a form value as a strictly positive (> 0) decimal.Decimal.

    See parse_non_negative_decimal() above for why this returns Decimal
    and explicitly rejects NaN/Infinity rather than just checking <= 0.
    """
    try:
        value = decimal.Decimal(str(raw).strip())
    except (TypeError, ValueError, decimal.InvalidOperation):
        raise ValidationError(f"{field_label} must be a valid number.") from None
    if not value.is_finite():
        raise ValidationError(f"{field_label} must be a valid number.")
    if value <= 0:
        raise ValidationError(f"{field_label} must be greater than zero.")
    return _limit(value, field_label)


def parse_base_code(raw, field_label="Product code"):
    """Validate the admin-entered base product code (e.g. 'A1').

    This is NOT the final SKU — see build_sku() below, which combines
    this with a unit to make the real primary-key SKU stored in
    `products`. Kept separate so the same base code can be reused for
    multiple sizes of the same product without the admin having to
    invent a unique code by hand for each one.
    """
    code = str(raw or "").strip().upper()
    if not code:
        raise ValidationError(f"{field_label} is required.")
    if not _BASE_CODE_RE.match(code):
        raise ValidationError(
            f"{field_label} can only contain letters, numbers, and hyphens (max 30 characters)."
        )
    return code


def base_code_from_sku(sku, unit):
    """Reverse of build_sku(): strip the unit's suffix off a stored SKU
    to recover its base code ('A1-85ML' + '85ML' -> 'A1'). Used for CSV
    export and for counting SKUs by base code (A1-85ML, A1-50ML and
    A1-BULK are one product). Returns the SKU unchanged if it doesn't
    end with the expected suffix (legacy data), rather than raising.
    """
    suffix = _PRODUCT_UNIT_SUFFIXES.get(unit)
    tail = f"-{suffix}" if suffix else None
    if tail and sku.endswith(tail):
        return sku[: -len(tail)]
    return sku


def build_sku(base_code, unit):
    """Combine a validated base product code with a unit into the actual
    SKU stored in `products.sku`. E.g. build_sku('A1', '85ML') -> 'A1-85ML'.

    Two sizes of the same product share the same base_code but produce
    different SKUs (different suffixes), so they land as two separate
    rows — each with its own price and stock — without the admin ever
    having to type 'A1-85ML' / 'A1-15ML' by hand.
    """
    suffix = _PRODUCT_UNIT_SUFFIXES.get(unit)
    if suffix is None:
        raise ValidationError("Select a valid unit.")
    return f"{base_code}-{suffix}"


def parse_optional_id(raw, field_label="Value"):
    """Parse an optional foreign-key id from a form <select> (e.g. a
    'No supplier' blank option). Returns None for an empty value, or a
    positive int. Unlike parse_positive_int, blank is valid here — the
    field itself is optional; callers are still responsible for
    confirming the id actually exists before using it.
    """
    raw = str(raw or "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError(f"{field_label} is invalid.") from None
    if value <= 0:
        raise ValidationError(f"{field_label} is invalid.")
    return value


def parse_required_text(raw, field_label="Value", max_length=None):
    """Parse a plain required text field — strips whitespace, rejects
    blank, optionally caps length. Used for the partner-portal inquiry
    form fields (contact person, phone, email, company/name) now that
    they're all required rather than optional — see routes/portal.py.
    """
    value = str(raw or "").strip()
    if not value:
        raise ValidationError(f"{field_label} is required.")
    # Line breaks / control characters would break mail headers built from this.
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValidationError(f"{field_label} can't contain line breaks or control characters.")
    if max_length and len(value) > max_length:
        raise ValidationError(
            f"{field_label} must be under {max_length} characters.")
    return value


def parse_optional_text(raw, field_label="Value", max_length=None):
    """Like parse_required_text, but blank is valid — returns None
    instead of raising. Used for optional free-text fields such as
    Record Sale's customer name/address, where most cash sales don't
    bother naming a customer at all.
    """
    value = clean_text(str(raw or "")).strip()
    if not value:
        return None
    if max_length and len(value) > max_length:
        raise ValidationError(
            f"{field_label} must be under {max_length} characters.")
    return value


# Control characters Excel cannot store (tab and line breaks are fine).
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(value):
    """`value` without hidden control characters; anything that isn't text is returned as is."""
    return _CONTROL_CHARS_RE.sub("", value) if isinstance(value, str) else value


def parse_email(raw, field_label="Email"):
    """Validate an optional email address."""
    value = str(raw or "").strip()
    if not value:
        raise ValidationError(f"{field_label} is required.")
    if len(value) > 120 or not _EMAIL_RE.match(value) or clean_text(value) != value:
        raise ValidationError(
            f"{field_label} doesn't look like a valid email address.")
    return value


def parse_phone(raw, field_label="Phone number"):
    """Validate an optional phone number."""
    value = str(raw or "").strip()
    if not value:
        raise ValidationError(f"{field_label} is required.")
    digit_count = sum(ch.isdigit() for ch in value)
    if len(value) > 30 or digit_count < 7 or not _PHONE_RE.match(value):
        raise ValidationError(
            f"{field_label} doesn't look like a valid phone number (digits, spaces, +, -, and () only)."
        )
    return value


def parse_past_date(raw, field_label="Date"):
    """Parse an optional 'YYYY-MM-DD' date from a <input type="date">
    field — used to backdate a record (Record Sale, Add Material, Add
    Supplier) to when it actually happened instead of when it was typed
    in. Blank defaults to today, matching the old behavior of just
    stamping "now". Combined with the current time-of-day rather than
    midnight, so multiple records backdated to the same past date still
    sort by entry order. Future dates are rejected — this is only ever
    for logging something that already happened.
    """
    raw = str(raw or "").strip()
    now = business_now()
    today = now.date()
    if not raw:
        picked = today
    else:
        try:
            picked = datetime.strptime(raw, "%Y-%m-%d").date()
        except ValueError:
            raise ValidationError(f"{field_label} isn't a valid date.") from None
        if picked > today:
            raise ValidationError(f"{field_label} can't be in the future.")
    return datetime.combine(picked, now.time())


# Product avatar fallback: a generated initials avatar when a product has no photo.


def product_avatar(name):
    """Build the fallback avatar for a product with no photo: just the
    initials to display — color comes from the shared
    .product-thumb-avatar CSS class (accent-soft/accent-ink, same as
    every other generated avatar in the app), not from here.

    Returns {"initials"}, ready to drop into the product_thumb() Jinja
    macro.
    """
    clean = re.sub(r"\s+", " ", str(name or "").strip())
    words = clean.split(" ") if clean else []
    if len(words) >= 2:
        initials = (words[0][0] + words[1][0]).upper()
    elif words:
        initials = words[0][:2].upper()
    else:
        initials = "?"
    return {"initials": initials}


def percent_change(current, previous):
    """Percent change from `previous` to `current`, rounded to one
    decimal — the figure behind a dashboard stat's trend arrow (see the
    trend() Jinja macro). Returns None when there's no baseline to
    compare against (previous period was zero), since "up from nothing"
    has no meaningful percentage.
    """
    if not previous:
        return None
    return round(float((current - previous) / previous * 100), 1)


def compact_peso(value):
    """Short peso amount for tight spots (the phone top bar chip):
    ₱850, ₱4.03k, ₱12.4k, ₱10k, ₱1.25M. Under ten of a unit it keeps two decimals, so
    ₱4,030 reads ₱4.03k rather than rounding away to ₱4k."""
    amount = float(value or 0)
    for limit, suffix in ((1_000_000, "M"), (1_000, "k")):
        if abs(amount) >= limit:
            scaled = amount / limit
            text = f"{scaled:,.2f}" if abs(scaled) < 10 else f"{scaled:,.1f}"
            return "₱" + text.rstrip("0").rstrip(".") + suffix
    return f"₱{amount:,.0f}"


def generate_temp_password(length=12):
    """Generate a random temporary password for admin-triggered resets."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


# Single-use form tokens: issue on GET (hidden "form_token"), consume first in POST to stop double submits.
def is_duplicate_error(exc):
    """True for a MySQL duplicate-key error (1062), so a route can say "already
    exists" only when that's really the problem and not for any failure."""
    return getattr(exc, "errno", None) == 1062


_used_tokens = {}
_used_tokens_lock = threading.Lock()


def issue_form_token(key):
    """Generate a fresh single-use token for the form named `key`, stash
    it in the session, and return it to embed as a hidden field.
    """
    # Reuse an unconsumed token so other tabs re-rendering the page do not invalidate it.
    skey = f"_form_token:{key}"
    token = session.get(skey)
    if not token:
        token = secrets.token_urlsafe(16)
        session[skey] = token
    return token


def consume_form_token(key):
    """Check the submitted form's token against the one issue_form_token()
    stashed in the session, and remove it from the session either way —
    so a given token can only ever be accepted once, whether it matched
    or not. Every route calling this must re-render the form (and
    therefore call issue_form_token() again) on every exit path, success
    or failure, so the next attempt always carries a fresh token.
    """
    expected = session.pop(f"_form_token:{key}", None)
    submitted = request.form.get("form_token", "")
    if not expected or not submitted:
        return False
    if not hmac.compare_digest(expected, submitted):
        return False
    # Session cookies are client-side, so used tokens are also remembered server-side (one worker).
    now = time.time()
    with _used_tokens_lock:
        for t in [t for t, exp in _used_tokens.items() if exp < now]:
            del _used_tokens[t]
        if submitted in _used_tokens:
            return False
        _used_tokens[submitted] = now + 3600
    return True


# Receipt codes HAS-<sale_id>-<HMAC signature>: stateless to verify, unforgeable without SECRET_KEY, typeable by hand.
_RECEIPT_CODE_PREFIX = "HAS"
_RECEIPT_CODE_SALT = b"sale-receipt-v1"  # bump if the code format ever changes


def make_receipt_code(sale_id):
    """Build the signed verification code for a given sale_id. Always
    returns the same code for the same sale_id (and the same
    SECRET_KEY) — this never touches the database or generates anything
    random, so it's safe to call as many times as needed (once when the
    receipt PDF is built, again later whenever that receipt is
    verified) without anything to keep in sync.
    """
    secret = current_app.config["SECRET_KEY"].encode("utf-8")
    signature = hmac.new(
        secret, _RECEIPT_CODE_SALT +
        str(sale_id).encode("utf-8"), hashlib.sha256
    ).hexdigest()[:10].upper()
    return f"{_RECEIPT_CODE_PREFIX}-{sale_id:06d}-{signature}"


def parse_receipt_code(raw):
    """Return the sale_id a receipt code points to if it's validly
    signed, or None otherwise. Never raises — garbled input, a QR from
    an unrelated app, or a hand-typed guess all just fail to verify
    rather than blowing up the caller.
    """
    if not raw:
        return None
    raw = raw.strip().upper()
    parts = raw.split("-")
    if len(parts) != 3 or parts[0] != _RECEIPT_CODE_PREFIX:
        return None
    try:
        sale_id = int(parts[1])
    except ValueError:
        return None
    if sale_id <= 0:
        return None
    expected = make_receipt_code(sale_id)
    if not hmac.compare_digest(expected, raw):
        return None
    return sale_id


HQ_STORED_NAME, HQ_SHOWN_NAME = "HQ Main Warehouse", "Main Warehouse"


def place_name(value):
    """The head office reads 'Main Warehouse' everywhere people look; the database keeps 'HQ Main Warehouse'."""
    return value.replace(HQ_STORED_NAME, HQ_SHOWN_NAME) if isinstance(value, str) else value


def unit_label(unit):
    """How a unit reads on screen: the bulk unit is plain mL."""
    return "mL" if unit == "BULK" else unit


def qty_with_ml(bottles, ml):
    """A quantity that may mix bottles and mL, never added into one number."""
    bottles, ml = int(bottles or 0), int(ml or 0)
    if not ml:
        return str(bottles)
    return f"{bottles} + {ml:,} mL" if bottles else f"{ml:,} mL"


def sku_key(sku):
    """Sort key for product codes: A1, A2 ... A10, then H1."""
    code = (sku or "").split("-")[0]
    return (code[:1], int(code[1:]) if code[1:].isdigit() else 0, sku or "")
