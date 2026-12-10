"""Destructive fixture creation is restricted to the named disposable Goal F database.

Expansion copies real ingestion row shapes for storage/query planning. Expanded
rows are synthetic database fixtures, NOT authenticated deliveries or load evidence.
"""
import json
import os
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Count, Max, Min
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from mining_api.device_trust import ensure_device_key, sign
from mining_api.ingestion import ingest
from mining_api.management.commands.verify_pilot_delivery import frame
from mining_api.models import (AuditEntry, DeviceAssignment, GatewayRegistration,
    IngestedEvent, LocationObservation, MeasurementReading, Node, Organisation,
    Personnel, SafetyAlert, Site, TelemetryRecord, Zone)


DATABASE = {'HOST': 'compallete-pilot-f-db', 'NAME': 'compallete_pilot_f_capacity',
            'USER': 'pilot_f', 'PORT': '5432'}
MODELS = (IngestedEvent, TelemetryRecord, MeasurementReading, LocationObservation,
          SafetyAlert, AuditEntry)


def guard(expected):
    # No connection, directories, fixtures or output writes before these checks.
    if (os.environ.get('COMPALLETTE_PILOT_F_VERIFICATION') != '1' or
            connection.vendor != 'postgresql' or any(
                str(connection.settings_dict.get(k)) != v for k, v in DATABASE.items())):
        raise CommandError('Only the exact opt-in isolated Goal F capacity database is allowed.')
    try:
        valid = str(uuid.UUID(expected)) == settings.COMPALLETTE_INSTALLATION_ID
    except ValueError:
        valid = False
    if not valid or settings.COMPALLETTE_ALLOW_LEGACY_EVENTS:
        raise CommandError('Explicit installation must match settings; signed v3 only.')
    if settings.COMPALLETTE_DEVICE_KEY_DIR != '/tmp/pilot-f-keys':
        raise CommandError('Use disposable /tmp/pilot-f-keys enrollment only.')
    if MigrationExecutor(connection).migration_plan(
            MigrationExecutor(connection).loader.graph.leaf_nodes()):
        raise CommandError('Apply migrations explicitly in the disposable fixture first.')


def sizes():
    result = {}
    with connection.cursor() as cursor:
        for model in MODELS:
            table = model._meta.db_table
            cursor.execute('SELECT pg_relation_size(%s), pg_indexes_size(%s), pg_total_relation_size(%s)',
                           [table, table, table])
            heap, indexes, total = cursor.fetchone()
            result[model.__name__] = {'rows': model.objects.count(), 'heap_bytes': heap,
                                     'index_bytes': indexes, 'total_bytes': total}
    return result


def clone_rows(model, template_column, overrides):
    """Copy table shape without Python objects proportional to dataset size."""
    quote = connection.ops.quote_name
    fields = model._meta.local_fields
    columns = ', '.join(quote(f.column) for f in fields)
    expressions = ', '.join(overrides.get(f.column, 't.' + quote(f.column)) for f in fields)
    with connection.cursor() as cursor:
        cursor.execute('SELECT DISTINCT template_id FROM pilot_f_map')
        template_ids = tuple(row[0] for row in cursor.fetchall())
    sql = (f'INSERT INTO {quote(model._meta.db_table)} ({columns}) SELECT {expressions} '
           f'FROM {quote(model._meta.db_table)} t JOIN pilot_f_map m '
           f'ON t.{quote(template_column)} = m.template_id '
           f'WHERE t.{quote(template_column)} IN %s')
    with connection.cursor() as cursor:
        cursor.execute(sql, [template_ids])


def expand(node, templates, day):
    """One node/day transaction, bounded temporary mapping, real existing indexes."""
    count = 20160 if node.role == 'WEARABLE' else 2880
    start_ms = int(time.time() * 1000) - (30 - day) * 86400000
    with transaction.atomic(), connection.cursor() as cursor:
        # Fixture-only fast expansion: retain indexes/uniqueness, avoid millions
        # of per-row FK trigger calls. F2 separately proves restored constraints.
        cursor.execute('SET LOCAL session_replication_role = replica')
        cursor.execute('TRUNCATE pilot_f_map')
        cursor.execute('''INSERT INTO pilot_f_map
            SELECT nextval(pg_get_serial_sequence('mining_api_ingestedevent','id')),
                   CASE WHEN %s AND i %% 7 != 0 THEN %s ELSE %s END,
                   %s + i, %s + (i::bigint * 86400000 / %s)
            FROM generate_series(1, %s) i''',
            [node.role == 'WEARABLE', templates[0], templates[1], 1000 + day * count,
             start_ms, count, count])
        clone_rows(IngestedEvent, 'id', {'id': 'm.event_id', 'sequence': 'm.seq',
            'captured_at_ms': 'm.captured_ms', 'capture_uptime_ms': 'm.seq * 1000',
            'received_at': 'to_timestamp(m.captured_ms / 1000.0)'})
        for model, fk in ((TelemetryRecord, 'source_event_id'),
                          (MeasurementReading, 'source_event_id'),
                          (LocationObservation, 'event_id')):
            overrides = {'id': f"nextval(pg_get_serial_sequence('{model._meta.db_table}','id'))",
                         fk: 'm.event_id'}
            if model == TelemetryRecord:
                overrides.update(seq='m.seq', received_at='m.captured_ms',
                                 created_at='to_timestamp(m.captured_ms / 1000.0)')
            elif model == MeasurementReading:
                overrides.update(source_seq='m.seq', received_at='m.captured_ms',
                                 captured_at_ms='m.captured_ms', capture_uptime_ms='m.seq * 1000')
            else:
                overrides.update(captured_at='to_timestamp(m.captured_ms / 1000.0)',
                                 received_at='to_timestamp(m.captured_ms / 1000.0)')
            clone_rows(model, fk, overrides)


def queries(user, site, node):
    client = APIClient()
    client.force_authenticate(user)
    paths = {
        'incidents': f'/api/v1/alerts?site={site.pk}&limit=100',
        'device_registry': f'/api/v1/nodes?site={site.pk}',
        'current_status': f'/api/v1/system/summary?site={site.pk}',
        'measurement_history': f'/api/v1/environment/readings?site={site.pk}&key={node.pk}:temperature_c&page_size=25',
        'device_detail': f'/api/v1/nodes/{node.pk}',
    }
    result = {}
    for name, path in paths.items():
        runs, plans = [], []
        for repeat in range(3):
            started = time.monotonic()
            with CaptureQueriesContext(connection) as captured:
                response = client.get(path, secure=True)
                response.render()
            runs.append({'status': response.status_code, 'elapsed_ms': round((time.monotonic()-started)*1000, 3),
                         'queries': len(captured), 'response_bytes': len(response.content)})
            if repeat == 0:
                with connection.cursor() as cursor:
                    for query in captured.captured_queries:
                        sql = query['sql'].lstrip()
                        if sql.upper().startswith('SELECT'):
                            cursor.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + sql)
                            plans.append(cursor.fetchone()[0])
        result[name] = {'runs': runs, 'plans': plans,
                        'passed': all(r['status'] == 200 and r['elapsed_ms'] <= 1000 for r in runs)}
    return result


def reconcile(nodes, measured):
    expected = {'IngestedEvent': 6220942, 'TelemetryRecord': 5184010,
                'MeasurementReading': 20736040, 'LocationObservation': 6220942,
                'SafetyAlert': 60, 'AuditEntry': 120}
    mismatches = {name: {'expected': value, 'actual': measured[name]['rows']}
                  for name, value in expected.items() if measured[name]['rows'] != value}
    invalid = {}
    with connection.cursor() as cursor:
        for model, fk, sequence in ((TelemetryRecord, 'source_event_id', 'seq'),
                (MeasurementReading, 'source_event_id', 'source_seq'),
                (LocationObservation, 'event_id', None), (SafetyAlert, 'source_event_id', 'seq')):
            table = connection.ops.quote_name(model._meta.db_table)
            condition = 'e.id IS NULL OR t.node_id != e.node_id OR t.site_id IS DISTINCT FROM e.site_id'
            if sequence:
                condition += f' OR t.{sequence} != e.sequence'
            if model in (TelemetryRecord, MeasurementReading):
                condition += " OR e.event_type != 'TELEMETRY'"
            elif model == SafetyAlert:
                condition += " OR e.event_type != 'ALERT'"
            cursor.execute(f'SELECT COUNT(*) FROM {table} t LEFT JOIN mining_api_ingestedevent e '
                           f'ON e.id = t.{fk} WHERE {condition}')
            invalid[model.__name__] = cursor.fetchone()[0]
    progress = {}
    for node in nodes:
        count = 20160 if node.role == 'WEARABLE' else 2880
        rows = node.events.filter(sequence__gt=1000).aggregate(
            count=Count('pk'), distinct=Count('sequence', distinct=True), minimum=Min('sequence'), maximum=Max('sequence'))
        progress[node.pk] = rows == {'count': 30*count, 'distinct': 30*count,
                                    'minimum': 1001, 'maximum': 1000+30*count}
    event_types = dict(IngestedEvent.objects.order_by().values('event_type').annotate(
        total=Count('pk')).values_list('event_type', 'total'))
    channels = dict(MeasurementReading.objects.order_by().values('measurement_key').annotate(
        total=Count('pk')).values_list('measurement_key', 'total'))
    distribution_valid = (event_types == {'TELEMETRY': 5184010, 'HEARTBEAT': 1036812,
                                          'ALERT': 60, 'LOCAL_ACK': 60} and
        channels == dict.fromkeys(('temperature_c', 'humidity_pct', 'pressure_pa', 'gas_resistance_ohm'), 5184010))
    return {'passed': not mismatches and not any(invalid.values()) and all(progress.values()) and distribution_valid,
            'expected_counts': expected, 'count_mismatches': mismatches,
            'invalid_child_event_links': invalid, 'complete_sequence_ranges': progress,
            'event_type_counts': event_types, 'channel_counts': channels,
            'event_and_channel_distributions_valid': distribution_valid}


class Command(BaseCommand):
    help = 'Measure a 30-day structural pilot fixture; exact disposable database only.'

    def add_arguments(self, parser):
        parser.add_argument('--expected-installation', required=True)
        parser.add_argument('--output', required=True)
        parser.add_argument('--measure-existing', action='store_true')
        parser.add_argument('--resume-fixture', action='store_true')

    def handle(self, *args, **options):
        if options['measure_existing'] and options['resume_fixture']:
            raise CommandError('Choose one mode; measurement and expansion cannot be combined.')
        guard(options['expected_installation'])
        output = Path(options['output'])
        if output.exists() or not output.parent.is_dir():
            raise CommandError('Use a fresh output in an existing evidence directory.')
        if options['measure_existing'] or options['resume_fixture']:
            site = Site.objects.get(code='F-CAPACITY')
            user = get_user_model().objects.get(username='f-capacity')
            nodes = list(Node.objects.filter(site=site).order_by('pk'))
            if [node.pk for node in nodes] != [f'F{i:02}' for i in range(12)]:
                raise CommandError('Existing fixture inventory mismatch; no expansion performed.')
            for i, node in enumerate(nodes):
                role = 'WEARABLE' if i < 10 else ('ANCHOR' if i == 10 else 'GATEWAY')
                if (node.hardware_id != f'FHW{i:02}' or node.role != role or
                        node.organisation_id != site.organisation_id or not node.commissioned or
                        node.is_simulated or node.archived):
                    raise CommandError('Existing fixture hardware/role/context mismatch; preserve for inspection.')
            if options['resume_fixture']:
                for node in nodes:
                    node._templates = (node.events.get(sequence=2, event_type='TELEMETRY').pk
                        if node.role == 'WEARABLE' else node.events.get(sequence=1).pk,
                        node.events.get(sequence=1, event_type='HEARTBEAT').pk)
        else:
            if (Node.objects.exists() or IngestedEvent.objects.exists() or
                    get_user_model().objects.exists() or
                    Site.objects.exclude(code='MINING-PILOT', organisation__slug='compallette-operations').exists()):
                raise CommandError('Fixture is not empty; never reset or reuse it.')
            Path(settings.COMPALLETTE_DEVICE_KEY_DIR).mkdir(mode=0o700, exist_ok=True)
            org = Organisation.objects.create(name='F disposable capacity fixture', slug='f-capacity')
            site = Site.objects.create(organisation=org, code='F-CAPACITY', name='F capacity')
            zone = Zone.objects.create(site=site, code='F-ANCHOR', name='F test anchor')
            user = get_user_model().objects.create_user(username='f-capacity', is_staff=True, is_superuser=True)
            nodes = [Node.objects.create(node_id=f'F{i:02}', hardware_id=f'FHW{i:02}',
                role='WEARABLE' if i < 10 else ('ANCHOR' if i == 10 else 'GATEWAY'),
                organisation=org, site=site, commissioned=True, is_simulated=False,
                installation_zone=zone if i >= 10 else None) for i in range(12)]
            gateway = GatewayRegistration.objects.create(node=nodes[-1], site=site,
                active=True, credentials_installed=True, credential_hash='!')
            for node in nodes[:10]:
                person = Personnel.objects.create(organisation=org, site=site, identifier=node.pk,
                    display_name=node.pk, assigned_node=node)
                DeviceAssignment.objects.create(node=node, personnel=person, site=site, started_by=user)
            for node in nodes:
                node._d5_anchor = nodes[10]
                key = ensure_device_key(node.hardware_id, site.pk)
                packet = frame(node, key, 'HEARTBEAT', 1, options['expected_installation'])
                heartbeat = ingest(gateway, json.loads(packet['raw']))['event_id']
                telemetry = heartbeat
                if node.role == 'WEARABLE':
                    packet = frame(node, key, 'TELEMETRY', 2, options['expected_installation'])
                    body = json.loads(json.loads(packet['raw'])['signed_body'])
                    body['payload'].update(hum=48, press=101325, gas_res=90000)
                    packet = {'ver': 3, 'hardware_id': node.hardware_id, **sign(body, key)}
                    telemetry = ingest(gateway, packet)['event_id']
                node._templates = telemetry, heartbeat
            for i in range(120):
                node = nodes[i % 10]
                key = ensure_device_key(node.hardware_id, site.pk)
                kind = 'ALERT' if i < 60 else 'LOCAL_ACK'
                packet = frame(node, key, kind, 20 + i, options['expected_installation'])
                ingest(gateway, json.loads(packet['raw']))
            self._before = sizes()
            self.stdout.write('Real signed template ingestion complete; expanding structural fixtures (not deliveries).')
        if not options['measure_existing']:
            completed = {}
            for node in nodes:
                count = 20160 if node.role == 'WEARABLE' else 2880
                state = node.events.filter(sequence__gt=1000).aggregate(
                    count=Count('pk'), distinct=Count('sequence', distinct=True), minimum=Min('sequence'), maximum=Max('sequence'))
                saved = state['count']
                if (saved % count or saved > count * 30 or state['distinct'] != saved or
                        (saved and (state['minimum'] != 1001 or state['maximum'] != 1000+saved))):
                    raise CommandError('Partial fixture transaction/inventory mismatch; preserve for inspection.')
                completed[node.pk] = saved // count
            with connection.cursor() as cursor:
                cursor.execute('CREATE TEMP TABLE pilot_f_map (event_id bigint, template_id bigint, seq bigint, captured_ms bigint)')
                cursor.execute("SET statement_timeout = '120s'")
            for day in range(30):
                for node in nodes:
                    if day >= completed[node.pk]:
                        expand(node, node._templates, day)
                self.stdout.write(f'Fixture day {day+1}/30 committed', ending='\n')
                self.stdout.flush()
        with connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = '120s'")
            for model in MODELS:
                cursor.execute('ANALYZE ' + connection.ops.quote_name(model._meta.db_table))
        measured = sizes()
        report = {'task': 'F1', 'source_revision': settings.COMPALLETTE_BUILD_REVISION,
            'database_version': connection.pg_version, 'installation_id': options['expected_installation'],
            'fixture_kind': 'REAL_SIGNED_INGESTION_TEMPLATES_THEN_SYNTHETIC_SQL_ROW_EXPANSION',
            'expanded_payload_authentication': 'NOT VERIFIED: copied payload bodies are storage/query fixtures only',
            'expansion_constraints': 'Fixture expansion skips FK triggers transaction-locally; real indexes/unique constraints retained. This is not an ingestion or foreign-key validation benchmark.',
            'workload': {'days': 30, 'wearables': 10, 'telemetry_interval_seconds': 5,
                         'heartbeat_interval_seconds': 30, 'infrastructure_heartbeat_nodes': 2,
                         'expected_expanded_events': 6220800, 'environment_channels_per_telemetry': 4},
            'before': getattr(self, '_before', None), 'after': measured,
            'reconciliation': reconcile(nodes, measured),
            'queries': queries(user, site, nodes[0]),
            'query_acceptance': 'Three isolated in-process HTTPS API calls each <=1000ms; real PostgreSQL, no proxy/network/browser load.',
            'retention_review': 'Review disk/backup headroom and query evidence at 7 days, or 50% allocated database capacity, whichever first. No automatic deletion; keep IngestedEvent deduplication intact.',
            'physical_tests': 'NOT RUN'}
        report['passed'] = report['reconciliation']['passed'] and all(q['passed'] for q in report['queries'].values())
        with output.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, indent=2)
        self.stdout.write(f'Capacity measurement written; passed={report["passed"]}')
        if not report['passed']:
            raise CommandError('Query target failed; retain evidence and investigate before release.')
