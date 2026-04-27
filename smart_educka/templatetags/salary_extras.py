from django import template

register = template.Library()

MONTHS_FR = {
    '01': 'Janvier',
    '02': 'Fevrier',
    '03': 'Mars',
    '04': 'Avril',
    '05': 'Mai',
    '06': 'Juin',
    '07': 'Juillet',
    '08': 'Aout',
    '09': 'Septembre',
    '10': 'Octobre',
    '11': 'Novembre',
    '12': 'Decembre',
}


@register.filter
def month_label(value):
    raw = (value or '').strip()
    if len(raw) >= 7 and raw[4] == '-':
        month = MONTHS_FR.get(raw[5:7])
        if month:
            return month
    return value
