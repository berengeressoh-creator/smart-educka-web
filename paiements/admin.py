from django.contrib import admin
from ecoles.admin_mixins import MultiEcoleAdminMixin
from .models import Scolarite, ModalitePaiement, FraisScolarite, Paiement, PaiementLigne, MessageAEnvoyer


@admin.register(Scolarite)
class ScolariteAdmin(MultiEcoleAdminMixin):
    list_display = ("libelle", "ecole", "annee_scolaire", "niveau", "montant_total", "is_active")
    list_filter = ("annee_scolaire", "niveau", "is_active")
    search_fields = ("libelle", "annee_scolaire__libelle", "niveau__libelle")
    ordering = ("-annee_scolaire__libelle", "libelle")
    autocomplete_fields = ("annee_scolaire", "niveau")


@admin.register(ModalitePaiement)
class ModalitePaiementAdmin(MultiEcoleAdminMixin):
    list_display = ("libelle", "scolarite", "ordre", "montant", "date_echeance")
    list_filter = ("scolarite",)
    search_fields = ("libelle", "scolarite__libelle")
    ordering = ("scolarite", "ordre")
    autocomplete_fields = ("scolarite",)


@admin.register(FraisScolarite)
class FraisScolariteAdmin(MultiEcoleAdminMixin):
    list_display = ("eleve", "ecole", "annee_scolaire", "scolarite", "actif", "date_attribution")
    list_filter = ("annee_scolaire", "scolarite", "actif")
    search_fields = ("eleve__matricule", "eleve__nom", "eleve__prenoms", "scolarite__libelle")
    ordering = ("-date_attribution",)
    autocomplete_fields = ("annee_scolaire", "eleve", "scolarite")


class PaiementLigneInline(admin.TabularInline):
    model = PaiementLigne
    extra = 0
    fields = ("modalite", "montant_affecte")
    autocomplete_fields = ("modalite",)


@admin.register(Paiement)
class PaiementAdmin(MultiEcoleAdminMixin):
    list_display = ("date_paiement", "eleve", "ecole", "annee_scolaire", "mode", "montant", "utilisateur")
    list_filter = ("annee_scolaire", "mode", "date_paiement")
    search_fields = ("eleve__matricule", "eleve__nom", "eleve__prenoms", "libelle")
    date_hierarchy = "date_paiement"
    ordering = ("-date_paiement", "-id")
    autocomplete_fields = ("annee_scolaire", "eleve", "frais", "utilisateur")
    inlines = [PaiementLigneInline]


@admin.register(MessageAEnvoyer)
class MessageAEnvoyerAdmin(MultiEcoleAdminMixin):
    list_display = ("date_message", "eleve", "telephone", "statut_envoi_serveur", "ecole")
    list_filter = ("statut_envoi_serveur", "date_message")
    search_fields = ("eleve__matricule", "eleve__nom", "eleve__prenoms", "telephone", "message_parent")
    ordering = ("-date_message", "-id")
    autocomplete_fields = ("eleve",)
