from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
from ecoles.models import Ecole
from classes.models import AnneeScolaire, EcoleAnneeScolaire

def _default_annee_scolaire_label():
    """
    Exemple: si on est en 2026 -> "2025-2026" (année scolaire qui se termine en 2026)
    Règle simple : de septembre à décembre => "année en cours - année+1"
                 de janvier à août => "année-1 - année"
    """
    now = timezone.localdate()
    y = now.year
    if now.month >= 9:
        start = y
        end = y + 1
    else:
        start = y - 1
        end = y
    return f"{start}-{end}"



    # s'assurer qu'elle est active
    if not annee.is_active:
        annee.is_active = True
        annee.save()

    # désactiver les autres
    AnneeScolaire.objects.filter(ecole=instance).exclude(id=annee.id).update(is_active=False)
