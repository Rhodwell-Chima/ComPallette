"""Measured pilot read paths; no change to logical event uniqueness.

On PostgreSQL use concurrent index creation/removal outside a transaction.
SQLite remains available only in explicitly selected local development.
"""
from django.db import migrations, models


INDEXES = (
    ('measurementreading', models.Index(fields=['node', '-received_at'],
                                       name='reading_node_time_idx')),
    ('measurementreading', models.Index(fields=['site', 'node', 'measurement_key', '-received_at'],
                                       include=['source_event'], name='reading_stream_time_idx')),
    ('telemetryrecord', models.Index(fields=['site', '-received_at'], name='telemetry_site_time_idx')),
    ('locationobservation', models.Index(fields=['site', 'node', 'event'], condition=models.Q(simulated=False),
                                       name='location_physical_event_idx')),
)


def apply_indexes(apps, schema_editor, *, remove=False):
    postgres = schema_editor.connection.vendor == 'postgresql'
    previous_timeout = None
    if postgres and not schema_editor.collect_sql:
        with schema_editor.connection.cursor() as cursor:
            cursor.execute('SHOW lock_timeout')
            previous_timeout = cursor.fetchone()[0]
            cursor.execute("SET lock_timeout = '2s'")
    try:
        for name, index in reversed(INDEXES) if remove else INDEXES:
            model = apps.get_model('mining_api', name)
            method = schema_editor.remove_index if remove else schema_editor.add_index
            method(model, index, **({'concurrently': True} if postgres else {}))
    finally:
        if previous_timeout is not None:
            with schema_editor.connection.cursor() as cursor:
                cursor.execute("SELECT set_config('lock_timeout', %s, false)", [previous_timeout])


def create_indexes(apps, schema_editor):
    apply_indexes(apps, schema_editor)


def drop_indexes(apps, schema_editor):
    apply_indexes(apps, schema_editor, remove=True)


class Migration(migrations.Migration):
    atomic = False
    dependencies = [('mining_api', '0014_rejected_event')]
    operations = [migrations.SeparateDatabaseAndState(
        database_operations=[migrations.RunPython(create_indexes, drop_indexes)],
        state_operations=[migrations.AddIndex(model_name=name, index=index) for name, index in INDEXES],
    )]
