import copy
import json
import time
from datetime import datetime, timedelta, timezone as datetime_timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from .assets import asset_projection
from .commands import command_result
from .ingestion import ingest
from .models import (Asset, DeviceAssignment, DeviceCommand, IngestedEvent, LocationObservation,
                     MeasurementReading, Node, Personnel, SafetyAlert, Site, Zone)
from .operations import mutate, preview_transfer
from .personnel import personnel_with_wearables
from .serializers import (AssetSerializer, LocationObservationSerializer, MeasurementReadingSerializer,
                          NodeSerializer, PersonnelSerializer, SafetyAlertSerializer, TelemetryRecordSerializer)
from .test_event_receipts import ReceiptFixtures
from .test_wire_v3 import INSTALLATION
from .time_policy import communication_status, location_current, observation_fields
from .views import check_and_update_watchdog


@override_settings(COMPALLETTE_INSTALLATION_ID=INSTALLATION, COMPALLETTE_ALLOW_LEGACY_EVENTS=False,
                   STALE_THRESHOLD_SEC=60, OFFLINE_THRESHOLD_SEC=120)
class CaptureTimeTests(ReceiptFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.now = int(time.time() * 1000)
        clock = patch('mining_api.time_policy.time.time', return_value=self.now / 1000)
        clock.start()
        self.addCleanup(clock.stop)
        self.node.is_simulated = False
        self.node.save(update_fields=['is_simulated'])
        self.sequence = 10
        self.zone = Zone.objects.create(site=self.site, code='NORTH', name='North')
        self.other_zone = Zone.objects.create(site=self.site, code='SOUTH', name='South')
        self.anchor = Node.objects.create(node_id='ANCHOR', hardware_id='AHW', role='ANCHOR',
            site=self.site, organisation=self.site.organisation, commissioned=True,
            is_simulated=False, installation_zone=self.zone)
        Path(self.directory.name, 'AHW.json').write_text(json.dumps({**self.enrollment, 'hardware_id': 'AHW'}))
        self.user = get_user_model().objects.create_user(username='time-reviewer', is_staff=True, is_superuser=True)
        self.client.force_authenticate(self.user)

    def packet(self, *, kind='TELEMETRY', captured='now', sequence=None, payload=None,
               anchor=True, node=None):
        node = node or self.node
        self.sequence += 1
        body = {**self.body, 'sender': node.pk, 'hardware_id': node.hardware_id, 'role': node.role,
                'type': kind, 'seq': sequence or self.sequence,
                'zone': self.zone.code if node.role == 'ANCHOR' else 'UNASSIGNED',
                'captured_at_ms': self.now if captured == 'now' else captured,
                'capture_uptime_ms': 5000, 'uptime': 5000,
                'clock_quality': 'UNSYNCHRONIZED' if captured is None else 'SIGNED_SYNC',
                'payload': payload if payload is not None else {'temp': 0, 'co': 0, 'batt': 4.1,
                    'ok': True, 'sim': False, 'sensor_health': {'temperature_c': True, 'co_ppm': True}}}
        if kind == 'HEARTBEAT' and payload is None:
            body['payload'] = {'heap': 100000, 'batt': 4.1}
        body.pop('anchor', None)
        if anchor and node.role == 'WEARABLE':
            body['anchor'] = {'id': self.anchor.pk, 'zone': self.zone.code, 'hop': 1, 'state': 'CURRENT'}
        frame = self.frame(body)
        frame['hardware_id'] = node.hardware_id
        return frame

    def deliver(self, **kwargs):
        return ingest(self.gateway, self.packet(**kwargs))

    def anchor_online(self, age=0):
        self.deliver(kind='HEARTBEAT', node=self.anchor, captured=self.now - age)
        self.anchor.refresh_from_db()

    def test_reported_capture_metadata_persisted_on_event_reading_and_apis(self):
        self.anchor_online()
        self.deliver(captured=self.now - 1000)
        event = IngestedEvent.objects.get(node=self.node)
        reading = MeasurementReading.objects.get(node=self.node, measurement_key='temperature_c')
        self.assertEqual(reading.value, 0)
        for record in (event, reading):
            self.assertEqual(record.captured_at_ms, self.now - 1000)
            self.assertEqual(record.capture_uptime_ms, 5000)
            self.assertEqual(record.clock_quality, 'SIGNED_SYNC')
            self.assertEqual(record.time_quality, 'TRUSTED')
            self.assertIs(record.authenticated, True)
        self.assertEqual(event.boot_nonce, self.body['boot_nonce'])
        data = MeasurementReadingSerializer(reading).data
        self.assertEqual(data['captured_at_ms'], self.now - 1000)
        self.assertEqual(data['observation_age_ms'], 1000)
        self.assertEqual(data['received_at'], self.now)
        self.assertTrue(data['is_current'])
        telemetry = TelemetryRecordSerializer(self.node.telemetry.get()).data
        self.assertEqual(telemetry['captured_at_ms'], self.now - 1000)
        self.assertEqual(telemetry['received_at'], self.now)

    def test_delayed_higher_sequence_does_not_overwrite_any_live_projection(self):
        self.anchor_online()
        self.deliver()
        self.node.refresh_from_db()
        before = Node.objects.filter(pk=self.node.pk).values().get()
        self.deliver(captured=self.now - 1800000, sequence=1000,
                     payload={'temp': 90, 'co': 900, 'batt': 1, 'ok': False, 'sim': False})
        after = Node.objects.filter(pk=self.node.pk).values().get()
        for field in ('last_seen_ts', 'communication_observed_at_ms', 'telemetry_observed_at_ms',
                      'battery_observed_at_ms', 'location_captured_at_ms', 'current_zone',
                      'latest_temp', 'latest_co', 'battery_v', 'sensor_health', 'sensor_ok', 'diagnostics'):
            self.assertEqual(after[field], before[field], field)
        self.assertEqual(MeasurementReading.objects.filter(node=self.node).count(), 4)
        self.assertFalse(observation_fields(IngestedEvent.objects.get(node=self.node, sequence=1000))['is_current'])

    def test_unknown_and_invalid_future_events_are_historical_without_promotion(self):
        for captured, quality in ((None, 'UNSYNCHRONIZED'), (self.now + 5001, 'INVALID_FUTURE')):
            with self.subTest(quality=quality):
                result = self.deliver(captured=captured)
                event = IngestedEvent.objects.get(pk=result['event_id'])
                self.assertTrue(event.authenticated)
                self.assertEqual(event.captured_at_ms, captured)
                self.assertEqual(event.time_quality, quality)
                self.assertIsNone(observation_fields(event)['observation_age_ms'])
                self.assertFalse(observation_fields(event)['is_current'])
        self.node.refresh_from_db()
        self.assertIsNone(self.node.communication_observed_at_ms)
        self.assertIsNone(self.node.telemetry_observed_at_ms)
        self.assertIsNone(self.node.location_captured_at_ms)
        self.assertEqual(communication_status(self.node), 'OFFLINE')

    def test_five_second_future_boundary_is_trusted_and_age_zero(self):
        result = self.deliver(captured=self.now + 5000, anchor=False)
        data = observation_fields(IngestedEvent.objects.get(pk=result['event_id']))
        self.assertEqual(data['time_quality'], 'TRUSTED')
        self.assertEqual(data['observation_age_ms'], 0)
        self.assertTrue(data['is_current'])

    def test_historical_alerts_remain_new_and_actionable(self):
        for captured in (None, self.now - 1800000, self.now + 5001):
            self.deliver(kind='ALERT', captured=captured,
                         payload={'severity': 'CRITICAL', 'code': 'PANIC_SOS'})
        alerts = SafetyAlert.objects.filter(node=self.node)
        self.assertEqual(alerts.count(), 3)
        self.assertEqual(set(alerts.values_list('status', flat=True)), {'NEW'})
        for alert in alerts:
            data = SafetyAlertSerializer(alert).data
            self.assertFalse(data['is_current'])
            self.assertTrue(data['authenticated'])
            self.assertEqual(data['created_at'], self.now)
        response = self.client.get('/api/v1/alerts', {'site_id': self.site.pk})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['count'], 3)

    def test_heartbeat_restores_communication_without_refreshing_sensor_or_location(self):
        self.anchor_online()
        self.deliver(captured=self.now - 60000)
        self.deliver(kind='HEARTBEAT', captured=self.now, anchor=False)
        self.node.refresh_from_db()
        self.assertEqual(self.node.communication_observed_at_ms, self.now)
        self.assertEqual(self.node.telemetry_observed_at_ms, self.now - 60000)
        data = NodeSerializer(self.node).data
        self.assertEqual(data['status'], 'ONLINE')
        self.assertTrue(data['telemetry_is_current'])  # exact 60-second boundary
        self.assertFalse(data['location_is_current'])
        with patch('mining_api.time_policy.now_ms', return_value=self.now + 1):
            data = NodeSerializer(self.node).data
        self.assertFalse(data['telemetry_is_current'])
        self.assertIsNone(data['latest_temp'])
        self.assertTrue(data['battery_is_current'])

    def test_battery_also_expires_while_communication_remains_fresh(self):
        self.deliver(captured=self.now - 60000, anchor=False)
        self.node.refresh_from_db()
        with patch('mining_api.time_policy.now_ms', return_value=self.now + 1):
            data = NodeSerializer(self.node).data
        self.assertFalse(data['battery_is_current'])
        self.assertIsNone(data['battery_v'])
        self.assertEqual(self.node.battery_v, 4.1)

    def test_newer_capture_can_restore_after_historical_sequence_high_water(self):
        self.deliver(captured=self.now - 1800000, sequence=9999, anchor=False)
        self.deliver(kind='HEARTBEAT', sequence=50, anchor=False)
        self.node.refresh_from_db()
        self.assertEqual(communication_status(self.node), 'ONLINE')
        self.assertEqual(self.node.last_seq, 9999)

    def test_older_capture_does_not_replace_health_battery_or_diagnostics(self):
        self.deliver()
        self.deliver(kind='HEARTBEAT', payload={'heap': 111, 'batt': 4.0}, anchor=False)
        self.deliver(captured=self.now - 1000, payload={'temp': 99, 'co': 8, 'ok': False, 'sim': False})
        self.deliver(kind='HEARTBEAT', captured=self.now - 1000, payload={'heap': 222, 'batt': 2.0}, anchor=False)
        self.node.refresh_from_db()
        self.assertEqual(self.node.latest_temp, 0)
        self.assertTrue(self.node.sensor_ok)
        self.assertEqual(self.node.free_heap, 111)
        self.assertEqual(self.node.battery_v, 4.0)

    def test_location_expires_at_45_seconds_independently_of_communication(self):
        self.anchor_online()
        self.deliver(captured=self.now - 45000)
        self.node.refresh_from_db()
        self.assertTrue(location_current(self.node, self.now))
        self.assertFalse(location_current(self.node, self.now + 1))
        self.assertEqual(communication_status(self.node, self.now + 1), 'ONLINE')

    def test_anchor_age_alone_expires_current_location(self):
        self.anchor_online(age=45000)
        self.deliver()
        self.node.refresh_from_db()
        self.assertTrue(location_current(self.node, self.now))
        self.assertFalse(location_current(self.node, self.now + 1))

    def test_anchor_qualification_failures_are_independent(self):
        self.anchor_online()
        other_site = Site.objects.create(organisation=self.site.organisation, name='Other', code='OTHER')
        cases = ({'role': 'WEARABLE'}, {'commissioned': False}, {'archived': True},
                 {'is_simulated': True}, {'site_id': other_site.pk}, {'hardware_id': None},
                 {'installation_zone_id': self.other_zone.pk}, {'communication_observed_at_ms': None},
                 {'communication_observed_at_ms': self.now - 45001})
        original = Node.objects.filter(pk=self.anchor.pk).values().get()
        for changes in cases:
            with self.subTest(changes=changes):
                Node.objects.filter(pk=self.anchor.pk).update(**changes)
                self.deliver()
                self.node.refresh_from_db()
                self.assertFalse(location_current(self.node))
                self.assertIsNone(self.node.location_captured_at_ms)
                Node.objects.filter(pk=self.anchor.pk).update(**{key: original[key] for key in changes})

    def test_missing_anchor_multihop_and_noncurrent_association_do_not_qualify(self):
        self.anchor_online()
        for changes in ({'id': 'MISSING'}, {'hop': 2}, {'state': 'LAST_KNOWN'},
                        {'state': 'AMBIGUOUS'}, {'state': 'TRANSITIONING'}, {'zone': 'SOUTH'}):
            with self.subTest(changes=changes):
                frame = self.packet()
                body = json.loads(frame['signed_body'])
                body['anchor'].update(changes)
                ingest(self.gateway, self.frame(body))
                self.node.refresh_from_db()
                self.assertFalse(location_current(self.node))

    def test_communication_thresholds_and_gateway_do_not_refresh_wearable(self):
        self.deliver(anchor=False)
        self.node.refresh_from_db()
        for age, status in ((60000, 'ONLINE'), (60001, 'STALE'), (120000, 'STALE'), (120001, 'OFFLINE')):
            self.assertEqual(communication_status(self.node, self.now + age), status)
        self.node.communication_observed_at_ms = self.now - 120001
        self.node.status = 'OFFLINE'
        self.node.save()
        self.gateway.node.is_simulated = False
        self.gateway.node.save(update_fields=['is_simulated'])
        Path(self.directory.name, 'GW01.json').write_text(json.dumps({**self.enrollment, 'hardware_id': 'GW01'}))
        self.deliver(kind='HEARTBEAT', node=self.gateway.node, anchor=False)
        self.node.refresh_from_db()
        self.assertEqual(communication_status(self.node), 'OFFLINE')

    def test_watchdog_uses_capture_instead_of_recent_receipt(self):
        self.node.communication_observed_at_ms = self.now - 120001
        self.node.last_seen_ts = self.now
        self.node.status = 'ONLINE'
        self.node.save()
        check_and_update_watchdog()
        self.node.refresh_from_db()
        self.assertEqual(self.node.status, 'OFFLINE')
        self.assertEqual(SafetyAlert.objects.get(node=self.node).alert_code, 'COMM_LOST')

    def test_legacy_data_remains_unknown_without_capture_backfill(self):
        legacy = {**self.body, 'ver': 2}
        with override_settings(COMPALLETTE_ALLOW_LEGACY_EVENTS=True):
            result = ingest(self.gateway, legacy)
        event = IngestedEvent.objects.get(pk=result['event_id'])
        self.assertIsNone(event.captured_at_ms)
        data = SafetyAlertSerializer(SafetyAlert.objects.get(source_event=event)).data
        self.assertEqual(data['time_quality'], 'LEGACY_UNKNOWN')
        self.assertFalse(data['authenticated'])
        self.assertFalse(data['is_current'])
        self.assertIsNone(data['observation_age_ms'])

    def test_assignment_capture_boundary_personnel_assets_and_twin_agree(self):
        self.anchor_online()
        person = Personnel.objects.create(site=self.site, organisation=self.site.organisation,
            identifier='P1', display_name='Test operator', assigned_node=self.node)
        assignment = DeviceAssignment.objects.create(node=self.node, site=self.site, personnel=person,
            started_at=datetime.fromtimestamp((self.now - 1000) / 1000, tz=datetime_timezone.utc), started_by=self.user)
        # auto_now_add ignores a supplied creation timestamp. Set the lab
        # assignment boundary explicitly before creating capture evidence.
        DeviceAssignment.objects.filter(pk=assignment.pk).update(
            started_at=datetime.fromtimestamp((self.now - 1000) / 1000, tz=datetime_timezone.utc))
        self.deliver()
        person = personnel_with_wearables(Personnel.objects.all()).get(pk=person.pk)
        pdata = PersonnelSerializer(person).data
        self.assertTrue(pdata['is_current'])
        self.assertEqual(pdata['captured_at_ms'], self.now)
        # Move the assignment boundary beyond the same stored observation.
        assignment.started_at = datetime.fromtimestamp((self.now + 1) / 1000, tz=datetime_timezone.utc)
        assignment.save()
        person = personnel_with_wearables(Personnel.objects.all()).get(pk=person.pk)
        self.assertFalse(PersonnelSerializer(person).data['is_current'])
        twin = self.client.get('/api/v1/digital-twin', {'site_id': self.site.pk})
        self.assertEqual(twin.status_code, 200, twin.data)
        entry = next(item for item in twin.data['entities'] if item['node_id'] == self.node.pk)
        self.assertFalse(entry['is_current'])
        self.assertFalse(entry['location_is_current'])
        self.assertIsNone(entry['location_captured_at_ms'])

    def test_asset_capture_assignment_and_anchor_expiry(self):
        self.anchor_online(age=45000)
        asset = Asset.objects.create(site=self.site, organisation=self.site.organisation,
                                    identifier='A1', name='Test asset', assigned_node=self.node)
        assignment = DeviceAssignment.objects.create(node=self.node, site=self.site, asset=asset,
            started_at=datetime.fromtimestamp((self.now - 1000) / 1000, tz=datetime_timezone.utc), started_by=self.user)
        DeviceAssignment.objects.filter(pk=assignment.pk).update(
            started_at=datetime.fromtimestamp((self.now - 1000) / 1000, tz=datetime_timezone.utc))
        self.deliver()
        asset = asset_projection(Asset.objects.all()).get(pk=asset.pk)
        self.assertTrue(AssetSerializer(asset).data['is_current'])
        with patch('mining_api.time_policy.now_ms', return_value=self.now + 1):
            data = AssetSerializer(asset).data
        self.assertFalse(data['is_current'])
        self.assertEqual(data['location_evidence'], 'LAST_KNOWN')

    def test_environment_selects_capture_order_and_preserves_receipt_fields(self):
        self.anchor_online()
        self.deliver()
        self.deliver(captured=self.now - 1800000, payload={'temp': 80, 'ok': True, 'sim': False})
        response = self.client.get('/api/v1/environment/overview', {'site_id': self.site.pk})
        self.assertEqual(response.status_code, 200, response.data)
        temperature = next(item for item in response.data['channels'] if item['measurement_key'] == 'temperature_c')
        self.assertEqual(temperature['latest_value'], 0)
        self.assertEqual(temperature['latest_at'], self.now)
        self.assertEqual(temperature['captured_at_ms'], self.now)
        with patch('mining_api.time_policy.now_ms', return_value=self.now + 60001):
            response = self.client.get('/api/v1/environment/overview', {'site_id': self.site.pk})
        temperature = next(item for item in response.data['channels'] if item['measurement_key'] == 'temperature_c')
        self.assertIsNone(temperature['latest_value'])
        self.assertFalse(temperature['is_current'])

    def test_transfer_clears_all_capture_markers_and_anchor_reference(self):
        self.anchor_online()
        self.deliver()
        self.node.refresh_from_db()
        destination = Site.objects.create(organisation=self.site.organisation, name='Transfer', code='TRANSFER')
        mutate(self.user, 'devices', self.node.pk, dict(action='transfer', expected_version=self.node.version,
            operation_id=str(uuid4()), reason='Isolated transfer test', destination_site=destination.pk,
            confirmed_relationships=preview_transfer(self.node, destination)))
        self.node.refresh_from_db()
        for field in ('communication_observed_at_ms', 'telemetry_observed_at_ms', 'battery_observed_at_ms',
                      'location_captured_at_ms', 'location_anchor_id'):
            self.assertIsNone(getattr(self.node, field), field)
        self.assertEqual(self.node.status, 'OFFLINE')

    def test_provision_confirmation_does_not_invent_online_evidence(self):
        self.node.commissioned = False
        self.node.status = 'OFFLINE'
        self.node.save()
        command = DeviceCommand.objects.create(gateway=self.gateway, node=self.node, actor=self.user,
            kind='PROVISION', payload={}, expires_at=timezone.now() + timedelta(minutes=1))
        command_result(self.gateway, {'command_id': str(command.pk), 'node_id': self.node.pk,
            'hardware_id': self.node.hardware_id, 'state': 'DEVICE_CONFIRMED'})
        self.node.refresh_from_db()
        self.assertTrue(self.node.commissioned)
        self.assertEqual(self.node.status, 'OFFLINE')
        self.assertIsNone(self.node.communication_observed_at_ms)
