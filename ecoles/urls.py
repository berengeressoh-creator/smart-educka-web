from django.urls import path
from . import views

app_name = "ecoles"

urlpatterns = [
    path("selectionner/", views.selectionner_ecole, name="selectionner_ecole"),
    path("activer/<int:ecole_id>/", views.activer_ecole, name="activer_ecole"),
    path("config/", views.config_view, name="config"),
    path("profil/photo/", views.update_profile_photo, name="update_profile_photo"),
    path("demandes-devis/", views.demandes_devis_list, name="demandes_devis_list"),
]
