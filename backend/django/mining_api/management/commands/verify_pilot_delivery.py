"""Opt-in host simulator against the real TLS broker, worker and isolated PostgreSQL."""
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Q
from django.test import override_settings

from mining_api.device_trust import ensure_device_key, sign, verify
from mining_api.models import GatewayRegistration, IngestedEvent, Node, Organisation, SafetyAlert, Site, Zone


DATABASE = {'NAME': 'compallete_pilot_verification', 'HOST': 'compallete-pilot-verification-db',
            'USER': 'pilot_test', 'PORT': '5432'}
PREFIX = 'compallette/v1/gateways/GW-VERIFY/'


def environment_channels(config):
    """Keep historical workloads unchanged unless four BME channels are explicit."""
    workload = config.get('workload', {})
    if not isinstance(workload, dict):
        raise CommandError('Fixture workload must be an object.')
    channels = workload.get('environment_channels', 1)
    if type(channels) is not int or channels not in (1, 4):
        raise CommandError('Fixture workload.environment_channels must be integer 1 or 4.')
    return channels


def guard(config, expected_installation, database=connection):
    """Static checks precede even opening a database connection."""
    environment_channels(config)
    if database.vendor != 'postgresql' or any(
            str(database.settings_dict.get(k)) != v for k, v in DATABASE.items()):
        raise CommandError('Only the exact isolated PostgreSQL fixture host/name/user/port is allowed.')
    expected = str(uuid.UUID(expected_installation))
    if (expected != config['guards']['installation_id'] or
            expected != settings.COMPALLETTE_INSTALLATION_ID or settings.COMPALLETTE_ALLOW_LEGACY_EVENTS):
        raise CommandError('Installation must match the explicit argument, fixture configuration and settings; v3 only.')
    if (settings.COMPALLETTE_DEVICE_KEY_DIR != '/tmp/d5-keys' or
            os.environ.get('MQTT_HOST') != 'localhost' or os.environ.get('MQTT_PORT') != '8883' or
            os.environ.get('MQTT_USERNAME') != 'compallette-ingestion' or
            os.environ.get('MQTT_CA_FILE') != '/verification/server.crt' or
            os.environ.get('MQTT_PASSWORD_FILE') != '/verification/worker-password' or
            config['broker']['gateway_username'] != 'GW-VERIFY' or
            not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', config['run_id'])):
        raise CommandError('Use the prepared localhost TLS fixture and temporary device-key root.')
    database.ensure_connection()
    with database.cursor() as cursor:
        cursor.execute('SELECT current_database(), current_user')
        if tuple(cursor.fetchone()) != (DATABASE['NAME'], DATABASE['USER']):
            raise CommandError('Connected PostgreSQL context differs from the isolated fixture.')
    executor = MigrationExecutor(database)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        raise CommandError('Fixture migrations are missing; parent must apply them externally after isolation checks.')


def percentile95(values):
    return sorted(values)[math.ceil(len(values) * .95) - 1] if values else None


def classify_worker_output(lines):
    """Accept only the fixed processing-log schema; never expose arbitrary text."""
    from mining_api.ingestion_diagnostics import EVENTS, KINDS, REASONS, TRANSPORTS
    counters = Counter()
    for line in lines:
        prefix = line.split(':', 1)[0]
        if prefix in ('Rejected MQTT packet', 'MQTT batch deferred', 'MQTT cycle deferred'):
            counters[prefix] += 1
            continue
        try:
            value = json.loads(line)
        except ValueError:
            value = None
        valid = (isinstance(value, dict) and set(value) == {
            'component', 'schema', 'event', 'transport', 'kind', 'elapsed_ms', 'amount', 'scope', 'reason'}
            and value['component'] == 'pilot_ingestion' and type(value['schema']) is int and value['schema'] == 1
            and value['event'] in EVENTS and value['transport'] in TRANSPORTS and value['kind'] in KINDS
            and (value['elapsed_ms'] is None or type(value['elapsed_ms']) is int and value['elapsed_ms'] >= 0)
            and type(value['amount']) is int and value['amount'] > 0
            and value['scope'] == 'SINCE_PROCESS_START' and (value['reason'] is None or value['reason'] in REASONS))
        counters['processing_log_lines' if valid else 'unexpected_output_lines'] += 1
    return counters


def frame(node, key, event_type, sequence, installation, *, historical=False, cleared_sequence=1):
    captured = int(time.time() * 1000) - (1800000 if historical else 0)
    payload = {'heap': 100000, 'batt': 4.1} if event_type == 'HEARTBEAT' else {'temp': 22, 'batt': 4.1, 'sim': False}
    if event_type == 'TELEMETRY' and getattr(node, '_d5_environment_channels', 1) == 4:
        payload.update(hum=48, press=101325, gas_res=90000)
    if event_type == 'ALERT':
        payload = {'severity': 'CRITICAL', 'code': 'PANIC_SOS', 'details': 'Isolated D5 host simulator', 'val': 1}
    elif event_type == 'LOCAL_ACK':
        payload = {'cleared': 1, 'held_ms': 2000, 'cleared_event_sequences': [cleared_sequence]}
    body = {'ver': 3, 'installation_id': installation, 'hardware_id': node.hardware_id,
            'sender': node.pk, 'role': node.role, 'boot_nonce': 'd' * 32, 'type': event_type,
            'seq': sequence, 'zone': 'UNASSIGNED', 'uptime': sequence * 1000,
            'capture_uptime_ms': sequence * 1000, 'captured_at_ms': captured,
            'clock_quality': 'SIGNED_SYNC', 'payload': payload}
    anchor = getattr(node, '_d5_anchor', None)
    if anchor:
        if node.role == 'WEARABLE':
            body['anchor'] = {'id': anchor.pk, 'zone': anchor.installation_zone.code, 'hop': 1, 'state': 'CURRENT'}
        else:
            body['zone'] = anchor.installation_zone.code
    signed = sign(body, key)
    raw = json.dumps({'ver': 3, 'hardware_id': node.hardware_id, **signed}, separators=(',', ':')).encode()
    if event_type in ('ALERT', 'LOCAL_ACK'):
        if len(raw) > 2048:
            raise CommandError('Fixture frame exceeds the wire limit.')
        raw = raw.ljust(2048, b' ')  # Pad the outer JSON, never the authenticated body/schema.
    return {'identity': (node.pk, event_type, sequence), 'hardware': node.hardware_id, 'key': key,
            'installation': installation, 'raw': raw,
            'digest': hashlib.sha256(signed['signed_body'].encode()).hexdigest()}


def validate_receipt(event, data):
    node, kind, seq = event['identity']
    expected = {'node_id': node, 'event_type': kind, 'seq': seq, 'installation_id': event['installation'],
                'body_digest': event['digest'], 'status': 'ok'}
    if (any(data.get(k) != v for k, v in expected.items()) or
            type(data.get('event_id')) is not int or data['event_id'] <= 0 or
            type(data.get('recorded')) is not bool or type(data.get('deduplicated')) is not bool or
            data['recorded'] == data['deduplicated']):
        raise ValueError('Receipt identity or persistence outcome mismatch.')
    if kind == 'ALERT' and (type(data.get('alert_id')) is not int or data['alert_id'] <= 0):
        raise ValueError('Missing incident identity.')
    if kind in ('ALERT', 'LOCAL_ACK'):
        proof = data['persistence_receipt']
        body = verify(proof, event['key'])
        if proof.get('hardware_id') != event['hardware'] or body != {
                'kind': 'PERSISTENCE_RECEIPT', 'status': 'PERSISTED',
                'installation_id': event['installation'], 'hardware_id': event['hardware'],
                'sender': node, 'event_type': kind, 'seq': seq, 'body_digest': event['digest']}:
            raise ValueError('Signed persistence proof mismatch.')
    return (data['event_id'], data.get('alert_id'), data['body_digest'], data.get('persistence_receipt'))


class Probe:
    def __init__(self, client, worker, devices, installation):
        self.client, self.worker, self.devices, self.installation = client, worker, devices, installation
        self.events, self.receipts, self.originals = {}, {}, {}
        self.sequences, self.attempts, self.metrics = Counter(), {}, Counter()
        self.pending, self.last_alerts = {}, {}
        self.priority_waiting = False
        self.next_retry = 0
        self.wearable_retained, self.forwarded_drops = set(), set()
        self.withhold_forward = None
        self.gateway_clear, self.wearable_clear = {}, {}
        self.deadline = time.monotonic() + 170
        self.next_telemetry = self.next_heartbeat = 0
        self.routine_enabled, self.active, self.connected, self.subscribed = False, None, False, False
        self.drop_backend = None
        self.dropped = set()
        self.duplicate_receipts = set()
        client.on_connect = self.connected_callback
        client.on_subscribe = lambda *args: setattr(self, 'subscribed', True)
        client.on_message = self.received

    def connected_callback(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            raise ValueError('Fixture broker rejected gateway authentication.')
        self.connected = True
        client.subscribe(PREFIX + 'receipts', qos=1)

    def make(self, device, kind, historical=False):
        node, key = device
        self.sequences[node.pk] += 1
        event = frame(node, key, kind, self.sequences[node.pk], self.installation,
                      historical=historical, cleared_sequence=self.last_alerts.get(node.pk, 1))
        self.metrics['generated'] += 1
        if kind == 'ALERT':
            self.last_alerts[node.pk] = self.sequences[node.pk]
        if kind in ('ALERT', 'LOCAL_ACK'):
            self.wearable_retained.add(event['identity'])
        return event

    def publish(self, event):
        if self.active is not event:
            raise ValueError('Publishing outside the one shared application slot.')
        if self.client.publish(PREFIX + 'events', event['raw'], qos=1, retain=False).rc != 0:
            raise ValueError('MQTT publish failed.')
        attempts = self.attempts.setdefault(event['identity'], [])
        self.metrics['retries'] += bool(attempts)
        attempts.append(time.monotonic())
        self.metrics['published'] += 1
        self.next_retry = time.monotonic() + 5

    def start(self, event):
        if self.active is not None:
            raise ValueError('Only one application event, including routine, may be inflight.')
        self.active = event
        self.metrics['max_application_inflight'] = max(self.metrics['max_application_inflight'], 1)
        self.events[event['identity']] = event
        self.receipts.pop(event['identity'], None)
        self.publish(event)

    def received(self, client, userdata, message):
        if message.retain or len(message.payload) > 2048:
            raise ValueError('Retained or oversized receipt.')
        data = json.loads(message.payload)
        identity = (data.get('node_id'), data.get('event_type'), data.get('seq'))
        if identity not in self.events:
            return
        canonical = validate_receipt(self.events[identity], data)
        if identity in self.originals and self.originals[identity] != canonical:
            raise ValueError('Replay changed original event/incident/digest/signed proof.')
        self.originals[identity] = canonical
        if data['deduplicated']:
            self.duplicate_receipts.add(identity)
        if identity == self.drop_backend and identity not in self.dropped:
            self.dropped.add(identity)
            return  # Simulated application-receipt loss, after observing the real wire receipt.
        self.receipts[identity] = time.monotonic()
        self.gateway_clear.setdefault(identity, self.receipts[identity])
        if identity in self.wearable_retained:
            if identity == self.withhold_forward and identity not in self.forwarded_drops:
                self.forwarded_drops.add(identity)
            else:
                self.wearable_retained.remove(identity)
                self.wearable_clear[identity] = self.receipts[identity]
        if self.active is not None and self.active['identity'] == identity:
            self.active = None

    def pump(self):
        if self.worker.poll() is not None:
            raise ValueError('Real run_mqtt worker exited unexpectedly.')
        now = time.monotonic()
        if self.routine_enabled:
            for kind, attribute, interval in [('TELEMETRY', 'next_telemetry', 5), ('HEARTBEAT', 'next_heartbeat', 30)]:
                if now >= getattr(self, attribute):
                    for device in self.devices:
                        event = self.make(device, kind)
                        stream = event['identity'][:2]
                        self.metrics['coalesced'] += stream in self.pending
                        self.pending[stream] = event
                    if len(self.pending) > 22:
                        raise ValueError('Routine coalescer exceeded 22 streams.')
                    self.metrics['max_pending_streams'] = max(self.metrics['max_pending_streams'], len(self.pending))
                    setattr(self, attribute, now + interval)
        if self.client.loop(timeout=.01) != 0:
            raise ValueError('Fixture MQTT connection failed.')
        if self.active is not None:
            if time.monotonic() >= self.next_retry:
                self.publish(self.active)
        elif self.pending and not self.priority_waiting:
            self.start(self.pending.pop(next(iter(self.pending))))

    def wait(self, predicate, deadline):
        deadline = min(deadline, self.deadline)
        while not predicate():
            if time.monotonic() >= deadline:
                raise TimeoutError('Bounded fixture wait expired.')
            self.pump()

    def deliver(self, event, deadline):
        self.priority_waiting = True
        try:
            self.wait(lambda: self.active is None, deadline)
            if time.monotonic() >= min(deadline, self.deadline):
                raise TimeoutError('Application slot deadline expired.')
            self.start(event)
            self.wait(lambda: event['identity'] in self.receipts, deadline)
            return self.receipts[event['identity']]
        finally:
            self.priority_waiting = False


def fixtures(config, password):
    channels = environment_channels(config)
    token = hashlib.sha256((config['guards']['installation_id'] + config['run_id']).encode()).hexdigest()[:12]
    slug = 'd5-' + config['guards']['installation_id']
    identities = [f'D5{token}{i:02d}' for i in range(11)]
    with transaction.atomic():
        if Node.objects.filter(Q(pk__in=identities) | Q(hardware_id__in=identities)).exists():
            raise CommandError('Run fixtures already exist; choose a fresh run_id, never reset/reuse them.')
        org, _ = Organisation.objects.get_or_create(slug=slug, defaults={'name': slug})
        site, _ = Site.objects.get_or_create(organisation=org, code='D5-VERIFY', defaults={'name': slug})
        gateway = GatewayRegistration.objects.select_related('node', 'site__organisation').filter(node_id='GW-VERIFY').first()
        if gateway:
            if (gateway.site_id != site.pk or gateway.node.site_id != site.pk or
                    gateway.node.organisation_id != org.pk or gateway.node.hardware_id != 'D5GWVERIFY' or
                    gateway.node.role != 'GATEWAY' or gateway.node.is_simulated or
                    not gateway.node.commissioned or gateway.node.archived or
                    not gateway.active or not gateway.credentials_installed or not check_password(password, gateway.credential_hash)):
                raise CommandError('GW-VERIFY exists in a different fixture context; nothing will be reassigned.')
        else:
            if Node.objects.filter(Q(pk='GW-VERIFY') | Q(hardware_id='D5GWVERIFY')).exists():
                raise CommandError('Fixed gateway identity is already occupied.')
            node = Node.objects.create(node_id='GW-VERIFY', hardware_id='D5GWVERIFY', role='GATEWAY',
                                       site=site, organisation=org, commissioned=True, is_simulated=False)
            GatewayRegistration.objects.create(node=node, site=site, credentials_installed=True,
                                                credential_hash=make_password(password))
        if not org.active or not site.active or org.name != slug or site.name != slug:
            raise CommandError('Fixture organisation/site is inactive.')
        zone, _ = Zone.objects.get_or_create(site=site, code='D5-ANCHOR', defaults={'name': 'D5 anchor fixture'})
        if not zone.active:
            raise CommandError('Fixture anchor zone is inactive.')
        devices = [Node.objects.create(node_id=name, hardware_id=name, site=site, organisation=org,
                                       role='ANCHOR' if i == 10 else 'WEARABLE', commissioned=True,
                                       installation_zone=zone if i == 10 else None,
                                       is_simulated=False) for i, name in enumerate(identities)]
    for node in devices:
        node._d5_anchor = devices[10]
        node._d5_environment_channels = channels
    return [(node, ensure_device_key(node.hardware_id, site.pk)) for node in devices]


class Command(BaseCommand):
    help = 'Opt-in isolated host reference-gateway benchmark; never migrates, resets or tests physical devices.'
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--fixture-config', default='/verification/fixture-config.json')
        parser.add_argument('--expected-installation', required=True)
        parser.add_argument('--output', default='/tmp/goal-d5-result.json')

    def handle(self, *args, **options):
        config = json.loads(Path(options['fixture_config']).read_text())
        guard(config, options['expected_installation'])
        output = Path(options['output']).resolve()
        if Path('/tmp') not in output.parents or output.exists():
            raise CommandError('Use a fresh result path below /tmp; existing artifacts are never overwritten.')
        report = {'context': 'HOST_SIMULATOR_REAL_DJANGO_TLS_POSTGRESQL', 'run_id': config['run_id'],
                  'environment_channels_per_telemetry': environment_channels(config),
                  'backlog_mode': 'PRE_STAGED_NOT_30_MINUTE_WALL_OUTAGE',
                  'device_profile': 'EMULATED_PHYSICAL_PROFILE: is_simulated=False, synthetic SIGNED_SYNC capture',
                  'device_clock_sync_proof': 'NOT RUN',
                  'firmware_driver_radio_flash': 'NOT RUN', 'operator_browser_visibility': 'NOT RUN',
                  'feather_ffat_spiffs': 'BLOCKED', 'cases': {}, 'passed': False}
        worker = client = probe = None
        root = Path('/tmp/d5-keys')
        root.mkdir(mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='run-', dir=root) as directory, override_settings(COMPALLETTE_DEVICE_KEY_DIR=directory):
            with tempfile.TemporaryFile() as worker_log:
                try:
                    import paho.mqtt.client as mqtt
                    devices = fixtures(config, Path('/verification/gateway-password').read_text().strip())
                    env = {**os.environ, 'COMPALLETTE_DEVICE_KEY_DIR': directory}
                    worker = subprocess.Popen([sys.executable, str(Path(settings.BASE_DIR) / 'manage.py'), 'run_mqtt'],
                                              env=env, stdout=worker_log, stderr=worker_log)
                    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='d5-' + uuid.uuid4().hex[:16])
                    client.username_pw_set('GW-VERIFY', Path('/verification/gateway-password').read_text().strip())
                    client.tls_set(ca_certs='/verification/server.crt')
                    probe = Probe(client, worker, devices, options['expected_installation'])
                    client.connect('localhost', 8883, 30)
                    probe.wait(lambda: probe.subscribed, time.monotonic() + 10)
                    probe.deliver(probe.make(devices[10], 'HEARTBEAT'), time.monotonic() + 10)
                    probe.routine_enabled = True
                    warmup = time.monotonic() + 31
                    probe.wait(lambda: time.monotonic() >= warmup, warmup + 1)
                    snapshot = set(probe.events)
                    probe.wait(lambda: snapshot <= probe.receipts.keys(), time.monotonic() + 5)
                    report['cases']['warmup'] = {'passed': True, 'seconds': 31, 'devices': 11}
                    burst = [probe.make(device, 'ALERT') for device in devices[:10]]
                    start = time.monotonic()
                    latencies = [probe.deliver(event, start + 15) - start for event in burst]
                    p95 = percentile95(latencies)
                    report['cases']['connected_burst'] = {'passed': p95 <= 2, 'samples': len(latencies),
                        'p95_seconds': p95, 'latencies_seconds': latencies, 'percentile': 'nearest-rank',
                        'latency': 'receipt wall upper bound, not commit timestamp; includes serial queue wait'}
                    backlog = [probe.make(device, 'LOCAL_ACK' if i % 2 else 'ALERT', historical=True)
                               for device in devices[:10] for i in range(12)]
                    probe.drop_backend = backlog[0]['identity']
                    probe.withhold_forward = backlog[1]['identity']
                    start = time.monotonic()
                    for event in backlog:
                        probe.deliver(event, start + 120)
                    gateway_drain = time.monotonic() - start
                    withheld = backlog[1]
                    gateway_clear = probe.receipts[withheld['identity']]
                    probe.wait(lambda: time.monotonic() >= gateway_clear + 5, start + 120)
                    wearable_clear = probe.deliver(withheld, start + 120)
                    report['cases']['backlog'] = {'passed': wearable_clear - start <= 120 and not probe.wearable_retained,
                        'events': 120, 'alerts': 60, 'local_acks': 60, 'wire_bytes_each': 2048,
                        'gateway_drain_seconds': gateway_drain, 'wearable_clear_seconds': wearable_clear - start,
                        'withheld_proof_gap_seconds': wearable_clear - gateway_clear}
                    loss_ids = {backlog[0]['identity'], withheld['identity']}
                    retry_gaps = [probe.attempts[x][1] - probe.attempts[x][0] for x in loss_ids if len(probe.attempts[x]) >= 2]
                    report['cases']['lost_receipts'] = {'passed': probe.dropped == {backlog[0]['identity']} and
                        probe.forwarded_drops == {withheld['identity']} and loss_ids <= probe.duplicate_receipts and
                        len(retry_gaps) == 2 and min(retry_gaps) >= 5,
                        'backend_receipts_dropped': len(probe.dropped), 'wearable_proofs_withheld': len(probe.forwarded_drops),
                        'retry_intervals_seconds': retry_gaps}
                    probe.routine_enabled = False
                    probe.wait(lambda: not probe.pending and probe.active is None, time.monotonic() + 10)
                    rows = list(IngestedEvent.objects.filter(node_id__in=[d[0].pk for d in devices]))
                    expected = {identity: e['digest'] for identity, e in probe.events.items()}
                    actual = {(row.node_id, row.event_type, row.sequence): row.body_digest for row in rows}
                    exact = all(row.payload == json.loads(probe.events[(row.node_id, row.event_type, row.sequence)]['raw']) and
                        row.pk == probe.originals[(row.node_id, row.event_type, row.sequence)][0] for row in rows if
                        (row.node_id, row.event_type, row.sequence) in probe.events)
                    alerts = SafetyAlert.objects.filter(source_event__in=rows)
                    live = Node.objects.filter(pk__in=[d[0].pk for d in devices[:10]],
                        telemetry_observed_at_ms__isnull=False, location_anchor_id=devices[10][0].pk).count()
                    accounting = probe.metrics['generated'] == len(expected) + probe.metrics['coalesced']
                    report['traffic'] = {**probe.metrics, 'published_distinct': len(expected),
                                         'coalescing_is_unpublished_replacement_not_database_loss': True}
                    report['cases']['reconciliation'] = {'passed': actual == expected and exact and alerts.count() == 70 and
                        not alerts.exclude(status='NEW').exists() and live == 10 and accounting and
                        probe.metrics['max_application_inflight'] == 1,
                        'expected_events': len(expected), 'persisted_events': len(rows),
                        'incidents': alerts.count(), 'new_incidents': alerts.filter(status='NEW').count(),
                        'current_projection_paths_exercised': live, 'generated_accounted': accounting,
                        'routine_events': sum(e['identity'][1] in ('TELEMETRY', 'HEARTBEAT') for e in probe.events.values())}
                except Exception as error:
                    report['error_type'] = type(error).__name__  # Never print keys, passwords, frames or arbitrary worker text.
                finally:
                    if probe is not None:
                        probe.routine_enabled = False
                        report['traffic'] = {**probe.metrics, 'published_distinct': len(probe.events),
                            'pending_streams': len(probe.pending), 'application_inflight': int(probe.active is not None),
                            'coalescing_is_unpublished_replacement_not_database_loss': True}
                    if client is not None:
                        try:
                            client.disconnect()
                        except Exception:
                            report['disconnect_error'] = True
                    graceful = worker is not None
                    if worker is not None:
                        if worker.poll() is None:
                            worker.send_signal(signal.SIGINT)
                        try:
                            worker.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            graceful = False
                            worker.terminate()
                            try:
                                worker.wait(timeout=3)
                            except subprocess.TimeoutExpired:
                                worker.kill()
                                worker.wait(timeout=2)
                        graceful = graceful and worker.returncode == 0
                    worker_log.seek(0)
                    lines = worker_log.read().decode(errors='replace').splitlines()
                    counts = classify_worker_output(lines)
                    categories = {key: value for key, value in counts.items()
                                  if key not in ('processing_log_lines', 'unexpected_output_lines')}
                    report['worker'] = {'graceful_stop': graceful, 'exit_code': worker.returncode if worker else None,
                                        'output_lines': len(lines), 'error_categories': categories,
                                        'processing_log_lines': counts['processing_log_lines'],
                                        'unexpected_output_lines': counts['unexpected_output_lines']}
        for name in ('warmup', 'connected_burst', 'backlog', 'lost_receipts', 'reconciliation'):
            case = report['cases'].setdefault(name, {'passed': False, 'status': 'NOT RUN'})
            case.setdefault('status', 'PASS' if case['passed'] else 'FAIL')
        report['passed'] = (not report.get('error_type') and not report.get('disconnect_error') and
                            all(case['passed'] for case in report['cases'].values()) and
                            report['worker']['graceful_stop'] and not report['worker']['error_categories'] and
                            not report['worker']['unexpected_output_lines'])
        with output.open('x') as stream:
            json.dump(report, stream, indent=2)
        self.stdout.write(json.dumps(report))
        if not report['passed']:
            raise CommandError('Isolated pilot delivery verification failed; inspect the bounded JSON report.')
