from django.db import models
from django.utils import timezone
from ecoles.models import Ecole
from classes.models import Classe


import re
import unicodedata

from django.contrib.auth.models import User


class Eleve(models.Model):
    SEXE_CHOICES = (
        ("M", "Masculin"),
        ("F", "Féminin"),
    )

    STATUT_CHOICES = (
        ("AFFECTE", "Affecté(e)"),
        ("NON_AFFECTE", "Non affecté(e)"),
        ("PRISE_CHARGE_A", "Prise en charge A"),
        ("PRISE_CHARGE_NA", "Prise en charge N A"),
    )

    REGIME_CHOICES = (
        ("BOURSIER", "Boursier"),
        ("DEMI_BOURSIER", "Demi boursier"),
        ("NON_BOURSIER", "Non boursier"),
    )

    QUALITE_CHOICES = (
        ("REDOUBLANT", "Redoublant"),
        ("NON_REDOUBLANT", "Non redoublant"),
    )

    # 🔗 Lien école / classe
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE)
    classe = models.ForeignKey(Classe, on_delete=models.SET_NULL, null=True, blank=True)
    photo = models.ImageField(upload_to='eleve_photos/', blank=True, null=True)

    # 🧍 Élève
    matricule = models.CharField(max_length=30, unique=True)
    nom = models.CharField(max_length=50)
    prenoms = models.CharField(max_length=100)
    sexe = models.CharField(max_length=1, choices=SEXE_CHOICES)
    date_naissance = models.DateField(null=True, blank=True)
    lieu_naissance = models.CharField(max_length=100, null=True, blank=True)

    telephone1 = models.CharField(max_length=20, null=True, blank=True)
    email = models.EmailField(null=True, blank=True)
    domicile_eleve = models.CharField(max_length=150, null=True, blank=True)

    statut = models.CharField(max_length=30, choices=STATUT_CHOICES, null=True, blank=True)
    niveau = models.CharField(max_length=50, null=True, blank=True)
    qualite = models.CharField(max_length=30, choices=QUALITE_CHOICES, null=True, blank=True)
    regime = models.CharField(max_length=30, choices=REGIME_CHOICES, null=True, blank=True)

    nationalite = models.CharField(max_length=50, null=True, blank=True)
    localite = models.CharField(max_length=100, null=True, blank=True)
    lv2 = models.CharField(max_length=50, null=True, blank=True)

    montant_scolarite = models.DecimalField(max_digits=10, decimal_places=0, default=0)
    photo = models.ImageField(upload_to="eleves/photos/", null=True, blank=True)

    # 👨 Parents
    nom_pere = models.CharField(max_length=100, null=True, blank=True)
    telephone_pere = models.CharField(max_length=20, null=True, blank=True)
    domicile_pere = models.CharField(max_length=150, null=True, blank=True)
    origine_pere = models.CharField(max_length=100, null=True, blank=True)

    nom_mere = models.CharField(max_length=100, null=True, blank=True)
    telephone_mere = models.CharField(max_length=20, null=True, blank=True)
    domicile_mere = models.CharField(max_length=150, null=True, blank=True)
    origine_mere = models.CharField(max_length=100, null=True, blank=True)

    # 🧑‍💼 Responsable scolarité
    nom_responsable = models.CharField(max_length=150, null=True, blank=True)
    telephone_responsable1 = models.CharField(max_length=20, null=True, blank=True)
    telephone_responsable2 = models.CharField(max_length=20, null=True, blank=True)
    lien_parental_responsable = models.CharField(max_length=50, null=True, blank=True)

    # ⚖️ Représentant légal
    nom_representant = models.CharField(max_length=150, null=True, blank=True)
    telephone_representant = models.CharField(max_length=20, null=True, blank=True)
    lien_parental_representant = models.CharField(max_length=50, null=True, blank=True)
    domicile_representant = models.CharField(max_length=150, null=True, blank=True)

    # 🕒
    date_creation = models.DateTimeField(default=timezone.now)
    date_modification = models.DateTimeField(auto_now=True)
    identifiant_unique_eleve = models.CharField(max_length=80, unique=True, null=True, blank=True)
    mot_de_passe_parent = models.CharField(max_length=128, blank=True, default="")
    parent_user = models.OneToOneField(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="parent_access_student",
    )

    class Meta:
        ordering = ["nom", "prenoms"]

    def __str__(self):
        return f"{self.matricule} - {self.nom} {self.prenoms}"

    @staticmethod
    def _compact_school_code(value: str) -> str:
        normalized = unicodedata.normalize("NFKD", value or "")
        compact = re.sub(r"[^A-Za-z0-9]+", "", normalized.upper())
        return compact[:10]

    def build_identifiant_unique_eleve(self) -> str:
        school_code = self._compact_school_code(getattr(self.ecole, "code_unique", "")) or f"ECOLE{self.ecole_id or 0}"
        return f"ELEVE-{school_code}-{self.pk:05d}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.identifiant_unique_eleve and self.pk and self.ecole_id:
            identifiant = self.build_identifiant_unique_eleve()
            type(self).objects.filter(pk=self.pk).update(identifiant_unique_eleve=identifiant)
            self.identifiant_unique_eleve = identifiant


class Origine(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="origines")
    libelle = models.CharField(max_length=100)

    class Meta:
        ordering = ["libelle"]
        constraints = [
            models.UniqueConstraint(fields=["ecole", "libelle"], name="uniq_origine_ecole")
        ]

    def __str__(self):
        return self.libelle


class Localite(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="localites")
    libelle = models.CharField(max_length=100)

    class Meta:
        ordering = ["libelle"]
        constraints = [
            models.UniqueConstraint(fields=["ecole", "libelle"], name="uniq_localite_ecole")
        ]

    def __str__(self):
        return self.libelle


class Nationalite(models.Model):
    libelle = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["libelle"]

    def __str__(self):
        return self.libelle


class LienParental(models.Model):
    libelle = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["libelle"]

    def __str__(self):
        return self.libelle


class ListeNoire(models.Model):
    matricule = models.CharField(max_length=30, unique=True)
    motif = models.CharField(max_length=255, blank=True)
    actif = models.BooleanField(default=True)
    date_ajout = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["matricule"]
        verbose_name = "Liste noire"
        verbose_name_plural = "Liste noire"

    def __str__(self):
        return self.matricule
