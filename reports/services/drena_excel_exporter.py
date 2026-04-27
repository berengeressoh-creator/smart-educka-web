from io import BytesIO

from .drena_context_builder import drena_report_filename


def _append_table(sheet, title, headers, rows):
    sheet.append([title])
    sheet.append(headers)
    if rows:
        for row in rows:
            sheet.append(row)
    else:
        sheet.append(["Neant"] + [0 for _ in headers[1:]])
    sheet.append([])


def export_drena_excel(context):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
    except ImportError as exc:
        raise RuntimeError("La dependance openpyxl est requise. Installez-la avec: pip install openpyxl") from exc

    wb = Workbook()
    ws = wb.active
    ws.title = "Synthese"

    title_font = Font(bold=True, size=14)
    header_fill = PatternFill("solid", fgColor="D9EAF7")

    ws["A1"] = "Rapport DRENA"
    ws["A1"].font = title_font
    ws.append(["Ecole", context["ecole"].nom_ecole])
    ws.append(["Annee scolaire", context["annee_scolaire"].libelle])
    ws.append(["Rapport", context["trimestre_label"]])
    ws.append([])

    summary = context["results"]["summary"]
    _append_table(
        ws,
        "Synthese generale",
        ["Nb classes", "Effectif total", "Classes", "Non classes", "Moy >= 10", "8.5 <= Moy < 10", "Moy < 8.5", "Moyenne etablissement"],
        [[
            summary["nb_classes"],
            summary["effectif_total"],
            summary["classes"],
            summary["non_classes"],
            summary["moyenne_10"],
            summary["moyenne_85_10"],
            summary["moyenne_moins_85"],
            float(summary["moyenne_etablissement"]),
        ]],
    )

    ws2 = wb.create_sheet("Resultats par niveau")
    _append_table(
        ws2,
        "Statistiques par niveau",
        ["Niveau", "Cycle", "Nb classes", "Garcons", "Filles", "Total", "Admis", "Redoublants", "Exclus"],
        [
            [r["niveau"], r["cycle"], r["nb_classes"], r["garcons"], r["filles"], r["total"], r["admis"], r["redoublants"], r["exclus"]]
            for r in context["results"]["level_rows"]
        ],
    )

    ws3 = wb.create_sheet("Eleves")
    _append_table(
        ws3,
        "Liste nominative",
        ["Matricule", "Nom et prenoms", "Genre", "Nationalite", "Statut", "LV2", "Moyenne", "Rang", "Classe"],
        [
            [r["matricule"], r["nom_complet"], r["genre"], r["nationalite"], r["statut"], r["lv2"], float(r["moyenne"]), r["rang"], r["classe"]]
            for r in context["results"]["student_rows"]
        ],
    )

    ws4 = wb.create_sheet("Personnel")
    _append_table(
        ws4,
        "Personnel enseignant par discipline",
        ["Discipline", "Femmes", "Hommes", "Total", "Besoins"],
        [[r["discipline"], r["femmes"], r["hommes"], r["total"], r["besoins"]] for r in context["staff"]["discipline_rows"]],
    )

    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.row in {1, 2}:
                    cell.font = Font(bold=True)
                if cell.row == 2:
                    cell.fill = header_fill
        for column_cells in sheet.columns:
            max_len = max(len(str(cell.value or "")) for cell in column_cells)
            sheet.column_dimensions[column_cells[0].column_letter].width = min(max(max_len + 2, 12), 42)

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output


def drena_excel_filename(context):
    return drena_report_filename(context["ecole"], context["annee_scolaire"], context["trimestre"], extension="xlsx")

