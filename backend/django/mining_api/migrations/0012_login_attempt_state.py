from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def limit_ddl_lock_wait(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute("SET LOCAL lock_timeout = '2s'")


class Migration(migrations.Migration):
    dependencies = [
        ('mining_api', '0011_observation_capture'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.RunPython(limit_ddl_lock_wait, migrations.RunPython.noop),
        migrations.CreateModel(
            name='LoginAttemptState',
            fields=[
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                    primary_key=True, related_name='login_attempt_state', serialize=False,
                    to=settings.AUTH_USER_MODEL)),
                ('failed_attempts', models.PositiveSmallIntegerField(default=0)),
                ('locked_until', models.DateTimeField(blank=True, null=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={'constraints': [models.CheckConstraint(
                condition=models.Q(failed_attempts__lte=5), name='login_failures_at_most_five')]},
        ),
    ]
