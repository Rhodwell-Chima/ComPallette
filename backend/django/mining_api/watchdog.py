"""Evaluator and session ownership share one dedicated PostgreSQL connection."""
import time
from django.conf import settings
from django.db import connections, transaction
from django.db.models import Max
from .models import Node, NodeStatus, SafetyAlert, AuditEntry, AlertSeverity, AlertStatus

LOCK_KEY = 1129335895


def check_and_update_watchdog(using='default'):
    now = int(time.time() * 1000)
    stale, offline = now - settings.STALE_THRESHOLD_SEC * 1000, now - settings.OFFLINE_THRESHOLD_SEC * 1000
    nodes = Node.objects.using(using).filter(commissioned=True, archived=False,
        site__active=True, site__organisation__active=True)
    with transaction.atomic(using=using):
        nodes.filter(communication_observed_at_ms__isnull=True).exclude(status=NodeStatus.OFFLINE).update(status=NodeStatus.OFFLINE)
        nodes.filter(communication_observed_at_ms__lt=stale,
                     communication_observed_at_ms__gte=offline, status=NodeStatus.ONLINE).update(status=NodeStatus.STALE)
        dropping = list(nodes.select_for_update(of=('self',)).filter(
            communication_observed_at_ms__lt=offline).exclude(status=NodeStatus.OFFLINE))
        for node in dropping:
            node.status = NodeStatus.OFFLINE
            node.save(using=using, update_fields=['status'])
            alerts = SafetyAlert.objects.using(using).filter(node_id=node.pk, site_id=node.site_id, alert_code='COMM_LOST')
            if not alerts.exclude(status=AlertStatus.RESOLVED).exists():
                sequence = (alerts.aggregate(value=Max('seq'))['value'] or 0) + 1
                SafetyAlert.objects.using(using).create(node_id=node.pk, site_id=node.site_id,
                    seq=sequence, alert_code='COMM_LOST', zone=node.current_zone,
                    severity=AlertSeverity.WARNING, details='Device communication was not confirmed before the timeout.',
                    trigger_value=0.0, status=AlertStatus.NEW, created_at=now)
            AuditEntry.objects.using(using).create(timestamp=now, actor='SYSTEM_WATCHDOG',
                action='COMM_LOST', details=f'Node {node.pk} marked OFFLINE', site_id=node.site_id)


class WatchdogSession:
    def __init__(self, using='watchdog'):
        self.using, self.connection, self.token = using, connections[using], None

    def acquire(self):
        if self.connection.vendor != 'postgresql':
            raise RuntimeError('Watchdog supervision requires PostgreSQL')
        if self.token is not None:
            if self.connection.connection is self.token and self.connection.is_usable():
                return True
            self.close()
        self.connection.ensure_connection()
        with self.connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [LOCK_KEY])
            owned = cursor.fetchone()[0]
        if owned:
            self.token = self.connection.connection
        return owned

    def evaluate(self):
        if self.token is None or self.connection.connection is not self.token or not self.connection.is_usable():
            self.close()
            raise RuntimeError('Watchdog ownership connection lost')
        check_and_update_watchdog(using=self.using)
        from .ingestion_diagnostics import purge_rejections
        purge_rejections(using=self.using)

    def close(self):
        self.connection.close()
        self.token = None
