"""Money is integer pence everywhere internally; pounds only at the edges."""

from decimal import Decimal, InvalidOperation


def to_pence(amount) -> int:
    """Parse a pounds value ("100", "99.99", Decimal, int) into integer pence."""
    try:
        d = Decimal(str(amount))
    except InvalidOperation:
        raise ValueError(f"not a monetary amount: {amount!r}") from None
    p = d * 100
    if p != p.to_integral_value():
        raise ValueError(f"sub-penny amount not allowed: {amount!r}")
    return int(p)


def to_pence_lenient(amount) -> int:
    """Like to_pence, but tolerates currency symbols and separators from
    phone automations: '£4.10', '4,10', ' 4.10 GBP '. Assumes pounds."""
    text = str(amount).strip()
    for junk in ("£", "$", "€", "GBP", "gbp", " "):
        text = text.replace(junk, "")
    if "," in text and "." not in text:  # continental decimal comma
        text = text.replace(",", ".")
    else:
        text = text.replace(",", "")
    return to_pence(text)


def fmt_pounds(pence: int) -> str:
    """1050 -> '10.50'; -35 -> '-0.35'."""
    sign = "-" if pence < 0 else ""
    pence = abs(pence)
    return f"{sign}{pence // 100}.{pence % 100:02d}"
