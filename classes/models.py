from django.conf import settings
from django.db import models
from django.db.models import Q

from ecoles.models import Ecole


class AnneeScolaire(models.Model):
    """
    Année scolaire globale (indépendante des écoles).
    Exemple: "2025-2026"
    """
    libelle = models.CharField(max_length=20, unique=True)

    class Meta:
        ordering = ["-libelle"]

    def __str__(self) -> str:
        return self.libelle


class EcoleAnneeScolaire(models.Model):
    """
    Table pivot: lie une école à une année scolaire, et porte l'état "active" pour cette école.
    """
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="ecole_annees")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.CASCADE, related_name="ecoles")
    is_active = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ecole", "annee_scolaire"], name="uniq_ecole_annee"),
            models.UniqueConstraint(
                fields=["ecole"],
                condition=Q(is_active=True),
                name="uniq_annee_active_par_ecole",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.ecole.nom_ecole} — {self.annee_scolaire.libelle}"


class Niveau(models.Model):
    libelle = models.CharField(max_length=80, unique=True)  # ex: "6e", "Terminale", "CM2"

    class Meta:
        ordering = ["libelle"]

    def __str__(self) -> str:
        return self.libelle


class Groupe(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="groupes")
    libelle = models.CharField(max_length=50)  # ex: "A", "B"

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ecole", "libelle"], name="uniq_groupe_ecole")
        ]
        ordering = ["libelle"]

    def __str__(self) -> str:
        return self.libelle


class SalleDeCours(models.Model):
    TYPE_SALLE_CHOICES = (
        ("Cours", "Cours"),
        ("Labo", "Labo"),
        ("Informatique", "Informatique"),
        ("Sport", "Sport"),
        ("Autre", "Autre"),
    )

    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="salles")
    libelle = models.CharField(max_length=80)  # ex: "Salle 1"
    capacite = models.PositiveIntegerField(default=0)
    type_salle = models.CharField(max_length=20, choices=TYPE_SALLE_CHOICES, default="Cours")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ecole", "libelle"], name="uniq_salle_ecole")
        ]
        ordering = ["libelle"]

    def __str__(self) -> str:
        return self.libelle


class Matiere(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="matieres")
    libelle = models.CharField(max_length=80)  # ex: "Maths"
    coefficient_defaut = models.DecimalField(max_digits=5, decimal_places=2, default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ecole", "libelle"], name="uniq_matiere_ecole")
        ]
        ordering = ["libelle"]

    def __str__(self) -> str:
        return self.libelle


class Periode(models.Model):
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="periodes")
    libelle = models.CharField(max_length=60)  # ex: "Trimestre 1"
    ordre = models.PositiveSmallIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ecole", "libelle"], name="uniq_periode_ecole")
        ]
        ordering = ["ordre"]

    def __str__(self) -> str:
        return self.libelle


class Classe(models.Model):
    CYCLE_CHOICES = (
        ("PRIMAIRE", "Primaire"),
        ("COLLEGE", "Collège"),
        ("LYCEE", "Lycée"),
        ("AUTRE", "Autre"),
    )

    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="classes")
    libelle = models.CharField(max_length=80)  # ex: "6e A"
    niveau = models.ForeignKey(Niveau, on_delete=models.PROTECT, related_name="classes")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="classes")
    groupe = models.ForeignKey(Groupe, on_delete=models.SET_NULL, null=True, blank=True, related_name="classes")
    salle = models.ForeignKey(SalleDeCours, on_delete=models.SET_NULL, null=True, blank=True, related_name="classes")

    capacite_max = models.PositiveIntegerField(default=0)
    cycle = models.CharField(max_length=20, choices=CYCLE_CHOICES, default="COLLEGE")

    prof_principal = models.ForeignKey(
        "enseignements.Enseignant",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="classes_principales"
    )

    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "libelle"],
                name="uniq_classe_par_ecole_par_annee"
            )
        ]
        ordering = ["libelle"]

    def __str__(self) -> str:
        return f"{self.libelle} ({self.annee_scolaire})"

    @property
    def classe_et_annee(self) -> str:
        return f"{self.libelle} - {self.annee_scolaire.libelle}"


class AffectationProf(models.Model):
    """
    Prof -> Classe -> Matière -> Période -> Année
    """
    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="affectations_prof")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.PROTECT, related_name="affectations_prof")
    classe = models.ForeignKey(Classe, on_delete=models.CASCADE, related_name="affectations_prof")
    professeur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cours")
    matiere = models.ForeignKey(Matiere, on_delete=models.PROTECT, related_name="cours")
    periode = models.ForeignKey(Periode, on_delete=models.PROTECT, related_name="cours")

    coefficient = models.DecimalField(max_digits=5, decimal_places=2, default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "classe", "professeur", "matiere", "periode"],
                name="uniq_affectation_prof"
            )
        ]

    def __str__(self) -> str:
        return f"{self.professeur} - {self.classe} - {self.matiere} ({self.periode})"



