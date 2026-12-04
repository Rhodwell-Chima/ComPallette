from django.db import migrations, models


def limit_ddl_lock_wait(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute("SET LOCAL lock_timeout = '2s'")


class Migration(migrations.Migration):
    dependencies = [('mining_api', '0013_worker_health')]
    operations = [
        migrations.RunPython(limit_ddl_lock_wait, migrations.RunPython.noop),
        migrations.CreateModel(name='RejectedEvent', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('site_id', models.PositiveBigIntegerField()), ('gateway_id', models.PositiveBigIntegerField()),
            ('hardware_id', models.CharField(max_length=32)), ('body_digest', models.CharField(max_length=64)),
            ('reason', models.CharField(max_length=24)), ('transport', models.CharField(max_length=8)),
            ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
        ], options={'indexes': [models.Index(fields=['site_id', '-created_at'], name='rejection_site_time_idx')]}),
    ]
