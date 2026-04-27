from django.db import models
from django.utils import timezone
from django.conf import settings
from django.core.exceptions import ValidationError
from ecoles.models import Ecole
from classes.models import AnneeScolaire, Niveau
from students.models import Eleve
from classes.models import EcoleAnneeScolaire


class Scolarite(models.Model):
    """
    Barème de scolarité (pack global) : ex "Scolarité Collège 2025-2026"
    """
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="scolarites")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="scolarites")
    niveau = models.ForeignKey(Niveau, on_delete=models.SET_NULL, null=True, blank=True, related_name="scolarites")

    libelle = models.CharField(max_length=120)  # ex: "Scolarité Collège"
    montant_total = models.DecimalField(max_digits=12, decimal_places=0, default=0)

    is_active = models.BooleanField(default=True)
    date_creation = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "libelle", "niveau"],
                name="uniq_scolarite_ecole_annee_lib_niveau"
            )
        ]
        ordering = ["-annee_scolaire__libelle", "libelle"]

    def __str__(self):
        n = f" - {self.niveau.libelle}" if self.niveau else ""
        return f"{self.libelle}{n} ({self.annee_scolaire.libelle})"


def clean(self):
    super().clean()

    if self.ecole_id and self.annee_scolaire_id:
        ok = EcoleAnneeScolaire.objects.filter(
            ecole_id=self.ecole_id,
            annee_scolaire_id=self.annee_scolaire_id
        ).exists()
        if not ok:
            raise ValidationError({
                "annee_scolaire": "L'année scolaire choisie n'est pas activée/associée à cette école."
            })


    def save(self, *args, **kwargs):
        self.full_clean()  # force la validation même via l'admin
        return super().save(*args, **kwargs)


class ModalitePaiement(models.Model):
    """
    Découpage d'une scolarité : Inscription, 1er versement, 2e versement, etc.
    """
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="modalites_paiement")
    scolarite = models.ForeignKey(Scolarite, on_delete=models.CASCADE, related_name="modalites")
    libelle = models.CharField(max_length=80)  # ex: "Inscription"
    ordre = models.PositiveSmallIntegerField(default=1)
    montant = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    date_echeance = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["scolarite", "libelle"],
                name="uniq_modalite_par_scolarite"
            )
        ]
        ordering = ["ordre"]

    def __str__(self):
        return f"{self.scolarite} - {self.libelle} ({self.montant})"


class FraisScolarite(models.Model):
    """
    Attribution d'une scolarité à un élève pour une année donnée.
    (équivalent de ta table FRAIS_SCOLARITE / relation)
    """
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="frais_scolarites")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="frais_scolarites")

    eleve = models.ForeignKey(Eleve, on_delete=models.CASCADE, related_name="frais_scolarites")
    scolarite = models.ForeignKey(Scolarite, on_delete=models.PROTECT, related_name="attributions")

    date_attribution = models.DateTimeField(default=timezone.now)
    actif = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "eleve"],
                name="uniq_frais_par_eleve_par_annee"
            )
        ]
        ordering = ["-date_attribution"]

    def __str__(self):
        return f"{self.eleve} -> {self.scolarite}"


class Paiement(models.Model):
    """
    Encaissement.
    """
    MODE_CHOICES = (
        ("ESPECES", "Espèces"),
        ("MOBILE_MONEY", "Mobile Money"),
        ("VIREMENT", "Virement"),
        ("CHEQUE", "Chèque"),
        ("AUTRE", "Autre"),
    )

    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="paiements")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="paiements")
    eleve = models.ForeignKey(Eleve, on_delete=models.CASCADE, related_name="paiements")
    frais = models.ForeignKey(FraisScolarite, on_delete=models.PROTECT, related_name="paiements")

    date_paiement = models.DateField(auto_now_add=True)
    heure_paiement = models.TimeField(default=timezone.now)
    libelle = models.CharField(max_length=120, blank=True, default="Paiement scolarité")
    mode = models.CharField(max_length=20, choices=MODE_CHOICES, default="ESPECES")

    montant = models.DecimalField(max_digits=12, decimal_places=0)
    utilisateur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["-date_paiement", "-id"]

    def __str__(self):
        return f"{self.eleve} - {self.montant} - {self.date_paiement}"


class PaiementLigne(models.Model):
    """
    Répartition d'un paiement sur une modalité (pour reçu + historique clair).
    """
    paiement = models.ForeignKey(Paiement, on_delete=models.CASCADE, related_name="lignes")
    modalite = models.ForeignKey(ModalitePaiement, on_delete=models.PROTECT, related_name="lignes_paiement")

    montant_affecte = models.DecimalField(max_digits=12, decimal_places=0)

    class Meta:
        ordering = ["modalite__ordre"]

    def __str__(self):
        return f"{self.paiement} -> {self.modalite.libelle}: {self.montant_affecte}"


class MessageAEnvoyer(models.Model):
    STATUT_CHOICES = (
        ("EN_ATTENTE", "En attente"),
        ("ENVOYE", "Envoye"),
        ("ECHEC", "Echec"),
    )

    eleve = models.ForeignKey(Eleve, on_delete=models.CASCADE, related_name="messages_parents")
    date_message = models.DateField(default=timezone.localdate)
    statut_envoi_serveur = models.CharField(max_length=20, choices=STATUT_CHOICES, default="EN_ATTENTE")
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="messages_a_envoyer")
    message_parent = models.TextField()
    nom_et_prenom = models.CharField(max_length=220, blank=True)
    telephone = models.CharField(max_length=30, blank=True)

    class Meta:
        ordering = ["-date_message", "-id"]

    def __str__(self):
        return f"{self.eleve} - {self.date_message}"
