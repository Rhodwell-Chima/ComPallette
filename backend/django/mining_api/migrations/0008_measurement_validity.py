from django.db import migrations, models


def limit_ddl_lock_wait(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute("SET LOCAL lock_timeout = '2s'")


class Migration(migrations.Migration):
    dependencies = [('mining_api', '0007_personnel_operational_role')]

    # Additive nullable metadata and DROP NOT NULL only. No historical data rewrite.
    # Reversing after new NULL readings exist requires restoration of the coherent
    # prior database/application set; inventing zero values is not a rollback.
    operations = [
        migrations.RunPython(limit_ddl_lock_wait, migrations.RunPython.noop),
        migrations.AddField('node', 'sensor_health', models.JSONField(null=True, blank=True)),
        migrations.AddField('measurementreading', 'quality', models.JSONField(null=True, blank=True)),
        migrations.AlterField('node', 'battery_v', models.FloatField(null=True, blank=True)),
        migrations.AlterField('node', 'latest_co', models.FloatField(null=True, blank=True)),
        migrations.AlterField('node', 'latest_temp', models.FloatField(null=True, blank=True)),
        migrations.AlterField('node', 'latest_hum', models.FloatField(null=True, blank=True)),
        migrations.AlterField('telemetryrecord', 'co_ppm', models.FloatField(null=True, blank=True)),
        migrations.AlterField('telemetryrecord', 'temp_c', models.FloatField(null=True, blank=True)),
        migrations.AlterField('telemetryrecord', 'humidity_pct', models.FloatField(null=True, blank=True)),
        migrations.AlterField('telemetryrecord', 'battery_v', models.FloatField(null=True, blank=True)),
    ]
