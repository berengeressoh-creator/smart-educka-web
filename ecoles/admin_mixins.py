from django.contrib import admin, messages
from django.shortcuts import redirect
from django.urls import reverse

from ecoles.models import Ecole
from classes.models import AnneeScolaire, EcoleAnneeScolaire


class MultiEcoleAdminMixin(admin.ModelAdmin):
    """
    Admin mixin:
    - filtre automatiquement par ecole active (session active_ecole_id)
    - restreint les ecoles accessibles selon UserProfile/UserEcole
    - auto-remplit le champ `ecole` si present dans le modele
    - filtre les ForeignKey (Ecole, AnneeScolaire, Classe, Eleve...) par ecole active
    """

    def _is_super_admin(self, request):
        profile = getattr(request.user, "profile", None)
        return bool(profile and profile.est_super_admin)

    def _get_active_ecole(self, request):
        ecole_id = request.session.get("active_ecole_id")
        if not ecole_id:
            return None
        return Ecole.objects.filter(id=ecole_id, is_active=True).first()

    def _get_user_ecoles(self, request):
        if self._is_super_admin(request):
            return Ecole.objects.filter(is_active=True)

        return Ecole.objects.filter(
            utilisateurs__user=request.user,
            utilisateurs__actif=True,
            is_active=True,
        ).distinct()

    def _ensure_ecole_selected(self, request):
        """
        Si pas d'ecole active -> rediriger vers selection.
        """
        if self._is_super_admin(request):
            return None  # super admin peut tout voir sans ecole active

        ecole = self._get_active_ecole(request)
        if not ecole:
            messages.warning(request, "Veuillez selectionner une ecole pour continuer.")
            return redirect(reverse("ecoles:selectionner_ecole"))
        return ecole

    # -----------------------
    # Queryset (liste admin)
    # -----------------------
    def get_queryset(self, request):
        qs = super().get_queryset(request)

        # Super admin voit tout
        if self._is_super_admin(request):
            return qs

        # sinon filtrer par ecole active si le modele a un champ ecole
        ecole = self._get_active_ecole(request)
        if not ecole:
            return qs.none()

        if any(f.name == "ecole" for f in qs.model._meta.fields):
            return qs.filter(ecole=ecole)

        return qs

    # -----------------------
    # Acces aux pages admin
    # -----------------------
    def changelist_view(self, request, extra_context=None):
        redir = self._ensure_ecole_selected(request)
        if redir:
            return redir
        return super().changelist_view(request, extra_context)

    def add_view(self, request, form_url="", extra_context=None):
        redir = self._ensure_ecole_selected(request)
        if redir:
            return redir
        return super().add_view(request, form_url, extra_context)

    def change_view(self, request, object_id, form_url="", extra_context=None):
        redir = self._ensure_ecole_selected(request)
        if redir:
            return redir
        return super().change_view(request, object_id, form_url, extra_context)

    # -----------------------
    # Auto-fill ecole
    # -----------------------
    def save_model(self, request, obj, form, change):
        if not self._is_super_admin(request):
            ecole = self._get_active_ecole(request)
            # auto-remplir si le champ existe et vide
            if ecole and hasattr(obj, "ecole_id") and not obj.ecole_id:
                obj.ecole = ecole

            # auto-remplir annee scolaire active si le champ existe et vide
            if hasattr(obj, "annee_scolaire_id") and not getattr(obj, "annee_scolaire_id", None):
                liaison = (
                    EcoleAnneeScolaire.objects
                    .select_related("annee_scolaire")
                    .filter(ecole=ecole, is_active=True)
                    .first()
                )
                if liaison:
                    obj.annee_scolaire = liaison.annee_scolaire

        super().save_model(request, obj, form, change)

    # -----------------------
    # Filtrer les FK
    # -----------------------
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if self._is_super_admin(request):
            return super().formfield_for_foreignkey(db_field, request, **kwargs)

        ecole = self._get_active_ecole(request)
        if not ecole:
            return super().formfield_for_foreignkey(db_field, request, **kwargs)

        # FK vers Ecole : ne proposer que l'ecole active
        if db_field.name == "ecole":
            kwargs["queryset"] = Ecole.objects.filter(id=ecole.id, is_active=True)

        # FK vers AnneeScolaire : liste globale (admin Django)
        if db_field.name == "annee_scolaire":
            kwargs["queryset"] = AnneeScolaire.objects.order_by("-libelle")

        # FK vers tout modele qui a un champ ecole (Classe, Eleve, Niveau, etc.)
        rel_model = getattr(db_field.remote_field, "model", None)
        if rel_model and hasattr(rel_model, "_meta"):
            if any(f.name == "ecole" for f in rel_model._meta.fields) and db_field.name not in ("ecole", "annee_scolaire"):
                kwargs["queryset"] = rel_model.objects.filter(ecole=ecole)

        return super().formfield_for_foreignkey(db_field, request, **kwargs)
