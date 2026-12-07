# Generated manually for model optimizations (compatible with Django 4.2+)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('habitos_app', '0014_migrate_archived_habitos'),
    ]

    operations = [
        migrations.AlterField(
            model_name='tag',
            name='nombre',
            field=models.CharField(max_length=50),
        ),
        migrations.AddConstraint(
            model_name='tag',
            constraint=models.UniqueConstraint(fields=('fk_user', 'nombre'), name='unique_tag_per_user'),
        ),
        migrations.AddIndex(
            model_name='habito',
            index=models.Index(fields=['fk_user', 'archivado', 'orden_n'], name='habito_user_arch_orden_idx'),
        ),
        migrations.AddIndex(
            model_name='historial_habitos',
            index=models.Index(fields=['fk_habito', '-fecha_inicio'], name='hist_habito_fecha_idx'),
        ),
        migrations.AddIndex(
            model_name='historial_habitos',
            index=models.Index(fields=['fecha_inicio'], name='hist_fecha_inicio_idx'),
        ),
    ]
