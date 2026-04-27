from django.contrib import admin
from ecoles.admin_mixins import MultiEcoleAdminMixin
from .models import (
    AnneeScolaire, Niveau, Groupe, SalleDeCours, Matiere, Periode, Classe, AffectationProf
)
from .models import AnneeScolaire, EcoleAnneeScolaire

@admin.register(AnneeScolaire)
class AnneeScolaireAdmin(admin.ModelAdmin):
    list_display = ("id", "libelle")
    search_fields = ("libelle",)
    ordering = ("-libelle",)


@admin.register(EcoleAnneeScolaire)
class EcoleAnneeScolaireAdmin(admin.ModelAdmin):
    list_display = ("id", "ecole", "annee_scolaire", "is_active")
    list_filter = ("ecole", "is_active")
    search_fields = ("ecole__nom_ecole", "annee_scolaire__libelle")
    ordering = ("ecole__nom_ecole", "-annee_scolaire__libelle")



@admin.register(Niveau)
class NiveauAdmin(admin.ModelAdmin):
    list_display = ("id", "libelle")
    search_fields = ("libelle",)
    ordering = ("id",)


@admin.register(Groupe)
class GroupeAdmin(MultiEcoleAdminMixin):
    list_display = ("libelle", "ecole")
    search_fields = ("libelle",)
    ordering = ("libelle",)


@admin.register(SalleDeCours)
class SalleDeCoursAdmin(MultiEcoleAdminMixin):
    list_display = ("libelle", "ecole", "capacite")
    search_fields = ("libelle",)
    ordering = ("libelle",)


@admin.register(Matiere)
class MatiereAdmin(MultiEcoleAdminMixin):
    list_display = ("libelle", "ecole", "coefficient_defaut")
    search_fields = ("libelle",)
    ordering = ("libelle",)


@admin.register(Periode)
class PeriodeAdmin(MultiEcoleAdminMixin):
    list_display = ("libelle", "ecole", "ordre")
    search_fields = ("libelle",)
    ordering = ("ordre",)


@admin.register(Classe)
class ClasseAdmin(MultiEcoleAdminMixin):
    list_display = ("libelle", "ecole", "annee_scolaire", "niveau", "groupe", "cycle", "is_active")
    list_filter = ("annee_scolaire", "niveau", "cycle", "is_active")
    search_fields = ("libelle", "niveau__libelle", "annee_scolaire__libelle")
    ordering = ("libelle",)
    autocomplete_fields = ("annee_scolaire", "niveau", "groupe", "salle", "prof_principal")


@admin.register(AffectationProf)
class AffectationProfAdmin(MultiEcoleAdminMixin):
    list_display = ("professeur", "classe", "matiere", "periode", "annee_scolaire", "ecole", "coefficient")
    list_filter = ("annee_scolaire", "periode", "matiere")
    search_fields = ("professeur__username", "classe__libelle", "matiere__libelle")
    autocomplete_fields = ("annee_scolaire", "classe", "professeur", "matiere", "periode")
    ordering = ("-annee_scolaire__libelle", "classe__libelle")
