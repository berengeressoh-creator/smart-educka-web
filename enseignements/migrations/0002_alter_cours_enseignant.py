from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("enseignements", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="cours",
            name="enseignant",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.deletion.PROTECT,
                related_name="cours",
                to="enseignements.enseignant",
            ),
        ),
    ]
