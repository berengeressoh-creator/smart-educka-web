from django.contrib import admin
from .models import DemandeDevis, Ecole, FonctionAdmin, UserProfile, UserEcole


@admin.register(Ecole)
class EcoleAdmin(admin.ModelAdmin):
    list_display = ("nom_ecole", "nom_reduit", "code_unique", "ville", "statut_ecole", "is_active")
    search_fields = ("nom_ecole", "nom_reduit", "code_unique", "ville", "email_ecole")
    list_filter = ("statut_ecole", "is_active", "ville")
    ordering = ("nom_ecole",)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "est_super_admin", "photo", "date_creation")
    search_fields = ("user__username", "user__email")
    list_filter = ("est_super_admin",)
    ordering = ("-date_creation",)


@admin.register(UserEcole)
class UserEcoleAdmin(admin.ModelAdmin):
    list_display = (
        "user", "ecole", "fonction_admin", "role",
        "peut_gerer_ecole", "peut_gerer_finances",
        "peut_modifier_paiements", "peut_supprimer_paiements",
        "peut_gerer_eleves", "peut_gerer_classes",
        "actif", "date_creation"
    )
    list_filter = ("ecole", "role", "actif")
    search_fields = ("user__username", "user__email", "ecole__nom_ecole", "ecole__code_unique")
    ordering = ("-date_creation",)
    autocomplete_fields = ("user", "ecole", "fonction_admin")


@admin.register(FonctionAdmin)
class FonctionAdminAdmin(admin.ModelAdmin):
    list_display = ("libelle_fonction", "ecole", "annee_scolaire", "salaire_base", "actif")
    search_fields = ("libelle_fonction", "ecole__nom_ecole")
    list_filter = ("ecole", "annee_scolaire", "actif")
    ordering = ("ecole__nom_ecole", "libelle_fonction")

@admin.register(DemandeDevis)
class DemandeDevisAdmin(admin.ModelAdmin):
    list_display = (
        "date_creation",
        "nom_complet",
        "structure",
        "email",
        "besoin_principal",
        "statut",
        "notification_envoyee",
        "accuse_reception_envoye",
    )
    search_fields = ("nom_complet", "structure", "email", "besoin_principal", "message")
    list_filter = ("statut", "besoin_principal", "notification_envoyee", "accuse_reception_envoye", "source")
    ordering = ("-date_creation",)
    readonly_fields = ("origine_ip", "user_agent", "date_creation", "date_modification", "date_notification", "erreur_email")

