from django import template
from decimal import Decimal, InvalidOperation

register = template.Library()


@register.simple_tag(takes_context=True)
def url_replace(context, **kwargs):
    """
    Remplace ou ajoute des parametres GET dans l'URL courante tout en conservant les autres.
    Usage: {% url_replace request view='points' %}
    """
    request = context.get("request")
    if not request:
        return ""

    params = request.GET.copy()
    for key, value in kwargs.items():
        params[key] = value

    if not params:
        return ""

    return params.urlencode()


@register.filter
def cfa(value):
    try:
        amount = int(Decimal(value or 0))
    except (InvalidOperation, TypeError, ValueError):
        amount = 0
    return f"{amount:,}".replace(",", " ") + " F CFA"


@register.filter
def pct(value):
    try:
        number = Decimal(value or 0)
    except (InvalidOperation, TypeError, ValueError):
        number = Decimal("0")
    text = f"{number:.2f}".replace(".", ",")
    return f"{text} %"
