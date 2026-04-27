import logging
from io import BytesIO

from .drena_context_builder import build_drena_context, drena_report_filename

logger = logging.getLogger(__name__)


def _docx_imports():
    try:
        from docx import Document
        from docx.enum.section import WD_ORIENT
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Inches, Pt
    except ImportError as exc:
        raise RuntimeError("La dependance python-docx est requise. Installez-la avec: pip install python-docx") from exc
    return Document, WD_ORIENT, WD_ALIGN_PARAGRAPH, OxmlElement, qn, Inches, Pt


Document = WD_ORIENT = WD_ALIGN_PARAGRAPH = OxmlElement = qn = Inches = Pt = None


def _ensure_docx():
    global Document, WD_ORIENT, WD_ALIGN_PARAGRAPH, OxmlElement, qn, Inches, Pt
    if Document is None:
        Document, WD_ORIENT, WD_ALIGN_PARAGRAPH, OxmlElement, qn, Inches, Pt = _docx_imports()


def _set_cell_text(cell, value, bold=False):
    cell.text = "" if value is None else str(value)
    for paragraph in cell.paragraphs:
        for run in paragraph.runs:
            run.font.size = Pt(8)
            run.bold = bold


def _set_table_borders(table):
    tbl = table._tbl
    tbl_pr = tbl.tblPr
    borders = tbl_pr.first_child_found_in("w:tblBorders")
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        tbl_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = f"w:{edge}"
        element = borders.find(qn(tag))
        if element is None:
            element = OxmlElement(tag)
            borders.append(element)
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "6")
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), "000000")


def _add_table(document, headers, rows, title=None, empty_label="Neant", landscape=False):
    if landscape:
        set_landscape(document)
    if title:
        document.add_paragraph(title, style="Heading 3")
    if not rows:
        rows = [[empty_label] + [0 for _ in headers[1:]]]
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    _set_table_borders(table)
    for index, header in enumerate(headers):
        _set_cell_text(table.rows[0].cells[index], header, bold=True)
    for row in rows:
        cells = table.add_row().cells
        for index, value in enumerate(row):
            _set_cell_text(cells[index], value)
    document.add_paragraph("")
    return table


def _add_key_value_table(document, rows, title=None):
    if title:
        document.add_paragraph(title, style="Heading 2")
    table = document.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    _set_table_borders(table)
    for label, value in rows:
        cells = table.add_row().cells
        _set_cell_text(cells[0], label, bold=True)
        _set_cell_text(cells[1], value)
    document.add_paragraph("")


def _add_heading(document, text, level=1):
    paragraph = document.add_paragraph()
    paragraph.style = f"Heading {level}"
    run = paragraph.add_run(text)
    run.bold = True
    return paragraph


def _add_official_header(section, context):
    header = section.header
    paragraph = header.paragraphs[0]
    paragraph.text = "Ministere de l'Education Nationale et de l'Alphabetisation - Republique de Cote d'Ivoire - DRENA"
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer = section.footer.paragraphs[0]
    footer.text = f"{context['ecole'].nom_ecole} - {context['annee_scolaire'].libelle}"
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER


def _setup_document(document, context):
    style = document.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(10)
    for section in document.sections:
        section.top_margin = Inches(0.6)
        section.bottom_margin = Inches(0.6)
        section.left_margin = Inches(0.6)
        section.right_margin = Inches(0.6)
        _add_official_header(section, context)


def set_landscape(document):
    section = document.sections[-1]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width


def add_cover_page(document, context):
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("REPUBLIQUE DE COTE D'IVOIRE\nUnion - Discipline - Travail\n\n")
    run.bold = True
    run.font.size = Pt(12)
    p.add_run("MINISTERE DE L'EDUCATION NATIONALE ET DE L'ALPHABETISATION\n").bold = True
    p.add_run(f"DRENA : {context['ecole'].dren or 'Neant'}\n\n")

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title.add_run(_cover_title(context))
    title_run.bold = True
    title_run.font.size = Pt(18)

    school = document.add_paragraph()
    school.alignment = WD_ALIGN_PARAGRAPH.CENTER
    school.add_run(f"\n{context['ecole'].nom_ecole}\n").bold = True
    school.add_run(f"Annee scolaire : {context['annee_scolaire'].libelle}\n")
    school.add_run(f"Directeur des Etudes : {context['ecole'].directeur_des_etudes or 'Neant'}")
    document.add_page_break()


def _cover_title(context):
    if context["trimestre"] == "T1":
        return "RAPPORT DE FIN DU PREMIER TRIMESTRE"
    if context["trimestre"] == "T2":
        return "RAPPORT DE FIN DU DEUXIEME TRIMESTRE"
    return "CANEVAS RAPPORT DU TROISIEME TRIMESTRE ET DE FIN D'ANNEE\nETABLISSEMENTS SECONDAIRES PRIVES"


def add_summary_page(document, context):
    _add_heading(document, "Sommaire", 1)
    items = [
        "Identification de l'etablissement",
        "Introduction",
        "Chapitre I : Vie pedagogique et resultats scolaires",
        "Chapitre II : Effectifs et pyramides",
        "Chapitre III : Vie scolaire",
        "Chapitre IV : Personnels",
    ]
    if context["trimestre"] == "T1":
        items.append("Chapitre V : Materiels")
    if context["trimestre"] == "T3":
        items.extend(["Resultats des examens BEPC-Baccalaureat", "Annexes du 3e trimestre", "Annexes annuelles"])
    items.append("Conclusion")
    for idx, item in enumerate(items, start=1):
        document.add_paragraph(f"{idx}. {item}")
    document.add_page_break()


def add_identification_section(document, context):
    _add_key_value_table(document, context["identity_rows"], title="Identification de l'etablissement")
    document.add_paragraph(
        f"Le present rapport presente la situation de {context['ecole'].nom_ecole} pour {context['trimestre_label']} "
        f"de l'annee scolaire {context['annee_scolaire'].libelle}."
    )
    document.add_page_break()


def add_pedagogical_life_section(document, context, trimestre):
    _add_heading(document, "Vie pedagogique", 2)
    pedagogical = context["pedagogical"]
    _add_table(document, ["Document", "Etat", "Observation"], [], "Documents pedagogiques")
    _add_table(document, ["Unite pedagogique", "Animateur", "Discipline", "Contact"], pedagogical["up_animateurs"], "Liste des animateurs des UP")
    _add_table(document, ["UP", "Activite", "Date", "Observation"], pedagogical["up_activities"], f"Activites des UP - {context['trimestre_label']}")
    _add_table(document, ["Conseil", "Responsable", "Discipline", "Contact"], pedagogical["ce_responsables"], "Liste des responsables CE")
    _add_table(document, ["CE", "Activite", "Date", "Observation"], pedagogical["ce_activities"], f"Activites des CE - {context['trimestre_label']}")
    _add_table(document, ["Discipline", "Professeurs visites", "Formations realisees", "Observation"], pedagogical["visits_by_discipline"], "Visites de classes et formations")


def add_school_results_section(document, context, trimestre):
    _add_heading(document, f"Resultats scolaires du {context['trimestre_label']}", 2)
    summary = context["results"]["summary"]
    _add_table(
        document,
        ["Nb classes", "Effectif total", "Classes", "Non classes", "Moy >= 10", "10 > Moy >= 8,5", "Moy < 8,5", "Moyenne etablissement"],
        [[
            summary["nb_classes"],
            summary["effectif_total"],
            summary["classes"],
            summary["non_classes"],
            summary["moyenne_10"],
            summary["moyenne_85_10"],
            summary["moyenne_moins_85"],
            summary["moyenne_etablissement"],
        ]],
        "Synthese generale",
        landscape=True,
    )
    _add_table(
        document,
        ["Niveau", "Cycle", "Nb classes", "Garcons", "Filles", "Total", "Admis", "Redoublants", "Exclus"],
        [[r["niveau"], r["cycle"], r["nb_classes"], r["garcons"], r["filles"], r["total"], r["admis"], r["redoublants"], r["exclus"]] for r in context["results"]["level_rows"]],
        "Statistiques par niveau et par genre",
        landscape=True,
    )
    _add_table(
        document,
        ["Niveau", "Admis G", "Admis F", "Redoublants G", "Redoublants F", "Exclus G", "Exclus F"],
        [[r["niveau"], r["admis_garcons"], r["admis_filles"], r["redoublants_garcons"], r["redoublants_filles"], r["exclus_garcons"], r["exclus_filles"]] for r in context["results"]["admission_gender_rows"]],
        "Statistiques admission / redoublement / exclusion avec approche genre",
        landscape=True,
    )
    _add_table(
        document,
        ["Classe", "Matricule", "Nom et prenoms", "Genre", "Moyenne /20", "Rang"],
        [[r["classe"], r["matricule"], r["nom_complet"], r["genre"], r["moyenne"], r["rang"]] for r in context["results"]["major_rows"]],
        f"Liste des majors de classe - {context['trimestre_label']}",
    )
    _add_table(
        document,
        ["N", "Etablissement", "Matricule", "Nom et prenoms", "Ne(e) le", "Genre", "Nationalite", "Redoublant", "Statut", "LV2", "Moyenne /20", "Rang", "Classe", "Observations"],
        [[idx, r["etablissement"], r["matricule"], r["nom_complet"], r["date_naissance"], r["genre"], r["nationalite"], r["redoublant"], r["statut"], r["lv2"], r["moyenne"], r["rang"], r["classe"], r["observations"]] for idx, r in enumerate(context["results"]["student_rows"], start=1)],
        "Liste nominative des eleves et resultats scolaires",
        landscape=True,
    )


def add_annual_results_section(document, context):
    _add_heading(document, "Resultats scolaires de fin d'annee", 2)
    summary = context["results"]["annual_summary"] or {}
    _add_table(
        document,
        ["Effectif total", "Classes", "Non classes", "Admis", "Redoublants", "Exclus", "% admis"],
        [[summary.get("effectif_total", 0), summary.get("classes", 0), summary.get("non_classes", 0), summary.get("admis", 0), summary.get("redoublants", 0), summary.get("exclus", 0), summary.get("pct_admis", 0)]],
        "Synthese generale de fin d'annee",
    )
    _add_table(
        document,
        ["Classe", "Matricule", "Nom et prenoms", "Genre", "Moyenne annuelle", "Rang annuel"],
        [[r["classe"], r["matricule"], r["nom_complet"], r["genre"], r["moyenne"], r["rang"]] for r in context["results"]["annual_major_rows"]],
        "Liste des majors de classe de fin d'annee",
    )


def add_exam_results_section(document, context):
    _add_heading(document, "Resultats des examens BEPC-Baccalaureat", 2)
    bepc_headers = ["Examen", "Inscrits", "Presents", "Admis", "Ivoiriens", "Etrangers", "Garcons", "Filles", "% admis"]
    bac_headers = ["Serie", "Inscrits", "Presents", "Admis", "Ivoiriens", "Etrangers", "Garcons", "Filles", "% admis"]
    exams = context["exam_results"]
    _add_table(document, bepc_headers, exams["bepc_blanc"], "BEPC blanc")
    _add_table(document, bac_headers, exams["bac_blanc"], "Baccalaureat blanc")
    _add_table(document, bepc_headers, exams["bepc_normal"], "BEPC session normale")
    _add_table(document, bac_headers, exams["bac_normal"], "Baccalaureat session normale")


def add_effectifs_section(document, context, trimestre):
    _add_heading(document, "Effectifs et pyramides", 1)
    _add_table(
        document,
        ["Niveau", "Cycle", "Nb classes", "Garcons", "Filles", "Total", "Ivoiriens", "Etrangers", "Redoublants", "Non redoublants"],
        [[r["niveau"], r["cycle"], r["nb_classes"], r["garcons"], r["filles"], r["total"], r["ivoiriens"], r["etrangers"], r["redoublants"], r["non_redoublants"]] for r in context["effectifs"]["by_level"]],
        "Effectifs par niveau et par genre",
        landscape=True,
    )
    _add_table(
        document,
        ["Annee de naissance", "Garcons", "Filles", "Total"],
        [[r["annee"], r["garcons"], r["filles"], r["total"]] for r in context["effectifs"]["birth_year_rows"]],
        "Repartition des eleves par annee de naissance",
    )
    _add_table(
        document,
        ["Matricule", "Nom et prenoms", "Genre", "Classe", "Regime"],
        [[r["matricule"], r["nom_complet"], r["genre"], r["classe"], r["redoublant"]] for r in context["effectifs"]["boursiers"]],
        "Liste des boursiers",
    )
    if trimestre == "T3":
        _add_table(
            document,
            ["Cycle", "Nb classes", "Garcons", "Filles", "Total"],
            [[r["cycle"], r["nb_classes"], r["garcons"], r["filles"], r["total"]] for r in context["effectifs"]["cycle_totals"]],
            "Pyramide previsionnelle et taux de promotion interne",
        )
    document.add_page_break()


def add_school_life_section(document, context, trimestre):
    _add_heading(document, "Vie scolaire", 1)
    _add_table(document, ["Nom", "Fonction", "Contact", "Observation"], context["school_life"]["conseil_interieur"], "Membres du conseil interieur")
    _add_table(document, ["Periode", "Reunions", "Decisions", "Observations"], [], "Fonctionnement du conseil interieur")
    _add_table(document, ["Nom", "Fonction", "Contact", "Observation"], context["school_life"]["conseil_discipline"], "Membres du conseil de discipline")
    _add_table(document, ["Periode", "Reunions", "Decisions", "Observations"], [], "Fonctionnement du conseil de discipline")
    _add_table(document, ["Activite", "Date", "Responsable", "Observation"], context["school_life"]["activites_parascolaires"], "Activites para-scolaires")
    headers = ["Niveau", "Grossesses", "Abandons", "Deces", "Autres"]
    rows = [[r["niveau"], r["grossesses"], r["abandons"], r["deces"], r["autres"]] for r in context["school_life"]["cas_sociaux"]]
    if trimestre == "T3":
        headers = ["Niveau", "Rappel T1", "Rappel T2", "3e trimestre", "Total general"]
        rows = [[r["niveau"], r["rappel_t1"], r["rappel_t2"], r["t3"], r["total_general"]] for r in context["school_life"]["cas_sociaux"]]
    _add_table(document, headers, rows, "Cas sociaux par niveau")
    _add_table(document, ["Nom", "Classe", "Date", "Cause", "Observation"], context["school_life"]["deces"], "Tableau des deces")
    document.add_page_break()


def add_staff_section(document, context):
    _add_heading(document, "Personnels", 1)
    _add_table(
        document,
        ["Matricule", "Nom et prenoms", "Fonction", "Sexe", "Contact"],
        [[r["matricule"], r["nom"], r["fonction"], r["sexe"], r["contact"]] for r in context["staff"]["admin_rows"]],
        "Personnel administratif et d'encadrement",
    )
    _add_table(
        document,
        ["Discipline", "Femmes", "Hommes", "Total", "Besoins"],
        [[r["discipline"], r["femmes"], r["hommes"], r["total"], r["besoins"]] for r in context["staff"]["discipline_rows"]],
        "Personnel enseignant par discipline",
    )
    _add_table(
        document,
        ["Matricule", "Nom et prenoms", "Discipline", "Sexe", "Type", "Contact"],
        [[r["matricule"], r["nom"], r["discipline"], r["sexe"], r["type"], r["contact"]] for r in context["staff"]["teacher_rows"]],
        "Situation des enseignants",
        landscape=True,
    )
    _add_table(
        document,
        ["Emploi", "Femmes", "Hommes", "Total", "Besoins"],
        [[r["emploi"], r["femmes"], r["hommes"], r["total"], r["besoins"]] for r in context["staff"]["service_rows"]],
        "Personnel de service",
    )
    document.add_page_break()


def add_materials_section(document, context):
    _add_heading(document, "Materiels", 1)
    _add_table(document, ["Designation", "Nombre", "Etat", "Observation"], context["materials"]["batiments"], "Batiments")
    _add_table(document, ["Designation", "Nombre", "Etat", "Observation"], context["materials"]["installations_sportives"], "Installations sportives")
    _add_table(document, ["Designation", "Nombre", "Etat", "Observation"], context["materials"]["mobilier"], "Mobilier")
    _add_table(document, ["Designation", "Nombre", "Etat", "Observation"], context["materials"]["electromenagers"], "Appareils electromenagers et divers")
    _add_table(document, ["Designation", "Nombre", "Etat", "Observation"], context["materials"]["informatique"], "Materiels informatiques, didactiques et communication")
    document.add_page_break()


def add_annexes_section(document, context, trimestre):
    if trimestre != "T3":
        return
    _add_heading(document, "Annexes du 3e trimestre", 1)
    _add_table(
        document,
        ["N", "Etablissement", "Matricule", "Nom et prenoms", "Age / date naissance", "Genre", "Nationalite", "Redoublant", "Statut", "Decision", "LV2", "Moyenne /20", "Rang", "Classe", "Observations"],
        [[idx, r["etablissement"], r["matricule"], r["nom_complet"], r["date_naissance"], r["genre"], r["nationalite"], r["redoublant"], r["statut"], r["decision_affectation"], r["lv2"], r["moyenne"], r["rang"], r["classe"], r["observations"]] for idx, r in enumerate(context["results"]["student_rows"], start=1)],
        "Annexe 1 : Liste nominative des eleves et resultats scolaires du 3e trimestre",
        landscape=True,
    )
    _add_heading(document, "Annexes annuelles", 1)
    _add_table(
        document,
        ["N", "Etablissement", "Matricule", "Nom et prenoms", "Age / date naissance", "Genre", "Nationalite", "Redoublant", "Statut", "Decision", "LV2", "Moyenne annuelle", "Rang annuel", "Classe", "Observations"],
        [[idx, r["etablissement"], r["matricule"], r["nom_complet"], r["date_naissance"], r["genre"], r["nationalite"], r["redoublant"], r["statut"], r["decision_affectation"], r["lv2"], r["moyenne"], r["rang"], r["classe"], r["observations"]] for idx, r in enumerate(context["results"]["annual_rows"], start=1)],
        "Annexe 2 : Liste nominative des eleves et resultats scolaires annuels",
        landscape=True,
    )


def add_conclusion_section(document, context):
    _add_heading(document, "Conclusion", 1)
    document.add_paragraph(
        f"Ce rapport a ete genere automatiquement par Smart-Educka avec les donnees de l'ecole connectee "
        f"({context['ecole'].nom_ecole}), pour l'annee scolaire {context['annee_scolaire'].libelle} et {context['trimestre_label']}."
    )
    document.add_paragraph("Les rubriques non encore modelisees dans l'application sont indiquees par Neant ou 0.")
    document.add_paragraph("\nLe Directeur des Etudes")
    document.add_paragraph(context["ecole"].directeur_des_etudes or "Neant")


def generate_t1_report(document, context):
    add_cover_page(document, context)
    add_summary_page(document, context)
    add_identification_section(document, context)
    _add_heading(document, "Chapitre I : Vie pedagogique et resultats scolaires", 1)
    add_pedagogical_life_section(document, context, "T1")
    add_school_results_section(document, context, "T1")
    document.add_page_break()
    add_effectifs_section(document, context, "T1")
    add_school_life_section(document, context, "T1")
    add_staff_section(document, context)
    add_materials_section(document, context)
    add_conclusion_section(document, context)


def generate_t2_report(document, context):
    add_cover_page(document, context)
    add_summary_page(document, context)
    add_identification_section(document, context)
    _add_heading(document, "Chapitre I : Vie pedagogique et resultats scolaires", 1)
    add_pedagogical_life_section(document, context, "T2")
    add_school_results_section(document, context, "T2")
    document.add_page_break()
    add_effectifs_section(document, context, "T2")
    add_school_life_section(document, context, "T2")
    add_staff_section(document, context)
    add_conclusion_section(document, context)


def generate_t3_annual_report(document, context):
    add_cover_page(document, context)
    add_summary_page(document, context)
    _add_heading(document, "Introduction", 1)
    document.add_paragraph(f"Rapport du troisieme trimestre et de fin d'annee scolaire {context['annee_scolaire'].libelle}.")
    document.add_page_break()
    _add_heading(document, "Chapitre I : Vie pedagogique et resultats scolaires", 1)
    add_pedagogical_life_section(document, context, "T3")
    add_school_results_section(document, context, "T3")
    add_annual_results_section(document, context)
    add_exam_results_section(document, context)
    document.add_page_break()
    add_effectifs_section(document, context, "T3")
    add_school_life_section(document, context, "T3")
    add_staff_section(document, context)
    add_conclusion_section(document, context)
    add_annexes_section(document, context, "T3")


def render_drena_document(context):
    _ensure_docx()
    document = Document()
    _setup_document(document, context)
    if context["trimestre"] == "T1":
        generate_t1_report(document, context)
    elif context["trimestre"] == "T2":
        generate_t2_report(document, context)
    else:
        generate_t3_annual_report(document, context)
    buffer = BytesIO()
    document.save(buffer)
    buffer.seek(0)
    return buffer


def generate_drena_report(ecole, annee_scolaire, trimestre):
    context = build_drena_context(ecole, annee_scolaire, trimestre)
    return render_drena_document(context), context


def drena_docx_filename(context):
    return drena_report_filename(context["ecole"], context["annee_scolaire"], context["trimestre"], extension="docx")
