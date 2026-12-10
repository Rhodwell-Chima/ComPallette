"""Database-free refusal and structural checks for the disposable F1 fixture.

These checks do not execute expansion SQL or establish PostgreSQL capacity.
"""
import re
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from .management.commands import verify_pilot_capacity as capacity
from .wire_validation import TelemetryPayloadSerializer


INSTALLATION = '22222222-2222-4222-8222-222222222222'


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION,
                   COMPALLETTE_ALLOW_LEGACY_EVENTS=False,
                   COMPALLETTE_DEVICE_KEY_DIR='/tmp/pilot-f-keys')
class CapacityGuardTests(SimpleTestCase):
    def assert_refused_before_io(self, *, expected=INSTALLATION, vendor='postgresql',
                                 database=None, opt_in='1', **settings_changes):
        database = capacity.DATABASE.copy() if database is None else database
        connection = Mock(vendor=vendor, settings_dict=database)
        environment = {} if opt_in is None else {'COMPALLETTE_PILOT_F_VERIFICATION': opt_in}
        with (patch.object(capacity, 'connection', connection),
              patch.object(capacity, 'MigrationExecutor') as executor,
              patch.object(capacity, 'Path') as path,
              patch.object(capacity, 'get_user_model') as users,
              patch.dict(capacity.os.environ, environment, clear=True),
              override_settings(**settings_changes),
              self.assertRaises(CommandError)):
            capacity.Command().handle(expected_installation=expected,
                                      output='unused-evidence.json', measure_existing=False,
                                      resume_fixture=False)
        executor.assert_not_called()
        connection.ensure_connection.assert_not_called()
        connection.connect.assert_not_called()
        connection.cursor.assert_not_called()
        path.assert_not_called()
        users.assert_not_called()

    def test_each_wrong_database_component_refuses_before_connection_or_files(self):
        for key in capacity.DATABASE:
            for value in ('operational-context', None):
                with self.subTest(key=key, value=value):
                    database = {**capacity.DATABASE, key: value}
                    self.assert_refused_before_io(database=database)

    def test_wrong_engine_refuses_before_connection_or_files(self):
        for vendor in ('sqlite', 'mysql'):
            with self.subTest(vendor=vendor):
                self.assert_refused_before_io(vendor=vendor)

    def test_opt_in_must_be_explicit(self):
        for value in (None, '', '0', 'true'):
            with self.subTest(value=value):
                self.assert_refused_before_io(opt_in=value)

    def test_invalid_or_mismatched_installation_refuses_before_io(self):
        for value in ('', 'not-a-uuid', '33333333-3333-4333-8333-333333333333'):
            with self.subTest(value=value):
                self.assert_refused_before_io(expected=value)
        self.assert_refused_before_io(COMPALLETTE_INSTALLATION_ID='not-configured')

    def test_legacy_traffic_and_external_enrollment_paths_refuse_before_io(self):
        self.assert_refused_before_io(COMPALLETTE_ALLOW_LEGACY_EVENTS=True)
        for directory in ('', '/run/device-keys', '/tmp/another-fixture'):
            with self.subTest(directory=directory):
                self.assert_refused_before_io(COMPALLETTE_DEVICE_KEY_DIR=directory)

    def test_pending_migrations_refuse_without_applying_them(self):
        database = Mock(vendor='postgresql', settings_dict=capacity.DATABASE.copy())
        with (patch.object(capacity, 'connection', database),
              patch.object(capacity, 'MigrationExecutor') as executor,
              patch.dict(capacity.os.environ, {'COMPALLETTE_PILOT_F_VERIFICATION': '1'}, clear=True),
              patch.object(capacity, 'Path') as path):
            executor.return_value.migration_plan.return_value = ['pending migration']
            with self.assertRaises(CommandError):
                capacity.Command().handle(expected_installation=INSTALLATION,
                                          output='unused.json', measure_existing=False,
                                          resume_fixture=False)
            executor.return_value.migrate.assert_not_called()
            path.assert_not_called()

    def test_existing_data_refuses_before_directory_creation_or_fixture_writes(self):
        for occupied in ('nodes', 'events', 'users', 'foreign_sites'):
            with self.subTest(occupied=occupied):
                with (patch.object(capacity, 'guard'),
                      patch.object(capacity, 'Path') as path,
                      patch.object(capacity.Node, 'objects') as nodes,
                      patch.object(capacity.IngestedEvent, 'objects') as events,
                      patch.object(capacity, 'get_user_model') as users,
                      patch.object(capacity.Site, 'objects') as sites,
                      patch.object(capacity.Organisation, 'objects') as organisations):
                    path.return_value.exists.return_value = False
                    path.return_value.parent.is_dir.return_value = True
                    nodes.exists.return_value = occupied == 'nodes'
                    events.exists.return_value = occupied == 'events'
                    users.return_value.objects.exists.return_value = occupied == 'users'
                    sites.exclude.return_value.exists.return_value = occupied == 'foreign_sites'
                    with self.assertRaises(CommandError):
                        capacity.Command().handle(expected_installation=INSTALLATION,
                                                  output='unused.json', measure_existing=False,
                                                  resume_fixture=False)
                    path.return_value.mkdir.assert_not_called()
                    nodes.create.assert_not_called()
                    sites.create.assert_not_called()
                    organisations.create.assert_not_called()
                    users.return_value.objects.create_user.assert_not_called()


class CapacityExpansionTests(SimpleTestCase):
    def expansion(self, role, day):
        cursor = Mock()
        database = Mock()
        database.cursor.return_value = nullcontext(cursor)
        with (patch.object(capacity, 'connection', database),
              patch.object(capacity.transaction, 'atomic', side_effect=nullcontext),
              patch.object(capacity, 'clone_rows') as clone,
              patch.object(capacity.time, 'time', return_value=2_000_000_000)):
            capacity.expand(SimpleNamespace(role=role), (101, 102), day)
        sql, params = next(call.args for call in cursor.execute.call_args_list
                           if call.args[0].lstrip().startswith('INSERT INTO pilot_f_map'))
        return sql, params, clone.call_args_list

    def test_thirty_days_have_expected_event_mix_and_nonoverlapping_sequences(self):
        total_events = total_telemetry = 0
        for role, nodes in (('WEARABLE', 10), ('ANCHOR', 1), ('GATEWAY', 1)):
            previous_end = 2  # The real templates use sequence 1 and 2.
            for day in range(30):
                sql, params, _ = self.expansion(role, day)
                wearable, telemetry, heartbeat, sequence_base, start_ms, divisor, count = params
                self.assertEqual(wearable, role == 'WEARABLE')
                self.assertEqual((telemetry, heartbeat), (101, 102))
                self.assertEqual(count, 20_160 if wearable else 2_880)
                self.assertEqual(divisor, count)
                self.assertGreater(sequence_base + 1, previous_end)
                previous_end = sequence_base + count
                self.assertEqual(start_ms, 2_000_000_000_000 - (30 - day) * 86_400_000)
                self.assertRegex(sql, r'i\s*%%\s*7\s*!=\s*0')
                total_events += nodes * count
                total_telemetry += nodes * (count - count // 7) if wearable else 0
        self.assertEqual(total_events, 6_220_800)
        self.assertEqual(total_telemetry, 5_184_000)
        self.assertEqual(total_events - total_telemetry, 1_036_800)
        self.assertEqual(total_telemetry * 4, 20_736_000)

    def test_timestamp_scaling_does_not_multiply_two_postgresql_int4_values(self):
        sql, _, _ = self.expansion('WEARABLE', 0)
        # At i=25, 25 * 86400000 overflows int4 *before* the subsequent
        # division or addition to the bigint start timestamp. Cast an operand
        # before multiplication, or otherwise use non-int4 arithmetic.
        self.assertIsNone(re.search(r'\bi\s*\*\s*86400000\b(?!\s*(?:::|\.))', sql),
                          'Widen the timestamp multiplication before division (i::bigint * 86400000).')

    def test_real_sensor_aliases_survive_payload_validation(self):
        payload = {'temp': 22, 'hum': 48, 'press': 101325, 'gas_res': 90000,
                   'batt': 4.1, 'sim': False}
        serializer = TelemetryPayloadSerializer(data=payload)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(set(serializer.validated_data), set(payload))
        self.assertEqual(set(serializer.validated_data) - {'batt', 'sim'},
                         {'temp', 'hum', 'press', 'gas_res'})
