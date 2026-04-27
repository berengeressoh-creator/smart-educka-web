from django.urls import path
from . import views

app_name = "paiements"

urlpatterns = [
    # Paiements
    path("", views.paiement_list, name="paiement_list"),
    path("lecture-seule/", views.paiement_list_readonly, name="paiement_list_readonly"),
    path("nouveau/", views.paiement_create, name="paiement_create"),
    path("<int:pk>/recu/", views.paiement_detail, name="paiement_detail"),
    path("<int:pk>/modifier/", views.paiement_update, name="paiement_update"),
    path("<int:pk>/supprimer/", views.paiement_delete, name="paiement_delete"),

    # Scolarités
    path("scolarites/", views.scolarite_list, name="scolarite_list"),
    path("scolarites/ajouter/", views.scolarite_create, name="scolarite_create"),
    path("scolarites/<int:pk>/modifier/", views.scolarite_update, name="scolarite_update"),
    path("scolarites/<int:pk>/supprimer/", views.scolarite_delete, name="scolarite_delete"),

    # Modalités (liées à une scolarité)
    path("modalites/", views.modalite_manage, name="modalite_manage"),
    path("scolarites/<int:scolarite_id>/modalites/", views.modalite_list, name="modalite_list"),
    path("scolarites/<int:scolarite_id>/modalites/ajouter/", views.modalite_create, name="modalite_create"),
    path("modalites/<int:pk>/modifier/", views.modalite_update, name="modalite_update"),
    path("modalites/<int:pk>/supprimer/", views.modalite_delete, name="modalite_delete"),

    # Frais scolaires
    path("frais/", views.frais_list, name="frais_list"),
    path("frais/ajouter/", views.frais_create, name="frais_create"),
    path("frais/<int:pk>/supprimer/", views.frais_delete, name="frais_delete"),

    # Alias si ton menu/base.html utilise ce nom
    path("frais_scolaire/", views.frais_list, name="frais_scolaire_list"),
    path('paiements/ajouter/', views.eleve_list, name='eleve_list'),
    path("paiements/ajouter/<int:eleve_id>/", views.paiement_create_eleve, name="paiement_create_eleve"),
    path("paiements/ajouter/<int:eleve_id>/confirm/", views.paiement_confirm_eleve, name="paiement_confirm_eleve"),
    path("relances/parents/", views.relances_parents, name="relances_parents"),
    path("messages-a-envoyer/", views.messages_a_envoyer_list, name="messages_a_envoyer_list"),
    path("messages/compose/", views.messages_compose_parents, name="messages_compose_parents"),
    path("etats/imprimables/", views.etats_imprimables, name="etats_imprimables"),

]

