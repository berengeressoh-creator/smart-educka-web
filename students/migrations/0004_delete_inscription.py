from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("students", "0003_origine_localite_nationalite_lienparental"),
    ]

    operations = [
        migrations.DeleteModel(
            name="Inscription",
        ),
    ]
