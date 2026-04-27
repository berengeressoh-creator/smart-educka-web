from django.db.models import Sum
from .models import ModalitePaiement, PaiementLigne


def repartir_paiement_sur_modalites(paiement):
    """
    Répartit paiement.montant sur les modalités de la scolarité associée (Inscription puis versements).
    Crée PaiementLigne pour le reçu.
    """
    frais = paiement.frais
    scolarite = frais.scolarite

    # Total déjà affecté par modalité AVANT ce paiement
    # On calcule total payé par modalité (toutes lignes des paiements précédents)
    deja_par_modalite = {}
    lignes = PaiementLigne.objects.filter(
        paiement__frais=frais
    ).values("modalite_id").annotate(total=Sum("montant_affecte"))
    for row in lignes:
        deja_par_modalite[row["modalite_id"]] = row["total"] or 0

    montant_restant_a_affecter = paiement.montant

    # On repartit dans l'ordre
    modalites = ModalitePaiement.objects.filter(scolarite=scolarite).order_by("ordre")

    created = []
    for m in modalites:
        deja = deja_par_modalite.get(m.id, 0)
        restant_sur_modalite = m.montant - deja
        if restant_sur_modalite <= 0:
            continue

        a_prendre = min(restant_sur_modalite, montant_restant_a_affecter)
        if a_prendre > 0:
            created.append(PaiementLigne(
                paiement=paiement,
                modalite=m,
                montant_affecte=a_prendre
            ))
            montant_restant_a_affecter -= a_prendre

        if montant_restant_a_affecter <= 0:
            break

    # Si paiement dépasse le total des modalités, on peut soit refuser, soit mettre en "avance"
    # Ici : on refuse implicitement en n’affectant que ce qui est dû.
    # Tu peux gérer une modalité spéciale "Avance" si tu veux.
    PaiementLigne.objects.bulk_create(created)
    return montant_restant_a_affecter
