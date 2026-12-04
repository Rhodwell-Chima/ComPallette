"""Bounded progress snapshots; missing/stale reports remain explicitly unknown."""
import time
import uuid
from django.db import DatabaseError
from django.utils import timezone
from .models import WorkerHealth

ROLES = ('watchdog', 'mqtt')
STATES = ('RUNNING', 'RECONNECTING', 'STOPPED')
ERRORS = ('', 'DATABASE', 'NETWORK', 'TLS', 'AUTH', 'UNEXPECTED')


class WorkerProgress:
    def __init__(self, role, using='default', interval=5):
        if role not in ROLES:
            raise ValueError('Unknown worker role')
        self.role, self.using, self.interval = role, using, interval
        self.process_id, self.started = uuid.uuid4(), timezone.now()
        self.last_write, self.last_state, self.last_success = None, None, None

    def report(self, *, connected, success=False, state='RUNNING', error_code=''):
        if state not in STATES or error_code not in ERRORS:
            raise ValueError('Invalid bounded worker state')
        tick, stamp = time.monotonic(), timezone.now()
        if success:
            self.last_success = stamp
        context = (bool(connected), state, error_code)
        if self.last_write is not None and tick - self.last_write < self.interval and context == self.last_state:
            return True
        try:
            from .ingestion_diagnostics import metrics_snapshot
            WorkerHealth.objects.using(self.using).update_or_create(role=self.role, defaults={
                'process_id': self.process_id, 'started_at': self.started,
                'last_loop_at': stamp, 'last_success_at': self.last_success,
                'connected': bool(connected), 'state': state, 'error_code': error_code,
                'metrics': metrics_snapshot() if self.role == 'mqtt' else {},
            })
        except DatabaseError:
            return False
        self.last_write, self.last_state = tick, context
        return True


def worker_snapshot(include_metrics=False):
    rows = {row.role: row for row in WorkerHealth.objects.all()}
    stamp, result = timezone.now(), {}
    for role in ROLES:
        row = rows.get(role)
        age = max(0, int((stamp - row.last_loop_at).total_seconds() * 1000)) if row else None
        success_age = max(0, int((stamp - row.last_success_at).total_seconds() * 1000)) if row and row.last_success_at else None
        result[role] = {
            'reported': row is not None, 'fresh': age is not None and age <= 30000,
            'last_loop_at': row.last_loop_at.isoformat() if row else None,
            'last_success_at': row.last_success_at.isoformat() if row and row.last_success_at else None,
            'loop_age_ms': age, 'success_age_ms': success_age,
            'connected': row.connected if row else None, 'state': row.state if row else None,
            'error_code': row.error_code if row else None,
            'process_id': str(row.process_id) if row else None, 'scope': 'LAST_REPORTING_PROCESS',
            'metrics': row.metrics if include_metrics and row and role == 'mqtt' else None,
        }
    return result
