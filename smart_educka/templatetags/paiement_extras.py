from django import template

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
