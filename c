from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def url_replace(context, **kwargs):
    """
    Remplace ou ajoute des parametres GET dans l'URL courante tout en conservant les autres.
    Usage: {% url_replace request param1='valeur1' param2='valeur2' %}
    """
    request = context.get("request")
    if not request:
        return ""

    params = request.GET.copy()
    for key, value in kwargs.items():
        params[key] = value

    # Si aucun paramètre, retourner vide
    if not params:
        return ""

    return params.urlencode()
