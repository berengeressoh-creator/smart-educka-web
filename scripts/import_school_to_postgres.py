import os
from dataclasses import dataclass
from pathlib import Path

import django


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "smart_educka.settings")
django.setup()

from django.conf import settings
from django.db import connections, transaction

from classes.models import AnneeScolaire, Classe, EcoleAnneeScolaire, Groupe, Niveau, Periode, SalleDeCours
from ecoles.models import Ecole, FonctionAdmin
from enseignements.models import (
    Enseignant,
    FaireCourEns,
    Matiere,
    PersonnelAdministratif,
    PlageHoraire,
    Pointage,
    RegroupementMatiere,
    SalaireEnseignant,
    TauxHoraire,
    TauxPermanent,
)
from paiements.models import FraisScolarite, ModalitePaiement, Paiement, PaiementLigne, Scolarite
from students.models import Eleve, Localite


SCHOOL_NAME = "COLLÈGE PRIVÉ MON AVENIR DE BÉOUMI"
SQLITE_PATH = Path(__file__).resolve().parent.parent / "db.sqlite3"


@dataclass(frozen=True)
class ImportSet:
    model: type
    queryset: object
    label: str


def ensure_source_database():
    source_db = settings.DATABASES["default"].copy()
    source_db.update({
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": str(SQLITE_PATH),
        "USER": "",
        "PASSWORD": "",
        "HOST": "",
        "PORT": "",
        "OPTIONS": {},
    })
    settings.DATABASES["source"] = source_db
    connections.databases["source"] = source_db


def clone_instances(queryset):
    model = queryset.model
    fields = [field.attname for field in model._meta.concrete_fields]
    items = []
    for obj in queryset:
        payload = {field: getattr(obj, field) for field in fields}
        items.append(model(**payload))
    return items


def table_name(model):
    return model._meta.db_table


def reset_sequence(model):
    pk = model._meta.pk.column
    sql = f"""
    SELECT setval(
        pg_get_serial_sequence('{table_name(model)}', '{pk}'),
        COALESCE((SELECT MAX({pk}) FROM {table_name(model)}), 1),
        (SELECT COUNT(*) > 0 FROM {table_name(model)})
    );
    """
    with connections["default"].cursor() as cursor:
        cursor.execute(sql)


def main():
    ensure_source_database()

    school = Ecole.objects.using("source").get(nom_ecole=SCHOOL_NAME)
    if Ecole.objects.using("default").filter(code_unique=school.code_unique).exists():
        raise SystemExit(
            f"L'ecole '{school.nom_ecole}' existe deja dans PostgreSQL (code_unique={school.code_unique})."
        )

    annee_ids = set(
        EcoleAnneeScolaire.objects.using("source")
        .filter(ecole_id=school.id)
        .values_list("annee_scolaire_id", flat=True)
    )
    annee_ids.update(
        FonctionAdmin.objects.using("source")
        .filter(ecole_id=school.id, annee_scolaire_id__isnull=False)
        .values_list("annee_scolaire_id", flat=True)
    )
    annee_ids.update(
        Classe.objects.using("source")
        .filter(ecole_id=school.id)
        .values_list("annee_scolaire_id", flat=True)
    )
    annee_ids.update(
        PlageHoraire.objects.using("source")
        .filter(ecole_id=school.id, annee_scolaire_id__isnull=False)
        .values_list("annee_scolaire_id", flat=True)
    )
    annee_ids.update(
        TauxHoraire.objects.using("source")
        .filter(ecole_id=school.id)
        .values_list("annee_scolaire_id", flat=True)
    )
    annee_ids.update(
        TauxPermanent.objects.using("source")
        .filter(ecole_id=school.id)
        .values_list("annee_scolaire_id", flat=True)
    )
    annee_ids.update(
        SalaireEnseignant.objects.using("source")
        .filter(ecole_id=school.id)
        .values_list("annee_scolaire_id", flat=True)
    )
    annee_ids.update(
        Scolarite.objects.using("source")
        .filter(ecole_id=school.id)
        .values_list("annee_scolaire_id", flat=True)
    )
    annee_ids.update(
        FraisScolarite.objects.using("source")
        .filter(ecole_id=school.id)
        .values_list("annee_scolaire_id", flat=True)
    )

    niveau_ids = set(
        Classe.objects.using("source")
        .filter(ecole_id=school.id)
        .values_list("niveau_id", flat=True)
    )
    niveau_ids.update(
        Scolarite.objects.using("source")
        .filter(ecole_id=school.id, niveau_id__isnull=False)
        .values_list("niveau_id", flat=True)
    )

    enseignant_qs = Enseignant.objects.using("source").filter(ecole_id=school.id).order_by("id")
    enseignant_ids = list(enseignant_qs.values_list("id", flat=True))
    matiere_ids = set(enseignant_qs.exclude(matiere_id__isnull=True).values_list("matiere_id", flat=True))
    regroupement_ids = set(
        Matiere.objects.using("source")
        .filter(id__in=matiere_ids, regroupement_id__isnull=False)
        .values_list("regroupement_id", flat=True)
    )

    classe_qs = Classe.objects.using("source").filter(ecole_id=school.id).order_by("id")
    eleve_qs = Eleve.objects.using("source").filter(ecole_id=school.id).order_by("id")
    scolarite_qs = Scolarite.objects.using("source").filter(ecole_id=school.id).order_by("id")
    modalite_qs = ModalitePaiement.objects.using("source").filter(ecole_id=school.id).order_by("id")
    frais_qs = FraisScolarite.objects.using("source").filter(ecole_id=school.id).order_by("id")
    paiement_qs = Paiement.objects.using("source").filter(ecole_id=school.id).order_by("id")
    paiement_ids = list(paiement_qs.values_list("id", flat=True))

    import_sets = [
        ImportSet(Ecole, Ecole.objects.using("source").filter(id=school.id), "ecole"),
        ImportSet(AnneeScolaire, AnneeScolaire.objects.using("source").filter(id__in=annee_ids).order_by("id"), "annees"),
        ImportSet(Niveau, Niveau.objects.using("source").filter(id__in=niveau_ids).order_by("id"), "niveaux"),
        ImportSet(
            RegroupementMatiere,
            RegroupementMatiere.objects.using("source").filter(id__in=regroupement_ids).order_by("id"),
            "regroupements matieres",
        ),
        ImportSet(Matiere, Matiere.objects.using("source").filter(id__in=matiere_ids).order_by("id"), "matieres enseignement"),
        ImportSet(
            EcoleAnneeScolaire,
            EcoleAnneeScolaire.objects.using("source").filter(ecole_id=school.id).order_by("id"),
            "liens ecole-annee",
        ),
        ImportSet(
            FonctionAdmin,
            FonctionAdmin.objects.using("source").filter(ecole_id=school.id).order_by("id"),
            "fonctions administratives",
        ),
        ImportSet(Groupe, Groupe.objects.using("source").filter(ecole_id=school.id).order_by("id"), "groupes"),
        ImportSet(SalleDeCours, SalleDeCours.objects.using("source").filter(ecole_id=school.id).order_by("id"), "salles"),
        ImportSet(Periode, Periode.objects.using("source").filter(ecole_id=school.id).order_by("id"), "periodes"),
        ImportSet(Enseignant, enseignant_qs, "enseignants"),
        ImportSet(Classe, classe_qs, "classes"),
        ImportSet(
            PersonnelAdministratif,
            PersonnelAdministratif.objects.using("source").filter(ecole_id=school.id).order_by("id"),
            "personnels administratifs",
        ),
        ImportSet(
            PlageHoraire,
            PlageHoraire.objects.using("source").filter(ecole_id=school.id).order_by("id"),
            "plages horaires",
        ),
        ImportSet(
            FaireCourEns,
            FaireCourEns.objects.using("source").filter(enseignant_id__in=enseignant_ids).order_by("id"),
            "liaisons d'enseignement",
        ),
        ImportSet(Pointage, Pointage.objects.using("source").filter(ecole_id=school.id).order_by("id"), "pointages"),
        ImportSet(
            TauxHoraire,
            TauxHoraire.objects.using("source").filter(ecole_id=school.id).order_by("id"),
            "taux horaires",
        ),
        ImportSet(
            TauxPermanent,
            TauxPermanent.objects.using("source").filter(ecole_id=school.id).order_by("id"),
            "taux permanents",
        ),
        ImportSet(
            SalaireEnseignant,
            SalaireEnseignant.objects.using("source").filter(ecole_id=school.id).order_by("id"),
            "salaires enseignants",
        ),
        ImportSet(Localite, Localite.objects.using("source").filter(ecole_id=school.id).order_by("id"), "localites"),
        ImportSet(Eleve, eleve_qs, "eleves"),
        ImportSet(Scolarite, scolarite_qs, "scolarites"),
        ImportSet(ModalitePaiement, modalite_qs, "modalites paiement"),
        ImportSet(FraisScolarite, frais_qs, "frais scolarite"),
        ImportSet(Paiement, paiement_qs, "paiements"),
        ImportSet(
            PaiementLigne,
            PaiementLigne.objects.using("source").filter(paiement_id__in=paiement_ids).order_by("id"),
            "lignes de paiement",
        ),
    ]

    imported_models = []
    with transaction.atomic(using="default"):
        for item in import_sets:
            rows = clone_instances(item.queryset)
            if not rows:
                print(f"{item.label}: 0")
                continue
            item.model.objects.using("default").bulk_create(rows, batch_size=500)
            imported_models.append(item.model)
            print(f"{item.label}: {len(rows)}")

        for model in dict.fromkeys(imported_models):
            reset_sequence(model)

    print(f"Import termine pour {school.nom_ecole}.")


if __name__ == "__main__":
    main()


