from django.contrib import admin

from ecoles.admin_mixins import MultiEcoleAdminMixin
from .models import Eleve, LienParental, ListeNoire, Localite, Nationalite, Origine


@admin.register(Eleve)
class EleveAdmin(MultiEcoleAdminMixin):
    list_display = ("matricule", "nom", "prenoms", "sexe", "ecole", "classe")
    list_filter = ("sexe", "classe")
    search_fields = ("matricule", "nom", "prenoms", "email", "telephone1")
    ordering = ("nom", "prenoms")
    autocomplete_fields = ("classe",)


@admin.register(Origine)
class OrigineAdmin(MultiEcoleAdminMixin):
    list_display = ("libelle", "ecole")
    search_fields = ("libelle",)
    ordering = ("libelle",)


@admin.register(Localite)
class LocaliteAdmin(MultiEcoleAdminMixin):
    list_display = ("libelle", "ecole")
    search_fields = ("libelle",)
    ordering = ("libelle",)


@admin.register(Nationalite)
class NationaliteAdmin(admin.ModelAdmin):
    list_display = ("libelle",)
    search_fields = ("libelle",)
    ordering = ("libelle",)


@admin.register(LienParental)
class LienParentalAdmin(admin.ModelAdmin):
    list_display = ("libelle",)
    search_fields = ("libelle",)
    ordering = ("libelle",)


@admin.register(ListeNoire)
class ListeNoireAdmin(admin.ModelAdmin):
    list_display = ("matricule", "actif", "motif", "date_ajout")
    list_filter = ("actif",)
    search_fields = ("matricule", "motif")
    ordering = ("matricule",)
