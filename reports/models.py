from django.db import models

from classes.models import AnneeScolaire
from ecoles.models import Ecole


class DrenaExamResult(models.Model):
    EXAM_CHOICES = (
        ("BEPC_BLANC", "BEPC blanc"),
        ("BAC_BLANC", "Baccalaureat blanc"),
        ("BEPC_NORMAL", "BEPC session normale"),
        ("BAC_NORMAL", "Baccalaureat session normale"),
    )

    ecole = models.ForeignKey(Ecole, on_delete=models.CASCADE, related_name="drena_exam_results")
    annee_scolaire = models.ForeignKey(AnneeScolaire, on_delete=models.CASCADE, related_name="drena_exam_results")
    exam_type = models.CharField(max_length=20, choices=EXAM_CHOICES)
    serie = models.CharField(max_length=20, blank=True, default="")

    candidats_inscrits = models.PositiveIntegerField(default=0)
    candidats_presents = models.PositiveIntegerField(default=0)
    candidats_admis = models.PositiveIntegerField(default=0)
    ivoiriens = models.PositiveIntegerField(default=0)
    etrangers = models.PositiveIntegerField(default=0)
    garcons = models.PositiveIntegerField(default=0)
    filles = models.PositiveIntegerField(default=0)

    observation = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["exam_type", "serie"]
        constraints = [
            models.UniqueConstraint(
                fields=["ecole", "annee_scolaire", "exam_type", "serie"],
                name="uniq_drena_exam_result",
            )
        ]

    def __str__(self):
        label = self.get_exam_type_display()
        suffix = f" - {self.serie}" if self.serie else ""
        return f"{self.ecole} - {self.annee_scolaire} - {label}{suffix}"

    @property
    def pourcentage_admis(self):
        if not self.candidats_presents:
            return 0
        return round((self.candidats_admis * 100) / self.candidats_presents, 2)
