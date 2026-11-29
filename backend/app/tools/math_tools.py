from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app import config

CENT = Decimal("0.01")


def _d(value) -> Decimal:
    # go through str so 0.1 stays 0.1 instead of 0.1000000000000000055...
    return value if isinstance(value, Decimal) else Decimal(str(value))


def money(value) -> Decimal:
    return _d(value).quantize(CENT, rounding=ROUND_HALF_UP)


# Invoice amounts arrive as floats (schemas.py). Compare through these, never with == or -
# directly: Decimal("1069.20") == 1069.2 is False because the float isn't exact.
def money_diff(a, b) -> Decimal:
    return money(a) - money(b)


def same_money(a, b, tolerance=config.ROUNDING_TOLERANCE_INR) -> bool:
    return abs(money_diff(a, b)) <= _d(tolerance)


def line_total(qty, rate) -> Decimal:
    return money(_d(qty) * _d(rate))


def subtotal(line_haul, fuel, other=0) -> Decimal:
    return money(_d(line_haul) + _d(fuel) + _d(other))


def gst(subtotal_amount, rate=config.GST_RATE) -> Decimal:
    return money(_d(subtotal_amount) * _d(rate))


def invoice_total(subtotal_amount, gst_amount) -> Decimal:
    return money(_d(subtotal_amount) + _d(gst_amount))


def fuel_cap(line_haul, pct=config.FUEL_CAP_PCT) -> Decimal:
    return money(_d(line_haul) * _d(pct))


def fuel_excess(fuel, line_haul, pct=config.FUEL_CAP_PCT) -> Decimal:
    return max(money(_d(fuel) - fuel_cap(line_haul, pct)), Decimal("0.00"))


def pct_of(part, whole) -> Decimal | None:
    if _d(whole) == 0:
        return None
    return money(_d(part) / _d(whole) * 100)


def pct_variance(actual, expected) -> Decimal | None:
    if _d(expected) == 0:
        return None
    return money((_d(actual) - _d(expected)) / _d(expected) * 100)


def parse_time(value) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text or text.lower() == "not recorded":
        return None
    for fmt in ("%d-%b-%Y %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"can't read time {value!r}")


def hours_late(due, delivered) -> float | None:
    due, delivered = parse_time(due), parse_time(delivered)
    if due is None or delivered is None:
        return None
    return round((delivered - due).total_seconds() / 3600, 2)


def sla_periods(due, delivered, hours=config.SLA_PERIOD_HOURS) -> int | None:
    # every *started* period counts, so 24h20m late is 2 periods, not 1.
    # done on the exact timedelta: rounding hours first would lose a period at 24h + a few seconds
    due, delivered = parse_time(due), parse_time(delivered)
    if due is None or delivered is None:
        return None
    late = delivered - due
    if late <= timedelta(0):
        return 0
    return -(-late // timedelta(hours=hours))


def sla_credit(line_haul, periods, pct=config.SLA_CREDIT_PCT) -> Decimal:
    return money(_d(line_haul) * _d(pct) * _d(periods))


def impact_with_gst(pretax_amount, rate=config.GST_RATE) -> Decimal:
    return money(_d(pretax_amount) * (1 + _d(rate)))
