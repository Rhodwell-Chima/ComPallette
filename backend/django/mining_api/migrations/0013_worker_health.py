from django.db import migrations, models


def limit_ddl_lock_wait(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute("SET LOCAL lock_timeout = '2s'")


class Migration(migrations.Migration):
    dependencies = [('mining_api', '0012_login_attempt_state')]
    operations = [
        migrations.RunPython(limit_ddl_lock_wait, migrations.RunPython.noop),
        migrations.CreateModel(name='WorkerHealth', fields=[
            ('role', models.CharField(max_length=16, primary_key=True, serialize=False)),
            ('process_id', models.UUIDField()), ('started_at', models.DateTimeField()),
            ('last_loop_at', models.DateTimeField()), ('last_success_at', models.DateTimeField(null=True)),
            ('connected', models.BooleanField(default=False)), ('state', models.CharField(max_length=16)),
            ('error_code', models.CharField(blank=True, max_length=16)), ('metrics', models.JSONField(default=dict)),
        ], options={'constraints': [models.CheckConstraint(
            condition=models.Q(role__in=['mqtt', 'watchdog']), name='worker_health_fixed_roles')]}),
    ]
