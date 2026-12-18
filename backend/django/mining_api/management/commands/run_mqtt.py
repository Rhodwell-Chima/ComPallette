"""One supervised MQTT consumer/outbox process, never imported by web workers."""
import hashlib
import json
import os
import signal
import ssl
import threading
import time
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections, connections, transaction
from django.utils import timezone
from django.db.models import F, Case, When, Value
from mining_api.ingestion import ingest
from mining_api.ingestion_diagnostics import note_receipt, note_rejection, rejection_reason, store_rejections
from mining_api.installation import InstallationNotConfigured, installation_id
from mining_api.commands import command_frame
from mining_api.device_trust import accept_result
from mining_api.models import GatewayRegistration, DeviceCommand
from mining_api.operational_wire import decode_frame_bytes
from mining_api.worker_health import WorkerProgress
from rest_framework.exceptions import APIException, AuthenticationFailed, PermissionDenied


RETRYABLE_ERROR_CODES = frozenset({
    'SENDER_NOT_BOUND',
    'ENROLLMENT_KEY_UNAVAILABLE',
    'ENROLLMENT_MAINTENANCE',
    'ENROLLMENT_CONFIGURATION',
})


def _error_code(error):
    detail = getattr(error, 'detail', None)
    return str(detail['error_code']) if isinstance(detail, dict) and 'error_code' in detail else None


def rejection_feedback(message, error, reason):
    code = _error_code(error)
    if code == 'GATEWAY_REVOKED' or getattr(message, 'retain', False):
        return None
    raw = getattr(message, 'payload', None)
    if not isinstance(raw, (bytes, bytearray)):
        return None
    try:
        deployment = installation_id()
    except InstallationNotConfigured:
        return None
    return {
        'status': 'rejected',
        'installation_id': deployment,
        'frame_digest': hashlib.sha256(bytes(raw)).hexdigest(),
        'reason': reason,
        'retryable': code in RETRYABLE_ERROR_CODES,
    }


@transaction.atomic
def persist_deliveries(messages):
    """Commit a bounded batch before returning any application/broker receipts."""
    if len(messages) > 32:
        raise ValueError('MQTT batch exceeds32 messages')
    outcomes = []
    rejections = []
    for message in messages:
        gateway_id = None
        handled = False
        default_reason = 'AUTH'
        try:
            parts = message.topic.split('/')
            if len(parts) != 5 or parts[4] not in ('events', 'results'):
                raise ValueError('Invalid MQTT topic.')
            gateway = GatewayRegistration.objects.select_related('site', 'node').get(
                node_id=parts[3], active=True, credentials_installed=True,
                site__organisation__active=True, site__active=True, node__archived=False)
            gateway_id = parts[3]
            default_reason = 'DECODE'
            data = decode_frame_bytes(message.payload)
            default_reason = 'ENVELOPE'
            if message.retain or not isinstance(data, dict):
                raise ValueError('Retained or non-object event/result is forbidden.')
            default_reason = 'VALIDATION'
            if parts[4] == 'results':
                result = accept_result(gateway, data)
            else:
                handled = True
                result = ingest(gateway, data, transport='MQTT', rejection_buffer=rejections)
            outcomes.append((message, gateway_id, result, None, None))
        except (ValueError, GatewayRegistration.DoesNotExist, APIException) as error:
            if isinstance(error, APIException) and error.status_code >= 500:
                raise
            code = _error_code(error)
            if handled:
                reason = rejection_reason(error)
            else:
                reason = ('INSTALLATION' if code == 'INSTALLATION_MISMATCH' else
                          'AUTH' if isinstance(error, (AuthenticationFailed, PermissionDenied)) else default_reason)
                note_rejection('MQTT', reason=reason)
            if gateway_id is None or code == 'GATEWAY_REVOKED':
                outcomes.append((message, None, None, type(error).__name__, None))
            else:
                outcomes.append((message, gateway_id, None, type(error).__name__,
                                 rejection_feedback(message, error, reason)))
    # Take the bounded rejection-log admission lock only after every event's
    # gateway/node work, never before a later event can acquire those locks.
    store_rejections(rejections, using='default')
    return outcomes


class Command(BaseCommand):
    help = 'Run the TLS MQTT ingestion and durable command outbox worker.'

    def handle(self, *args, **options):
        import paho.mqtt.client as mqtt
        # This single-threaded worker has no HTTP request lifecycle. Reusing its
        # connection avoids a PostgreSQL handshake for every received packet;
        # close_old_connections still recycles failed/expired connections.
        connections['default'].settings_dict['CONN_MAX_AGE'] = 60
        required = ['MQTT_HOST', 'MQTT_CA_FILE', 'MQTT_USERNAME', 'MQTT_PASSWORD_FILE']
        if any(not os.environ.get(k) for k in required):
            raise CommandError('Configure MQTT_HOST, MQTT_CA_FILE, MQTT_USERNAME and MQTT_PASSWORD_FILE.')
        with open(os.environ['MQTT_PASSWORD_FILE']) as secret:
            password = secret.read().strip()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='compallette-ingestion',
                             protocol=mqtt.MQTTv311, clean_session=False, manual_ack=True)
        client.username_pw_set(os.environ['MQTT_USERNAME'], password)
        client.tls_set(ca_certs=os.environ['MQTT_CA_FILE'])
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        progress = WorkerProgress(role='mqtt', using='default', interval=5)
        stopping = threading.Event()
        previous_handlers = {}
        subscription_mid = None
        subscription_confirmed = False
        connection_deadline = 0

        def stop(signum, frame):
            stopping.set()

        if threading.current_thread() is threading.main_thread():
            for signum in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[signum] = signal.signal(signum, stop)

        def connected(client, userdata, flags, reason_code, properties):
            nonlocal subscription_mid, subscription_confirmed, connection_deadline
            subscription_mid, subscription_confirmed = None, False
            if reason_code.is_failure:
                code = 'AUTH' if reason_code.value in (4, 5, 134, 135, 140) else 'NETWORK'
                raise TransportFailure(code)
            result, mid = client.subscribe([('compallette/v1/gateways/+/events', 1), ('compallette/v1/gateways/+/results', 1)])
            if result != mqtt.MQTT_ERR_SUCCESS or type(mid) is not int or not 1 <= mid <= 65535:
                raise TransportFailure('NETWORK')
            subscription_mid = mid
            connection_deadline = time.monotonic() + 10

        def subscribed(client, userdata, mid, reason_codes, properties):
            nonlocal subscription_confirmed
            if subscription_mid is None or mid != subscription_mid:
                return  # Unrelated/stale SUBACK cannot establish readiness.
            if len(reason_codes) != 2:
                raise TransportFailure('NETWORK')
            if any(code.is_failure for code in reason_codes):
                raise TransportFailure('AUTH')
            if any(code.value != 1 for code in reason_codes):
                raise TransportFailure('NETWORK')
            subscription_confirmed = True

        pending = []
        batch_started = None

        def received(client, userdata, message):
            nonlocal batch_started
            if len(pending) >= 32:
                # Stop this network pass without acknowledging any overflow.
                # Reconnect with the persistent session for broker redelivery.
                raise TransportFailure('UNEXPECTED')
            if not pending:
                batch_started = time.monotonic()
            pending.append(message)

        def flush_pending():
            nonlocal batch_started
            if not pending:
                return
            messages = pending[:]
            oldest_callback = batch_started
            pending.clear()
            batch_started = None
            close_old_connections()
            try:
                outcomes = persist_deliveries(messages)
                # The outer batch transaction has committed. QoS acknowledgements
                # and persistence receipts are never emitted from inside it.
                for outcome in outcomes:
                    message, gateway_id, result, rejected = outcome[:4]
                    feedback = outcome[4] if len(outcome) > 4 else None
                    if rejected:
                        self.stderr.write(f'Rejected MQTT packet: {rejected}')
                        if gateway_id and feedback:
                            published = client.publish(
                                f'compallette/v1/gateways/{gateway_id}/receipts',
                                json.dumps(feedback, separators=(',', ':')), qos=1, retain=False)
                            if published.rc != mqtt.MQTT_ERR_SUCCESS:
                                raise TransportFailure('NETWORK')
                    else:
                        published = client.publish(f'compallette/v1/gateways/{gateway_id}/receipts', json.dumps(result), qos=1, retain=False)
                        if published.rc != mqtt.MQTT_ERR_SUCCESS:
                            raise TransportFailure('NETWORK')
                        # Oldest callback -> post-commit publish enqueue upper
                        # bound; this does not measure MQTT/network delivery.
                        kind = result.get('event_type') or ('COMMAND_RESULT' if 'command_id' in result else 'UNKNOWN')
                        note_receipt('MQTT', max(0, (time.monotonic() - oldest_callback) * 1000),
                                     kind=kind)
                    client.ack(message.mid, message.qos)
            except Exception as error:
                self.stderr.write(f'MQTT batch deferred: {type(error).__name__}')
                # Database failure rolls back. Publication/ack failure can occur
                # after commit: unacknowledged replay then obtains a duplicate
                # receipt, with the same event identity and signed proof.
                raise
            finally:
                close_old_connections()

        client.on_connect = connected
        client.on_subscribe = subscribed
        client.on_message = received
        next_outbox_scan = 0
        started = False
        reconnect = True
        delay = 1
        try:
            while not stopping.is_set():
                try:
                    close_old_connections()
                    if reconnect:
                        subscription_mid, subscription_confirmed = None, False
                        progress.report(connected=False, success=False, state='RECONNECTING', error_code='')
                        if started:
                            client.reconnect()
                        else:
                            started = True
                            client.connect(os.environ['MQTT_HOST'], int(os.environ.get('MQTT_PORT', '8883')), 30)
                        reconnect = False
                        connection_deadline = time.monotonic() + 10
                    if client.loop(timeout=0.01) != mqtt.MQTT_ERR_SUCCESS:
                        raise TransportFailure('NETWORK')
                    if stopping.is_set():
                        break
                    if not client.is_connected() or not subscription_confirmed:
                        if time.monotonic() >= connection_deadline:
                            raise TransportFailure('NETWORK')
                        progress.report(connected=bool(client.is_connected()), success=False,
                                        state='RECONNECTING', error_code='')
                        stopping.wait(0.05)
                        continue
                    if pending and (len(pending) >= 32 or time.monotonic() - batch_started >= 0.01):
                        flush_pending()
                    if time.monotonic() >= next_outbox_scan:
                        next_outbox_scan = time.monotonic() + 1
                        now = timezone.now()
                        DeviceCommand.objects.exclude(state__in=['DEVICE_CONFIRMED', 'REJECTED', 'EXPIRED']).filter(expires_at__lte=now).update(state='EXPIRED')
                        for command in DeviceCommand.objects.filter(state__in=['QUEUED', 'SENT', 'GATEWAY_RECEIVED'], expires_at__gt=now, gateway__active=True, gateway__credentials_installed=True, gateway__site__active=True, gateway__site__organisation__active=True).select_related('node', 'gateway')[:100]:
                            if command.sent_at and (now-command.sent_at).total_seconds() < 5: continue
                            try:
                                frame = command_frame(command)
                            except APIException:
                                continue  # Remains queued until discovery or expiry.
                            published = client.publish(f'compallette/v1/gateways/{command.gateway.node_id}/commands', json.dumps(frame), qos=1, retain=False)
                            if published.rc != mqtt.MQTT_ERR_SUCCESS:
                                raise TransportFailure('NETWORK')
                            DeviceCommand.objects.filter(pk=command.pk, state__in=['QUEUED', 'SENT', 'GATEWAY_RECEIVED']).update(state=Case(When(state='QUEUED', then=Value('SENT')), default=F('state')), sent_at=now, attempts=F('attempts')+1)
                    progress.report(connected=True, success=True, state='RUNNING', error_code='')
                    delay = 1
                except Exception as error:
                    code = (error.code if isinstance(error, TransportFailure) else
                            'DATABASE' if isinstance(error, DatabaseError) else
                            'TLS' if isinstance(error, ssl.SSLError) else
                            'NETWORK' if isinstance(error, OSError) else 'UNEXPECTED')
                    self.stderr.write(f'MQTT cycle deferred: {code}')
                    pending.clear()
                    batch_started = None
                    next_outbox_scan = 0
                    try:
                        client.disconnect()
                    except Exception:
                        pass
                    connections.close_all()
                    progress.report(connected=False, success=False, state='RECONNECTING', error_code=code)
                    reconnect = True
                    stopping.wait(delay)
                    delay = min(30, delay * 2)
        except KeyboardInterrupt:
            stopping.set()
        finally:
            try:
                client.disconnect()
            except Exception:
                pass
            progress.report(connected=False, success=False, state='STOPPED', error_code='')
            connections.close_all()
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)


class TransportFailure(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)
