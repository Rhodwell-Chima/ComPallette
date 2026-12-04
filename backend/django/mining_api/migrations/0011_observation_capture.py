from django.db import migrations, models


def limit_ddl_lock_wait(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute("SET LOCAL lock_timeout = '2s'")


class Migration(migrations.Migration):
    dependencies = [('mining_api', '0010_event_body_digest')]
    operations = [migrations.RunPython(limit_ddl_lock_wait, migrations.RunPython.noop)]
    for model_name in ('ingestedevent', 'measurementreading'):
        for name, field in (
            ('captured_at_ms', models.BigIntegerField(null=True, blank=True)),
            ('capture_uptime_ms', models.BigIntegerField(null=True, blank=True)),
            ('clock_quality', models.CharField(max_length=16, null=True, blank=True)),
            ('time_quality', models.CharField(max_length=20, null=True, blank=True)),
            ('authenticated', models.BooleanField(null=True, blank=True)),
        ):
            operations.append(migrations.AddField(model_name, name, field))
    operations.append(migrations.AddField('ingestedevent', 'boot_nonce', models.CharField(max_length=32, null=True, blank=True)))
    for name in ('communication_observed_at_ms', 'telemetry_observed_at_ms',
                 'battery_observed_at_ms', 'location_captured_at_ms'):
        operations.append(migrations.AddField('node', name, models.BigIntegerField(null=True, blank=True)))
    operations += [
        migrations.AddField('node', 'location_anchor_id', models.CharField(max_length=32, null=True, blank=True)),
        migrations.AddField('locationobservation', 'anchor_id', models.CharField(max_length=32, null=True, blank=True)),
    ]
