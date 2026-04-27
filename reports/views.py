import logging
import zipfile
from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from classes.models import AnneeScolaire
from classes.utils import annee_active_pour_ecole

from .services.drena_context_builder import TRIMESTER_LABELS, build_drena_context, drena_report_filename
from .services.drena_excel_exporter import drena_excel_filename, export_drena_excel
from .services.drena_report_generator import drena_docx_filename, render_drena_document

logger = logging.getLogger(__name__)


def _can_generate_drena_report(request):
    user = request.user
    if user.is_superuser:
        return True
    profile = getattr(request, "profile", None)
    if getattr(profile, "est_super_admin", False):
        return True
    membership = getattr(request, "membership", None)
    if not membership or not membership.actif:
        return False
    return (
        membership.role in {"FONDATEUR", "DIRECTION"}
        or membership.peut_gerer_ecole
        or membership.peut_gerer_classes
    )


def _annees_for_school(ecole):
    qs = AnneeScolaire.objects.filter(ecoles__ecole=ecole).distinct().order_by("-libelle")
    if qs.exists():
        return qs
    return AnneeScolaire.objects.filter(classes__ecole=ecole).distinct().order_by("-libelle")


@login_required
def drena_report_page(request):
    ecole = getattr(request, "ecole", None)
    if not ecole:
        messages.error(request, "Aucune ecole active. Selectionnez d'abord une ecole.")
        return redirect("ecoles:selectionner_ecole")
    if not _can_generate_drena_report(request):
        messages.error(request, "Vous n'etes pas autorise a generer les rapports DRENA pour cette ecole.")
        return redirect("dashboard")

    annees = _annees_for_school(ecole)
    annee_active = annee_active_pour_ecole(ecole)
    selected_annee = annee_active or annees.first()

    if request.method == "POST":
        annee_id = request.POST.get("annee_scolaire")
        trimestre = request.POST.get("trimestre")
        include_excel = request.POST.get("include_excel") == "1"

        selected_annee = get_object_or_404(annees, pk=annee_id)
        if trimestre not in TRIMESTER_LABELS:
            messages.error(request, "Selectionnez un rapport DRENA valide.")
            return redirect("reports:drena_report_page")

        try:
            context = build_drena_context(ecole, selected_annee, trimestre)
            docx_buffer = render_drena_document(context)
            docx_name = drena_docx_filename(context)
            if include_excel:
                excel_buffer = export_drena_excel(context)
                zip_buffer = BytesIO()
                zip_name = drena_report_filename(ecole, selected_annee, trimestre, extension="zip")
                with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr(docx_name, docx_buffer.getvalue())
                    archive.writestr(drena_excel_filename(context), excel_buffer.getvalue())
                zip_buffer.seek(0)
                return FileResponse(zip_buffer, as_attachment=True, filename=zip_name)
            return FileResponse(docx_buffer, as_attachment=True, filename=docx_name)
        except Exception as exc:
            logger.exception(
                "Erreur generation rapport DRENA",
                extra={"ecole_id": ecole.id, "annee_id": annee_id, "trimestre": trimestre},
            )
            messages.error(request, f"Impossible de generer le rapport DRENA : {exc}")
            return redirect("reports:drena_report_page")

    preview_context = None
    if selected_annee:
        try:
            preview_context = build_drena_context(ecole, selected_annee, "T1")
        except Exception:
            preview_context = None

    return render(
        request,
        "reports/drena_report_page.html",
        {
            "annees": annees,
            "selected_annee": selected_annee,
            "trimesters": TRIMESTER_LABELS.items(),
            "preview_context": preview_context,
        },
    )
