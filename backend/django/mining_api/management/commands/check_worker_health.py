from django.core.management.base import BaseCommand, CommandError
from mining_api.worker_health import worker_snapshot, ROLES


class Command(BaseCommand):
    help = 'Checks recent successful progress of the configured worker role.'

    def add_arguments(self, parser):
        parser.add_argument('--role', required=True, choices=ROLES)

    def handle(self, *args, **options):
        snapshot = worker_snapshot()[options['role']]
        if (not snapshot['fresh'] or not snapshot['connected'] or snapshot['state'] != 'RUNNING'
                or snapshot['success_age_ms'] is None or snapshot['success_age_ms'] > 30000):
            raise CommandError('Worker progress is missing, stale or not successfully connected.')
        self.stdout.write('Recent successful worker progress recorded.')
