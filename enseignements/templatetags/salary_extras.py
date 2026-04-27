from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()

MONTHS_FR = {
    "01": "Janvier",
    "02": "Fevrier",
    "03": "Mars",
    "04": "Avril",
    "05": "Mai",
    "06": "Juin",
    "07": "Juillet",
    "08": "Aout",
    "09": "Septembre",
    "10": "Octobre",
    "11": "Novembre",
    "12": "Decembre",
}


@register.filter
def month_label(value):
    raw = (value or "").strip()
    if len(raw) >= 7 and raw[4] == "-":
        month = MONTHS_FR.get(raw[5:7])
        if month:
            return month
    return value


@register.filter
def cfa(value):
    if value in (None, ""):
        amount = Decimal("0")
    else:
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError):
            return value

    quantized = amount.quantize(Decimal("0.01"))
    if quantized == quantized.to_integral():
        formatted = f"{int(quantized):,}".replace(",", " ")
    else:
        formatted = f"{quantized:,.2f}".replace(",", " ").replace(".", ",")
    return f"{formatted} F CFA"


@register.filter
def money_f(value):
    if value in (None, ""):
        amount = Decimal("0")
    else:
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError):
            return value

    quantized = amount.quantize(Decimal("0.01"))
    if quantized == quantized.to_integral():
        formatted = f"{int(quantized):,}".replace(",", " ")
    else:
        formatted = f"{quantized:,.2f}".replace(",", " ").replace(".", ",")
    return f"{formatted} F"
