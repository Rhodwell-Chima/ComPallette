from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError


class PostgresLockTimeout(migrations.RunSQL):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        if schema_editor.connection.vendor == 'postgresql':
            super().database_forwards(app_label, schema_editor, from_state, to_state)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        if schema_editor.connection.vendor == 'postgresql':
            super().database_backwards(app_label, schema_editor, from_state, to_state)


def preserve_retirements(apps, schema_editor):
    nodes = apps.get_model('mining_api', 'Node').objects.using(schema_editor.connection.alias)
    if nodes.filter(retired_hardware_id__isnull=False).exists():
        raise IrreversibleError('Retired hardware history exists. Roll back application code only.')


class Migration(migrations.Migration):
    dependencies = [('mining_api', '0015_pilot_query_indexes')]
    operations = [
        PostgresLockTimeout("SET LOCAL lock_timeout = '5s'", migrations.RunSQL.noop),
        migrations.AddField(
            model_name='node', name='retired_hardware_id',
            field=models.CharField(blank=True, editable=False, max_length=32, null=True),
        ),
        migrations.RunPython(migrations.RunPython.noop, preserve_retirements),
        PostgresLockTimeout(migrations.RunSQL.noop, "SET LOCAL lock_timeout = '5s'"),
    ]
