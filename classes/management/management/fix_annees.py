from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Count, Min

from ecoles.models import Ecole

from classes.models import AnneeScolaire, EcoleAnneeScolaire, Classe, AffectationProf

# ⚠️ Scolarite est dans "classes.models" chez toi (tu l'as montré)
from classes.models import Scolarite


class Command(BaseCommand):
    help = (
        "Nettoie les doublons AnneeScolaire (même libelle), répare les FK, "
        "crée les liaisons EcoleAnneeScolaire et active une année par école."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Affiche ce qui serait fait sans modifier la base.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        dry_run = options["dry_run"]

        self.stdout.write(self.style.WARNING("=== FIX ANNEES SCOLAIRES ==="))
        self.stdout.write(f"Dry-run: {dry_run}")

        # 1) trouver les libellés en double
        dup_labels = (
            AnneeScolaire.objects
            .values("libelle")
            .annotate(c=Count("id"), keep_id=Min("id"))
            .filter(c__gt=1)
        )

        if not dup_labels:
            self.stdout.write(self.style.SUCCESS("Aucun doublon trouvé dans AnneeScolaire."))
        else:
            self.stdout.write(self.style.WARNING(f"{len(dup_labels)} libellé(s) dupliqué(s) trouvé(s)."))

        total_rewired = 0
        total_deleted = 0

        # 2) pour chaque libellé dupliqué : garder keep_id, remplacer les autres partout
        for row in dup_labels:
            libelle = row["libelle"]
            keep_id = row["keep_id"]

            keep = AnneeScolaire.objects.get(id=keep_id)
            dups = AnneeScolaire.objects.filter(libelle=libelle).exclude(id=keep_id).order_by("id")

            self.stdout.write(f"\n- Libellé: {libelle} | garder id={keep_id} | supprimer {dups.count()} doublon(s)")

            for dup in dups:
                # Réparer toutes les FK connues vers AnneeScolaire
                rewired = 0

                # classes.Classe.annee_scolaire
                rewired += Classe.objects.filter(annee_scolaire=dup).update(annee_scolaire=keep)

                # classes.Scolarite.annee_scolaire
                rewired += Scolarite.objects.filter(annee_scolaire=dup).update(annee_scolaire=keep)

                # classes.AffectationProf.annee_scolaire
                rewired += AffectationProf.objects.filter(annee_scolaire=dup).update(annee_scolaire=keep)

                # ⚠️ Si d'autres modèles ont une FK vers AnneeScolaire (paiements etc.),
                # ajoute ici des update(...) identiques.

                total_rewired += rewired
                self.stdout.write(f"  * dup id={dup.id}: {rewired} FK corrigée(s)")

                if not dry_run:
                    dup.delete()
                total_deleted += 1

        # 3) créer les liaisons EcoleAnneeScolaire (sans doublons)
        self.stdout.write(self.style.WARNING("\n=== Création liaisons Ecole ↔ Année ==="))
        ecoles = list(Ecole.objects.all())
        annees = list(AnneeScolaire.objects.all())

        created_links = 0
        for ecole in ecoles:
            for annee in annees:
                if dry_run:
                    # simulation : compter si absent
                    if not EcoleAnneeScolaire.objects.filter(ecole=ecole, annee_scolaire=annee).exists():
                        created_links += 1
                else:
                    _, created = EcoleAnneeScolaire.objects.get_or_create(
                        ecole=ecole,
                        annee_scolaire=annee,
                        defaults={"is_active": False},
                    )
                    if created:
                        created_links += 1

        self.stdout.write(self.style.SUCCESS(f"Liaisons créées: {created_links}"))

        # 4) activer une année par école (si aucune active => activer la plus récente par libelle)
        self.stdout.write(self.style.WARNING("\n=== Activation année par école ==="))
        activated = 0

        for ecole in ecoles:
            qs = EcoleAnneeScolaire.objects.filter(ecole=ecole)

            if not qs.exists():
                continue

            # si déjà une active, on ne touche pas
            if qs.filter(is_active=True).exists():
                continue

            # activer la plus "récente" selon libelle (ex: 2025-2026 > 2024-2025)
            # (tri texte OK ici car format constant)
            to_activate = qs.select_related("annee_scolaire").order_by("-annee_scolaire__libelle").first()

            if to_activate:
                if not dry_run:
                    qs.update(is_active=False)
                    to_activate.is_active = True
                    to_activate.save(update_fields=["is_active"])
                activated += 1
                self.stdout.write(f"  * {ecole.nom_ecole}: active => {to_activate.annee_scolaire.libelle}")

        self.stdout.write(self.style.SUCCESS("\n=== TERMINE ==="))
        self.stdout.write(f"FK corrigées: {total_rewired}")
        self.stdout.write(f"Doublons supprimés: {total_deleted}")
        self.stdout.write(f"Ecoles activées: {activated}")

        if dry_run:
            self.stdout.write(self.style.WARNING("\n(DRY-RUN) Aucune modification n'a été appliquée."))
