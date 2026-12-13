"""Opt-in recovery proof against two exact disposable PostgreSQL 16 databases.

The host owns dump/restore, checksums, external configuration and service isolation.
Private baseline/credentials never appear in the public stage report.
"""
import copy
import hashlib
import json
import os
import re
import secrets
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path, PurePosixPath

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from mining_api.access import ROLE_CAPABILITIES, operator_capabilities
from mining_api.device_trust import (device_key, ensure_device_key, read_enrollment_key,
                                     retired_filename, sign, verify)
from mining_api.ingestion import ingest
from mining_api.management.commands.verify_pilot_delivery import frame
from mining_api.models import (Asset, AssetCustody, AuditEntry, DeviceAssignment,
    DeviceCommand, FacilityLayout, GatewayRegistration, IngestedEvent, Level,
    LocationObservation, LoginAttemptState, MeasurementReading, MembershipRole,
    Node, Organisation, Personnel, SafetyAlert, Site, SiteMembership, Structure,
    TelemetryRecord, WorkerHealth, Zone)


DATABASES = {
    'source': {'HOST': 'compallete-pilot-f-db', 'NAME': 'compallete_pilot_f_recovery_source',
               'USER': 'pilot_f', 'PORT': '5432'},
    'target': {'HOST': 'compallete-pilot-f-restore-db', 'NAME': 'compallete_pilot_f_recovery_target',
               'USER': 'pilot_f', 'PORT': '5432'},
}
RECOVERY = Path('/recovery')
RESULTS = Path('/results')
MAX_TABLE_ROWS = 50_000
MAX_EVENTS = 1000


def require(condition, code):
    if not condition:
        raise CommandError(code)


def guard(stage, expected, output):
    """All static refusals precede connections, filesystem reads and writes."""
    require(stage in ('prepare', 'compare', 'smoke', 'snapshot'), 'INVALID_STAGE')
    require(os.environ.get('COMPALLETTE_PILOT_F_VERIFICATION') == '1', 'OPT_IN_REQUIRED')
    require(connection.vendor == 'postgresql', 'POSTGRESQL_REQUIRED')
    roles = [role for role, config in DATABASES.items() if all(
        str(connection.settings_dict.get(key)) == value for key, value in config.items())]
    require(len(roles) == 1, 'DATABASE_CONTEXT_REFUSED')
    role = roles[0]
    require(stage == 'snapshot' or role == ('source' if stage == 'prepare' else 'target'),
            'STAGE_DATABASE_REFUSED')
    try:
        installation = str(uuid.UUID(expected))
    except (ValueError, TypeError, AttributeError):
        raise CommandError('INSTALLATION_REFUSED') from None
    require(installation == expected == settings.COMPALLETTE_INSTALLATION_ID,
            'INSTALLATION_REFUSED')
    require(not settings.COMPALLETTE_ALLOW_LEGACY_EVENTS, 'LEGACY_TRAFFIC_REFUSED')
    require(settings.COMPALLETTE_DEVICE_KEY_DIR == '/recovery/enrollment', 'ENROLLMENT_PATH_REFUSED')
    path = PurePosixPath(output)
    require(path.is_absolute() and path.parent == PurePosixPath(RESULTS.as_posix()) and path.suffix == '.json'
            and path.name not in ('.json', '..json'), 'OUTPUT_PATH_REFUSED')
    return role


def connected_guard(role):
    connection.ensure_connection()
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_database(), current_user, current_setting(\'server_version_num\')::int')
        name, user, version = cursor.fetchone()
    require((name, user) == (DATABASES[role]['NAME'], DATABASES[role]['USER']), 'CONNECTED_CONTEXT_REFUSED')
    require(160000 <= version < 170000, 'POSTGRESQL_16_REQUIRED')
    executor = MigrationExecutor(connection)
    require(not executor.migration_plan(executor.loader.graph.leaf_nodes()), 'PENDING_MIGRATIONS')
    require(any(app == 'mining_api' and name.startswith('0015_')
                for app, name in executor.loader.applied_migrations), 'MIGRATION_0015_REQUIRED')


def check_paths(output):
    for root in (RECOVERY, RESULTS):
        require(root.is_dir() and not root.is_symlink(), 'PROTECTED_MOUNT_REQUIRED')
    require(not output.exists() and not output.is_symlink(), 'OUTPUT_EXISTS')
    for name in ('baseline.json', 'fixture.json', 'enrollment'):
        require(not (RECOVERY / name).is_symlink(), 'PRIVATE_SYMLINK_REFUSED')


def json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (Decimal, uuid.UUID)):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return bytes(value).hex()
    raise TypeError(type(value).__name__)


def canonical(value):
    return json.dumps(value, default=json_default, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False)


def private_write(path, value):
    require(path.parent == RECOVERY and not path.is_symlink(), 'PRIVATE_PATH_REFUSED')
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        stream.write(canonical(value) + '\n')
        stream.flush()
        os.fsync(stream.fileno())


def private_read(name):
    path = RECOVERY / name
    require(path.is_file() and not path.is_symlink(), 'PRIVATE_ARTIFACT_REQUIRED')
    require(path.stat().st_size <= 10_000_000, 'PRIVATE_ARTIFACT_TOO_LARGE')
    return json.loads(path.read_text(encoding='utf-8'))


def rows(cursor, sql, params=None):
    cursor.execute(sql, params)
    return [list(row) for row in cursor.fetchall()]


def catalog(cursor):
    """Names/definitions/ACLs, never OIDs, passwords or server superuser attributes."""
    return {
        'database': rows(cursor, '''SELECT pg_get_userbyid(datdba), datacl::text,
            pg_encoding_to_char(encoding), datcollate, datctype, datlocprovider, daticulocale
            FROM pg_database WHERE datname=current_database()'''),
        'schemas': rows(cursor, "SELECT nspname, pg_get_userbyid(nspowner), nspacl::text FROM pg_namespace WHERE nspname='public'"),
        'owners_grants': rows(cursor, '''SELECT c.relname,c.relkind,pg_get_userbyid(c.relowner),c.relacl::text
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relkind IN ('r','p','S','v','m') ORDER BY c.relname'''),
        'columns': rows(cursor, '''SELECT c.relname,a.attname,format_type(a.atttypid,a.atttypmod),
            a.attnotnull,a.attidentity,a.attgenerated,pg_get_expr(d.adbin,d.adrelid),a.attacl::text
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            JOIN pg_attribute a ON a.attrelid=c.oid
            LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
            WHERE n.nspname='public' AND c.relkind IN ('r','p') AND a.attnum>0 AND NOT a.attisdropped
            ORDER BY c.relname,a.attnum'''),
        'constraints': rows(cursor, '''SELECT c.relname,k.conname,k.contype,k.convalidated,
            pg_get_constraintdef(k.oid),k.condeferrable,k.condeferred
            FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'
            ORDER BY c.relname,k.conname'''),
        'indexes': rows(cursor, '''SELECT c.relname,i.relname,pg_get_indexdef(i.oid),x.indisvalid,x.indisready
            FROM pg_index x JOIN pg_class c ON c.oid=x.indrelid JOIN pg_class i ON i.oid=x.indexrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' ORDER BY c.relname,i.relname'''),
        'default_grants': rows(cursor, '''SELECT pg_get_userbyid(d.defaclrole),n.nspname,d.defaclobjtype,d.defaclacl::text
            FROM pg_default_acl d LEFT JOIN pg_namespace n ON n.oid=d.defaclnamespace
            WHERE n.nspname='public' OR d.defaclnamespace=0 ORDER BY 1,2,3'''),
        'migrations': rows(cursor, 'SELECT app,name,applied FROM public.django_migrations ORDER BY app,name'),
    }


def foreign_key_violations(cursor):
    constraints = rows(cursor, '''SELECT c.relname,k.conname,pn.nspname,p.relname,
        ARRAY(SELECT a.attname FROM unnest(k.conkey) WITH ORDINALITY u(num,ord)
              JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=u.num ORDER BY u.ord),
        ARRAY(SELECT a.attname FROM unnest(k.confkey) WITH ORDINALITY u(num,ord)
              JOIN pg_attribute a ON a.attrelid=p.oid AND a.attnum=u.num ORDER BY u.ord)
        FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_class p ON p.oid=k.confrelid
        JOIN pg_namespace pn ON pn.oid=p.relnamespace WHERE n.nspname='public' AND k.contype='f'
        ORDER BY c.relname,k.conname''')
    invalid = {}
    q = connection.ops.quote_name
    for table, name, parent_schema, parent, child_columns, parent_columns in constraints:
        present = ' AND '.join(f'c.{q(col)} IS NOT NULL' for col in child_columns)
        equal = ' AND '.join(f'p.{q(right)}=c.{q(left)}' for left, right in zip(child_columns, parent_columns))
        cursor.execute(f'SELECT COUNT(*) FROM public.{q(table)} c WHERE {present} AND NOT EXISTS '
                       f'(SELECT 1 FROM {q(parent_schema)}.{q(parent)} p WHERE {equal})')
        invalid[f'{table}.{name}'] = cursor.fetchone()[0]
    require(not any(invalid.values()), 'ORPHANED_FOREIGN_KEY')
    return invalid


def historical_identity(node, site_id):
    """Only offline recovery may open the separately archived enrollment."""
    if node.retired_hardware_id:
        require(node.archived and not node.hardware_id, 'AMBIGUOUS_RETIRED_HARDWARE')
        root = RECOVERY / 'retired'
        require(root.is_dir() and not root.is_symlink(), 'RETIRED_ENROLLMENT_DIRECTORY_REQUIRED')
        hardware = node.retired_hardware_id
        return hardware, read_enrollment_key(root / retired_filename(node.pk), hardware, site_id)
    return node.hardware_id, device_key(node.hardware_id, site_id)


def lineage():
    require(IngestedEvent.objects.count() <= MAX_EVENTS, 'EVENT_CAP_EXCEEDED')
    identities = []
    for event in IngestedEvent.objects.select_related('node', 'gateway', 'assignment_at_receipt', 'capture_assignment').order_by('pk'):
        hardware, key = historical_identity(event.node, event.site_id)
        body = verify(event.payload, key)
        require(body['sender'] == event.node_id and body['hardware_id'] == hardware
                and body['role'] == event.node.role and body['type'] == event.event_type
                and body['seq'] == event.sequence and event.gateway.site_id == event.site_id
                and event.node.site_id == event.site_id, 'EVENT_IDENTITY_MISMATCH')
        require(hashlib.sha256(event.payload['signed_body'].encode('utf-8')).hexdigest() == event.body_digest,
                'SIGNED_BODY_DIGEST_MISMATCH')
        for assignment in (event.assignment_at_receipt, event.capture_assignment):
            require(assignment is None or (assignment.node_id == event.node_id and assignment.site_id == event.site_id),
                    'ASSIGNMENT_LINEAGE_MISMATCH')
        observation = LocationObservation.objects.get(event=event)
        require(observation.node_id == event.node_id and observation.site_id == event.site_id, 'LOCATION_LINEAGE_MISMATCH')
        telemetry = list(TelemetryRecord.objects.filter(source_event=event).order_by('pk'))
        readings = list(MeasurementReading.objects.filter(source_event=event).order_by('pk'))
        alerts = list(SafetyAlert.objects.filter(source_event=event).order_by('pk'))
        require(len(telemetry) == (1 if event.event_type == 'TELEMETRY' else 0)
                and len(alerts) == (1 if event.event_type == 'ALERT' else 0), 'EVENT_CHILD_CARDINALITY_MISMATCH')
        expected_channels = {'temperature_c', 'humidity_pct', 'pressure_pa', 'gas_resistance_ohm'}
        require((len(readings) == 4 and {r.measurement_key for r in readings} == expected_channels)
                if event.event_type == 'TELEMETRY' else not readings, 'MEASUREMENT_CHANNEL_MISMATCH')
        for child in telemetry + readings + alerts:
            seq = child.source_seq if isinstance(child, MeasurementReading) else child.seq
            require(child.node_id == event.node_id and child.site_id == event.site_id and seq == event.sequence,
                    'CHILD_LINEAGE_MISMATCH')
        identities.append([event.pk, event.node_id, event.event_type, event.sequence, event.body_digest,
                           event.assignment_at_receipt_id, event.capture_assignment_id,
                           observation.pk, [r.pk for r in telemetry], [r.pk for r in readings], [r.pk for r in alerts]])
    for model in (Personnel, Asset):
        for entity in model.objects.exclude(assigned_node=None):
            active = DeviceAssignment.objects.get(node=entity.assigned_node, ended_at=None)
            require(getattr(active, 'personnel_id' if model == Personnel else 'asset_id') == entity.pk
                    and active.site_id == entity.site_id == entity.assigned_node.site_id, 'ACTIVE_BINDING_MISMATCH')
    for custody in AssetCustody.objects.select_related('asset', 'personnel'):
        require(custody.site_id == custody.asset.site_id == custody.personnel.site_id, 'CUSTODY_SITE_MISMATCH')
    return identities


def enrollment_snapshot():
    root = RECOVERY / 'enrollment'
    require(root.is_dir() and not root.is_symlink(), 'ENROLLMENT_DIRECTORY_REQUIRED')
    nodes = list(Node.objects.order_by('pk'))
    require(len(nodes) <= 16 and all(n.hardware_id or n.retired_hardware_id for n in nodes), 'DEVICE_INVENTORY_REFUSED')
    expected = {f'{node.hardware_id}.json' for node in nodes if node.hardware_id}
    require({p.name for p in root.iterdir()} == expected, 'ENROLLMENT_INVENTORY_MISMATCH')
    retired = RECOVERY / 'retired'
    archived = {retired_filename(n.pk) for n in nodes if n.retired_hardware_id}
    if archived or retired.exists() or retired.is_symlink():
        require(retired.is_dir() and not retired.is_symlink()
                and {p.name for p in retired.iterdir()} == archived, 'RETIRED_INVENTORY_MISMATCH')
    result = {}
    for node in nodes:
        historical_identity(node, node.site_id)
        if node.retired_hardware_id:
            path = RECOVERY / 'retired' / retired_filename(node.pk)
        else:
            path = root / f'{node.hardware_id}.json'
        require(path.is_file() and not path.is_symlink(), 'ENROLLMENT_FILE_REFUSED')
        name = 'retired/' + path.name if node.retired_hardware_id else path.name
        result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def snapshot(*, in_preparation=False):
    """Frozen small fixture only; sequences require the host's no-writers freeze."""
    with transaction.atomic(), connection.cursor() as cursor:
        if not in_preparation:
            cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        cursor.execute("SET LOCAL TIME ZONE 'UTC'")
        cursor.execute("SET LOCAL search_path = public, pg_catalog")
        tables = {}
        q = connection.ops.quote_name
        for (table,) in rows(cursor, "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"):
            cursor.execute(f'SELECT COUNT(*) FROM public.{q(table)}')
            count = cursor.fetchone()[0]
            require(count <= MAX_TABLE_ROWS, 'TABLE_CAP_EXCEEDED')
            primary = [r[0] for r in rows(cursor, '''SELECT a.attname FROM pg_index i
                CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY u(num,ord)
                JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=u.num
                WHERE i.indrelid=%s::regclass AND i.indisprimary ORDER BY u.ord''', [f'public.{q(table)}'])]
            order = ','.join('t.' + q(col) for col in primary) or 'to_jsonb(t)::text COLLATE "C"'
            cursor.execute(f'SELECT to_jsonb(t)::text FROM public.{q(table)} t ORDER BY {order}')
            digest = hashlib.sha256()
            for (encoded,) in cursor.fetchall():
                digest.update((canonical(json.loads(encoded)) + '\n').encode('utf-8'))
            tables[table] = {'rows': count, 'primary_key': primary, 'digest': digest.hexdigest()}
        sequences = {}
        for sequence, start, increment, maximum, minimum, cache, cycle in rows(cursor, '''SELECT sequencename,
            start_value,increment_by,max_value,min_value,cache_size,cycle FROM pg_sequences
            WHERE schemaname='public' ORDER BY sequencename'''):
            cursor.execute(f'SELECT last_value,is_called FROM public.{q(sequence)}')
            sequences[sequence] = {'definition': [start, increment, maximum, minimum, cache, cycle],
                                   'state': list(cursor.fetchone())}
        result = {'format': 1, 'installation_id': settings.COMPALLETTE_INSTALLATION_ID,
                  'build_revision': settings.COMPALLETTE_BUILD_REVISION, 'tables': tables,
                  'application_secret_digest': hashlib.sha256(settings.SECRET_KEY.encode()).hexdigest(),
                  'sequences': sequences, 'catalog': catalog(cursor),
                  'foreign_keys': foreign_key_violations(cursor), 'lineage': lineage(),
                  'enrollment': enrollment_snapshot()}
        return json.loads(canonical(result))


def differences(expected, actual):
    """Return bounded paths, never row values, secrets or private hashes."""
    result = []
    for section in sorted(set(expected) | set(actual)):
        if expected.get(section) != actual.get(section):
            if section in ('tables', 'sequences', 'catalog', 'enrollment'):
                left, right = expected.get(section, {}), actual.get(section, {})
                result.extend(f'{section}.{name}' for name in sorted(set(left) | set(right))
                              if left.get(name) != right.get(name))
            else:
                result.append(section)
    return result


def comparison_differences(expected, actual):
    """Compare copies; PostgreSQL deparser CHECK spelling is not byte stable.

Only CHECK expression text is replaced by the target PostgreSQL planner's
root Output. This is representation normalization, not a general logical
equivalence prover. Raw private snapshots and all other catalog fields remain
unchanged, including validation, deferral, and CHECK inheritance attributes.
Archived seven-column constraint rows remain supported without rewriting them.
"""
    left, right = copy.deepcopy(expected), copy.deepcopy(actual)
    cache = {}
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        cursor.execute('SET LOCAL search_path = public, pg_catalog')
        for value in (left, right):
            for constraint in value.get('catalog', {}).get('constraints', []):
                if constraint[2] != 'c':
                    continue
                table, definition = constraint[0], constraint[4]
                # pg_get_constraintdef emits a parenthesized CHECK expression
                # followed only by these attributes. PostgreSQL parses the
                # complete expression; we do not rewrite casts or operators.
                match = re.fullmatch(r'CHECK\s+(\(.*\))(?P<inherit>\s+NO INHERIT)?'
                                     r'(?P<invalid>\s+NOT VALID)?', definition, re.DOTALL)
                require(match is not None, 'CHECK_DEFINITION_UNSUPPORTED')
                expression = match.group(1)
                key = (table, expression)
                if key not in cache:
                    cursor.execute('EXPLAIN (VERBOSE, FORMAT JSON, COSTS FALSE) '
                                   f'SELECT ({expression}) AS check_value '
                                   f'FROM public.{connection.ops.quote_name(table)} LIMIT 0')
                    plan = cursor.fetchone()[0]
                    if isinstance(plan, str):
                        plan = json.loads(plan)
                    output = plan[0]['Plan'].get('Output')
                    require(isinstance(output, list) and len(output) == 1, 'CHECK_PLAN_OUTPUT_REQUIRED')
                    cache[key] = output
                constraint[4] = {'postgresql_root_output': cache[key],
                                 'no_inherit': bool(match.group('inherit')),
                                 'not_valid': bool(match.group('invalid'))}
    return differences(left, right)


def make_frame(node, kind, sequence, *, cleared_sequence=5, historical=False):
    key = device_key(node.hardware_id, node.site_id)
    packet = json.loads(frame(node, key, kind, sequence, settings.COMPALLETTE_INSTALLATION_ID,
                              historical=historical, cleared_sequence=cleared_sequence)['raw'])
    if kind == 'TELEMETRY':
        body = json.loads(packet['signed_body'])
        body['payload'].update(hum=48, press=101325, gas_res=90000)
        packet = {'ver': 3, 'hardware_id': node.hardware_id, **sign(body, key)}
    return packet


def prepare_fixture():
    require(not get_user_model().objects.exists() and not Node.objects.exists()
            and not IngestedEvent.objects.exists(), 'FRESH_DATABASE_REQUIRED')
    require(not Site.objects.exclude(code='MINING-PILOT', organisation__slug='compallette-operations').exists(),
            'FOREIGN_SITE_REFUSED')
    for model in apps.get_app_config('mining_api').get_models():
        if model not in (Organisation, Site, FacilityLayout):
            require(not model.objects.exists(), 'EXISTING_APPLICATION_DATA_REFUSED')
    require(not (RECOVERY / 'baseline.json').exists() and not (RECOVERY / 'fixture.json').exists(),
            'PRIVATE_ARTIFACT_EXISTS')
    key_root = RECOVERY / 'enrollment'
    require(not key_root.exists() or (key_root.is_dir() and not any(key_root.iterdir())), 'EXISTING_ENROLLMENT_REFUSED')
    key_root.mkdir(mode=0o700, exist_ok=True)
    password = 'F2-disposable-' + secrets.token_urlsafe(24)
    credential = secrets.token_urlsafe(32)
    with transaction.atomic():
        site = Site.objects.select_related('organisation').get(code='MINING-PILOT', organisation__slug='compallette-operations')
        org = site.organisation
        other = Site.objects.create(organisation=org, code='F2-DENIED', name='F2 denied site')
        structure = Structure.objects.create(site=site, name='F2 structure')
        level = Level.objects.create(structure=structure, name='F2 level')
        zone = Zone.objects.create(site=site, level=level, code='F2-ZONE', name='F2 physical anchor zone')
        accounts = {}
        for role in MembershipRole.values:
            user = get_user_model().objects.create_user(username='f2-' + role.lower(), password=password)
            SiteMembership.objects.create(user=user, organisation=org, site=site, role=role)
            accounts[role] = {'username': user.username, 'password': password, 'id': user.pk}
        admin = get_user_model().objects.create_superuser(username='f2-admin', password=password)
        viewer = get_user_model().objects.get(pk=accounts['VIEWER']['id'])
        LoginAttemptState.objects.create(user=viewer, failed_attempts=1)
        nodes = {}
        for suffix, role in (('GW', 'GATEWAY'), ('ANCHOR', 'ANCHOR'), ('WEAR', 'WEARABLE'), ('ASSET', 'WEARABLE')):
            node = Node.objects.create(node_id='F2-' + suffix, hardware_id='F2HW-' + suffix,
                role=role, organisation=org, site=site, commissioned=True, is_simulated=False,
                installation_zone=zone if role != 'WEARABLE' else None)
            ensure_device_key(node.hardware_id, site.pk)
            nodes[suffix] = node
        gateway = GatewayRegistration.objects.create(node=nodes['GW'], site=site, active=True,
            credentials_installed=True, credential_hash=make_password(credential))
        person = Personnel.objects.create(organisation=org, site=site, identifier='F2-PERSON',
            display_name='F2 wearer', user=viewer, operational_role='UNDERGROUND_MINER', assigned_node=nodes['WEAR'])
        custodian = Personnel.objects.create(organisation=org, site=site, identifier='F2-CUSTODIAN', display_name='F2 custodian')
        asset = Asset.objects.create(organisation=org, site=site, identifier='F2-ASSET', name='F2 equipment', assigned_node=nodes['ASSET'])
        now = timezone.now()
        old = DeviceAssignment.objects.create(node=nodes['WEAR'], asset=asset, site=site,
            started_by=admin, ended_by=admin, ended_at=now+timedelta(minutes=1), reason='F2 prior asset binding')
        DeviceAssignment.objects.filter(pk=old.pk).update(started_at=now-timedelta(hours=2), ended_at=now-timedelta(hours=1))
        active = DeviceAssignment.objects.create(node=nodes['WEAR'], personnel=person, site=site, started_by=admin)
        DeviceAssignment.objects.filter(pk=active.pk).update(started_at=now-timedelta(hours=1))
        asset_assignment = DeviceAssignment.objects.create(node=nodes['ASSET'], asset=asset, site=site, started_by=admin)
        DeviceAssignment.objects.filter(pk=asset_assignment.pk).update(started_at=now-timedelta(hours=1))
        old_custody = AssetCustody.objects.create(asset=asset, personnel=person, site=site,
            started_by=admin, ended_by=admin, ended_at=now+timedelta(minutes=1))
        AssetCustody.objects.filter(pk=old_custody.pk).update(started_at=now-timedelta(hours=1), ended_at=now-timedelta(minutes=30))
        AssetCustody.objects.create(asset=asset, personnel=custodian, site=site, started_by=admin)
        for node in nodes.values():
            node._d5_anchor = nodes['ANCHOR']
            ingest(gateway, make_frame(node, 'HEARTBEAT', 1))
        for suffix in ('WEAR', 'ASSET'):
            node = nodes[suffix]
            for sequence in (2, 3, 4):
                ingest(gateway, make_frame(node, 'TELEMETRY', sequence, historical=sequence == 2))
        priority = make_frame(nodes['WEAR'], 'ALERT', 5)
        receipt = ingest(gateway, priority)
        ingest(gateway, make_frame(nodes['WEAR'], 'ALERT', 6))
        ingest(gateway, make_frame(nodes['WEAR'], 'LOCAL_ACK', 7))
        AuditEntry.objects.create(actor_user=admin, actor=admin.username, site=site,
            timestamp=int(now.timestamp()*1000), action='F2_FIXTURE', metadata={'assignment': active.pk})
        DeviceCommand.objects.create(gateway=gateway, node=nodes['WEAR'], actor=admin, kind='DIAGNOSTIC',
            state='DEVICE_CONFIRMED', expires_at=now-timedelta(minutes=1), payload={'fixture': True})
        for role in ('mqtt', 'watchdog'):
            WorkerHealth.objects.create(role=role, process_id=uuid.uuid4(), started_at=now,
                last_loop_at=now, last_success_at=now, connected=False, state='STOPPED', metrics={'fixture': True})
    return {'format': 1, 'installation_id': settings.COMPALLETTE_INSTALLATION_ID,
            'admin': {'username': admin.username, 'password': password, 'id': admin.pk},
            'viewer': accounts['VIEWER'], 'accounts': accounts, 'site_id': site.pk, 'denied_site_id': other.pk,
            'gateway': {'id': gateway.pk, 'node_id': gateway.node_id, 'hardware_id': gateway.node.hardware_id,
                        'site_id': site.pk, 'credential': credential},
            'wearable': {'node_id': nodes['WEAR'].pk, 'hardware_id': nodes['WEAR'].hardware_id, 'site_id': site.pk},
            'priority_frame': priority, 'priority_receipt': receipt}


def compare_baseline():
    baseline = private_read('baseline.json')
    actual = snapshot()
    mismatches = comparison_differences(baseline, actual)
    require(not mismatches, 'BASELINE_MISMATCH:' + ','.join(mismatches[:30]))
    return actual


@transaction.atomic
def smoke(fixture):
    """Starts only after a fresh exact comparison; expected mutations are target-only."""
    require(fixture['installation_id'] == settings.COMPALLETTE_INSTALLATION_ID, 'FIXTURE_INSTALLATION_MISMATCH')
    host = next((host for host in settings.ALLOWED_HOSTS if host and not host.startswith(('*', '.'))), None)
    require(host is not None, 'EXPLICIT_TEST_HOST_REQUIRED')
    headers = {'HTTP_HOST': host, 'HTTP_ORIGIN': 'https://' + host}
    checks = {}
    with override_settings(DEBUG=False):
        client = APIClient(enforce_csrf_checks=True)
        csrf = client.get('/api/v1/auth/csrf', secure=True, **headers)
        require(csrf.status_code == 200, 'CSRF_FETCH_FAILED')
        login = {key: fixture['viewer'][key] for key in ('username', 'password')}
        require(client.post('/api/v1/auth/session', login, format='json', secure=True, **headers).status_code == 403,
                'LOGIN_WITHOUT_CSRF_NOT_REFUSED')
        token = csrf.json()['csrfToken']
        response = client.post('/api/v1/auth/session', login, format='json', secure=True,
                               HTTP_X_CSRFTOKEN=token, **headers)
        require(response.status_code == 200 and response.json()['authenticated'], 'RESTORED_LOGIN_FAILED')
        checks['csrf_enforced_restored_login'] = True
        require(client.get('/api/v1/nodes', {'site': fixture['site_id']}, secure=True, **headers).status_code == 200,
                'AUTHORIZED_SITE_FAILED')
        require(client.get('/api/v1/nodes', {'site': fixture['denied_site_id']}, secure=True, **headers).status_code == 404,
                'CROSS_SITE_NOT_REFUSED')
        checks['site_isolation'] = True
        site = Site.objects.get(pk=fixture['site_id'])
        for role, account in fixture['accounts'].items():
            user = get_user_model().objects.get(pk=account['id'])
            require(set(operator_capabilities(user, site)) == ROLE_CAPABILITIES[role], 'RESTORED_CAPABILITY_MISMATCH')
        checks['six_role_capabilities'] = True
        device = APIClient(enforce_csrf_checks=True)
        gateway_headers = {**headers, 'HTTP_X_GATEWAY_ID': fixture['gateway']['node_id'],
                           'HTTP_X_API_KEY': fixture['gateway']['credential']}
        priority = fixture['priority_frame']
        original = fixture['priority_receipt']
        before_events, before_alerts = IngestedEvent.objects.count(), SafetyAlert.objects.count()
        response = device.post('/api/v1/events', priority, format='json', secure=True, **gateway_headers)
        require(response.status_code == 200, 'DUPLICATE_REPLAY_FAILED')
        duplicate = response.json()
        require(duplicate.get('deduplicated') is True and duplicate.get('recorded') is False
                and all(duplicate.get(key) == original[key] for key in
                        ('event_id', 'alert_id', 'body_digest', 'persistence_receipt'))
                and IngestedEvent.objects.count() == before_events and SafetyAlert.objects.count() == before_alerts,
                'DUPLICATE_IDENTITY_MISMATCH')
        checks['original_signed_receipt_recovered'] = True
        event_before = IngestedEvent.objects.get(pk=original['event_id'])
        alert_before = list(SafetyAlert.objects.filter(pk=original['alert_id']).values())
        body = json.loads(priority['signed_body'])
        body['payload']['details'] = 'F2 intentional identity conflict'
        node = Node.objects.get(pk=fixture['wearable']['node_id'])
        changed = {'ver': 3, 'hardware_id': node.hardware_id,
                   **sign(body, device_key(node.hardware_id, node.site_id))}
        response = device.post('/api/v1/events', changed, format='json', secure=True, **gateway_headers)
        require(response.status_code == 409 and response.json().get('error_code') == 'IDENTITY_CONFLICT',
                'CHANGED_IDENTITY_NOT_REFUSED')
        current = IngestedEvent.objects.get(pk=original['event_id'])
        require(current.payload == event_before.payload and current.body_digest == event_before.body_digest
                and list(SafetyAlert.objects.filter(pk=original['alert_id']).values()) == alert_before,
                'ORIGINAL_EVENT_OVERWRITTEN')
        checks['changed_body_refused_without_overwrite'] = True
        fresh = make_frame(node, 'ALERT', 100)
        path = RECOVERY / 'enrollment' / f'{node.hardware_id}.json'
        held = path.with_name('.' + path.name + '.f2-missing')
        require(not held.exists() and not held.is_symlink(), 'MISSING_KEY_TEST_PATH_OCCUPIED')
        original_bytes = path.read_bytes()
        path.rename(held)
        try:
            response = device.post('/api/v1/events', fresh, format='json', secure=True, **gateway_headers)
            require(response.status_code in (401, 403) and IngestedEvent.objects.count() == before_events,
                    'MISSING_ENROLLMENT_NOT_REFUSED')
        finally:
            require(not path.exists() and not path.is_symlink(), 'ENROLLMENT_RESTORE_PATH_OCCUPIED')
            held.rename(path)
        require(path.read_bytes() == original_bytes, 'ENROLLMENT_BYTES_CHANGED')
        checks['missing_enrollment_failed_closed_and_restored'] = True
        old_max = IngestedEvent.objects.order_by('-pk').values_list('pk', flat=True).first()
        response = device.post('/api/v1/events', fresh, format='json', secure=True, **gateway_headers)
        require(response.status_code == 200, 'FRESH_EVENT_FAILED')
        result = response.json()
        require(result.get('recorded') is True and result.get('deduplicated') is False
                and result['event_id'] > old_max and IngestedEvent.objects.count() == before_events+1
                and SafetyAlert.objects.count() == before_alerts+1, 'FRESH_EVENT_OR_SEQUENCE_FAILED')
        checks['fresh_event_and_restored_sequence'] = True
    return checks


class Command(BaseCommand):
    help = 'Guarded, private-fixture PostgreSQL 16 backup/restore verification stages.'
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--stage', required=True, choices=('prepare', 'compare', 'smoke', 'snapshot'))
        parser.add_argument('--expected-installation', required=True)
        parser.add_argument('--output', required=True)

    def handle(self, *args, **options):
        stage = options['stage']
        role = guard(stage, options['expected_installation'], options['output'])
        output = Path(options['output'])
        check_paths(output)
        connected_guard(role)
        report = {'task': 'F2', 'stage': stage, 'database_role': role,
                  'environment': DATABASES[role], 'installation_id': options['expected_installation'],
                  'build_revision': settings.COMPALLETTE_BUILD_REVISION, 'postgresql_major': 16,
                  'passed': False, 'scope': 'Disposable synthetic recovery fixture only; no deployment or live-data claim.',
                  'artifacts': {'baseline': '/recovery/baseline.json', 'fixture': '/recovery/fixture.json'},
                  'external_configuration_and_dump_integrity': 'HOST_ORCHESTRATION_RESPONSIBILITY'}
        if stage in ('compare', 'smoke'):
            report['check_definition_comparison'] = (
                'CHECK expressions use target PostgreSQL 16 EXPLAIN root Output equality; '
                'raw CHECK DDL byte equality is not required. Validation/deferral/inheritance '
                'attributes and all non-CHECK constraints remain exact. Original private snapshots are preserved.')
        failure = None
        try:
            if stage == 'prepare':
                # A fixture, snapshot, or artifact error rolls back ALL model
                # creation. Private files/consumed sequence values are retained
                # for inspection; this command never resets or deletes them.
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                    fixture = prepare_fixture()
                    baseline = snapshot(in_preparation=True)
                    private_write(RECOVERY / 'fixture.json', fixture)
                    private_write(RECOVERY / 'baseline.json', baseline)
                report['table_counts'] = {name: item['rows'] for name, item in baseline['tables'].items()}
            elif stage == 'compare':
                baseline = compare_baseline()
                report['table_counts'] = {name: item['rows'] for name, item in baseline['tables'].items()}
                report['exact_data_sequences_enrollment_and_other_catalog_match'] = True
            elif stage == 'smoke':
                compare_baseline()  # No login/session/ingestion writes before equality.
                report['pre_smoke_comparison_passed'] = True
                report['checks'] = smoke(private_read('fixture.json'))
                report['expected_mutations'] = 'Target sessions/login security, rejection evidence, and one fresh alert event.'
                report['transaction_scope'] = ('Smoke row writes commit together before this report. In-process APIClient '
                    'and on_commit callbacks do not prove physical receipt delivery. PostgreSQL sequences do not roll back.')
            else:
                baseline = snapshot()
                name = 'snapshot-' + output.name
                private_write(RECOVERY / name, baseline)
                report['artifacts']['snapshot'] = '/recovery/' + name
                report['table_counts'] = {name: item['rows'] for name, item in baseline['tables'].items()}
            report['passed'] = True
        except Exception as error:
            # No exception messages/SQL/response bodies containing private values.
            failure = error
            report['failure_type'] = type(error).__name__
            if isinstance(error, CommandError):
                report['failure_code'] = str(error).split(':', 1)[0]
                if str(error).startswith('BASELINE_MISMATCH:'):
                    report['mismatches'] = str(error).split(':', 1)[1].split(',')[:30]
        with output.open('x', encoding='utf-8') as stream:
            stream.write(canonical(report) + '\n')
        self.stdout.write(canonical(report))
        if failure:
            raise CommandError('F2_STAGE_FAILED; inspect bounded stage report; private artifacts preserved.') from None
