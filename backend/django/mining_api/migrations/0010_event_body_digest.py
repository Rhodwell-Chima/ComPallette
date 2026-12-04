from django.db import migrations, models


def limit_ddl_lock_wait(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute("SET LOCAL lock_timeout = '2s'")


class Migration(migrations.Migration):
    dependencies = [('mining_api', '0009_node_diagnostics')]
    operations = [
        migrations.RunPython(limit_ddl_lock_wait, migrations.RunPython.noop),
        migrations.AddField(
            model_name='ingestedevent',
            name='body_digest',
            field=models.CharField(max_length=64, null=True, blank=True),
        ),
    ]
