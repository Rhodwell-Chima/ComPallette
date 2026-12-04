import os
import json
import signal
from threading import Event, current_thread, main_thread
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, DatabaseError
from mining_api.watchdog import WatchdogSession
from mining_api.worker_health import WorkerProgress


class Command(BaseCommand):
    help = 'Supervise one PostgreSQL-owned communication watchdog evaluator.'

    def handle(self, *args, **options):
        interval = int(os.getenv('COMPALLETTE_WATCHDOG_INTERVAL', '5'))
        if not 1 <= interval <= 30:
            raise CommandError('Watchdog interval must be between 1 and 30 seconds.')
        owner, progress, stop = WatchdogSession(), WorkerProgress('watchdog', using='watchdog'), Event()
        if owner.connection.vendor != 'postgresql':
            raise CommandError('Watchdog supervision requires PostgreSQL.')
        previous = {}
        if current_thread() is main_thread():
            for number in (signal.SIGTERM, signal.SIGINT):
                previous[number] = signal.signal(number, lambda *args: stop.set())
        delay = 1
        try:
            while not stop.is_set():
                close_old_connections()
                try:
                    if not owner.acquire():
                        stop.wait(interval)
                        continue
                    owner.evaluate()
                    progress.report(connected=True, success=True)
                    delay = 1
                    stop.wait(interval)
                except Exception as error:
                    self.stderr.write(json.dumps({'component': 'watchdog', 'event': 'retry',
                        'error_code': 'DATABASE' if isinstance(error, DatabaseError) else 'UNEXPECTED', 'retry_seconds': delay}))
                    owner.close()
                    stop.wait(delay)
                    delay = min(delay * 2, 30)
                finally:
                    close_old_connections()
        except KeyboardInterrupt:
            pass
        finally:
            if owner.token is not None and owner.connection.connection is owner.token and owner.connection.is_usable():
                progress.report(connected=False, state='STOPPED')
            owner.close()
            for number, handler in previous.items():
                signal.signal(number, handler)
