from django.contrib import admin

from .models import DrenaExamResult


@admin.register(DrenaExamResult)
class DrenaExamResultAdmin(admin.ModelAdmin):
    list_display = (
        "ecole",
        "annee_scolaire",
        "exam_type",
        "serie",
        "candidats_inscrits",
        "candidats_presents",
        "candidats_admis",
    )
    list_filter = ("ecole", "annee_scolaire", "exam_type")
    search_fields = ("ecole__nom_ecole", "serie")
