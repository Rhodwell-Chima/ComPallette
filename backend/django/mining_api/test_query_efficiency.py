from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from .models import (
    Asset, DeviceCapability, GatewayRegistration, IngestedEvent, LocationObservation,
    MeasurementReading, Node, Organisation, Personnel, Site, SiteMembership, Zone,
)


class QueryEfficiencyTests(TestCase):
    now = 1_800_000_000_000

    def setUp(self):
        self.org = Organisation.objects.create(name='Query efficiency', slug='query-efficiency')
        self.site = Site.objects.create(organisation=self.org, name='Registry', code='REG')
        self.hidden_site = Site.objects.create(organisation=self.org, name='Hidden', code='HIDDEN')
        self.zone = Zone.objects.create(site=self.site, name='Workshop', code='WORKSHOP')
        self.user = get_user_model().objects.create_user(username='query-viewer')
        SiteMembership.objects.create(
            user=self.user, organisation=self.org, site=self.site, role='VIEWER',
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def node(self, index):
        return Node.objects.create(
            node_id=f'QUERY-{index:02d}', organisation=self.org, site=self.site,
            role='ANCHOR', commissioned=True, is_simulated=False,
            zone_ref=self.zone, installation_zone=self.zone, current_zone=self.zone.code,
            location_evidence='CONFIRMED', location_captured_at_ms=self.now,
            communication_observed_at_ms=self.now, telemetry_observed_at_ms=self.now,
            battery_observed_at_ms=self.now, latest_co=0, battery_v=3.7,
        )

    def assign(self, node, kind):
        if kind == 'personnel':
            return Personnel.objects.create(
                organisation=self.org, site=self.site, identifier=node.pk,
                display_name=f'Person {node.pk}', assigned_node=node,
            )
        if kind == 'assets':
            return Asset.objects.create(
                organisation=self.org, site=self.site, identifier=node.pk,
                name=f'Asset {node.pk}', assigned_node=node,
            )

    def get_counted(self, url, params=None):
        with patch('mining_api.time_policy.now_ms', return_value=self.now):
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(url, params or {})
                data = response.json()
        self.assertEqual(response.status_code, 200, data)
        return data, len(queries)

    def assert_registry_scaling(self, first_assignment):
        nodes = [self.node(0)]
        assignments = {nodes[0].pk: first_assignment}
        self.assign(nodes[0], first_assignment)
        one, one_queries = self.get_counted('/api/v1/nodes', {'site': self.site.pk})
        self.assertEqual(one['count'], 1)
        for index in range(1, 10):
            node = self.node(index)
            nodes.append(node)
            kind = (None, 'personnel', 'assets')[index % 3]
            assignments[node.pk] = kind
            self.assign(node, kind)
        Node.objects.create(node_id='HIDDEN', organisation=self.org, site=self.hidden_site)

        ten, ten_queries = self.get_counted('/api/v1/nodes', {'site': self.site.pk})
        self.assertEqual(ten['count'], 10)
        self.assertEqual([row['node_id'] for row in ten['nodes']], [node.pk for node in nodes])
        self.assertEqual(ten['nodes'][0], one['nodes'][0])
        self.assertEqual(ten_queries, one_queries)
        self.assertLessEqual(ten_queries, 3)
        for row in ten['nodes']:
            kind = assignments[row['node_id']]
            self.assertEqual(row['site_name'], self.site.name)
            self.assertEqual(row['zone_name'], self.zone.name)
            self.assertEqual(row.get('assigned_person'),
                             f'Person {row["node_id"]}' if kind == 'personnel' else None)
            self.assertEqual(row.get('assigned_asset'),
                             f'Asset {row["node_id"]}' if kind == 'assets' else None)
            self.assertEqual(row['status'], 'ONLINE')
            self.assertEqual(row['latest_co'], 0)
            self.assertTrue(row['location_is_current'])

    def test_registry_queries_scale_from_one_unassigned_to_ten_mixed_devices(self):
        self.assert_registry_scaling(None)

    def test_registry_queries_scale_from_one_person_assigned_to_ten_mixed_devices(self):
        self.assert_registry_scaling('personnel')

    def test_registry_queries_scale_from_one_asset_assigned_to_ten_mixed_devices(self):
        self.assert_registry_scaling('assets')

    def reading(self, node, seq, site=None):
        # Include a real zero, stale capture, and unauthenticated capture.
        return MeasurementReading.objects.create(
            node=node, site=site or self.site, measurement_key='co_ppm',
            value=seq - 1, unit='ppm', source_seq=seq, received_at=self.now + seq,
            captured_at_ms=self.now - (120_000 if seq == 2 else 1000),
            capture_uptime_ms=1000, clock_quality='SIGNED_SYNC', time_quality='TRUSTED',
            authenticated=seq != 3,
        )

    def assert_readings(self, rows, expected):
        self.assertEqual([row['id'] for row in rows], [reading.pk for reading in expected])
        for row, reading in zip(rows, expected):
            self.assertEqual(row['node_id'], reading.node_id)
            self.assertEqual(row['value'], reading.value)
            self.assertEqual(row['received_at'], reading.received_at)
            self.assertEqual(row['captured_at_ms'], reading.captured_at_ms)
            self.assertEqual(row['authenticated'], reading.authenticated)
            self.assertEqual(row['is_current'], reading.source_seq not in (2, 3))

    def assert_measurement_scaling(self, url, node, key, limit):
        readings = [self.reading(node, 1)]
        one, one_queries = self.get_counted(url)
        self.assert_readings(one[key], readings)
        readings.extend(self.reading(node, seq) for seq in range(2, 11))
        # Newer evidence at an inaccessible site must not enter either detail list.
        self.reading(node, 100, self.hidden_site)
        ten, ten_queries = self.get_counted(url)
        self.assert_readings(ten[key], list(reversed(readings)))
        self.assertEqual(ten_queries, one_queries)

        readings.extend(self.reading(node, seq) for seq in range(11, 29))
        bounded, bounded_queries = self.get_counted(url)
        self.assert_readings(bounded[key], list(reversed(readings))[:limit])
        self.assertEqual(bounded_queries, one_queries)

        for changes in ({'is_simulated': True}, {'is_simulated': False, 'sensor_health': {'co_ppm': False}}):
            Node.objects.filter(pk=node.pk).update(**changes)
            suppressed, _ = self.get_counted(url)
            self.assertEqual(len(suppressed[key]), limit)
            self.assertTrue(all(row['is_current'] is False for row in suppressed[key]))

    def test_node_detail_queries_are_bounded_with_multiple_measurements(self):
        node = self.node(0)
        person = self.assign(node, 'personnel')
        active = DeviceCapability.objects.create(
            node=node, measurement_key='co_ppm', display_name='CO', unit='ppm',
        )
        DeviceCapability.objects.create(
            node=node, measurement_key='temperature_c', display_name='Temperature', unit='C', active=False,
        )
        url = f'/api/v1/nodes/{node.pk}'
        self.assert_measurement_scaling(url, node, 'recent_measurements', 20)
        data, queries = self.get_counted(url)
        self.assertLessEqual(queries, 4)
        self.assertEqual(data['node']['assigned_person'], person.display_name)
        self.assertEqual(data['node']['site_name'], self.site.name)
        self.assertEqual([row['id'] for row in data['capabilities']], [active.pk])

    def test_entity_detail_queries_are_bounded_with_multiple_measurements(self):
        for index, kind in enumerate(('devices', 'personnel', 'assets')):
            with self.subTest(kind=kind):
                node = self.node(index)
                entity = node if kind == 'devices' else self.assign(node, kind)
                url = f'/api/v1/entities/{kind}/{entity.pk}'
                self.assert_measurement_scaling(url, node, 'measurements', 25)

    def test_detail_measurements_preserve_existing_site_scope(self):
        node = self.node(0)
        historical_site = Site.objects.create(organisation=self.org, name='Historical', code='HISTORY')
        SiteMembership.objects.create(
            user=self.user, organisation=self.org, site=historical_site, role='VIEWER',
        )
        current = self.reading(node, 1)
        historical = self.reading(node, 2, historical_site)
        self.reading(node, 3, self.hidden_site)
        detail, _ = self.get_counted(f'/api/v1/nodes/{node.pk}')
        self.assert_readings(detail['recent_measurements'], [historical, current])
        entity, _ = self.get_counted(f'/api/v1/entities/devices/{node.pk}')
        self.assert_readings(entity['measurements'], [current])

        hidden = Node.objects.create(node_id='HIDDEN', organisation=self.org, site=self.hidden_site)
        self.assertEqual(self.client.get('/api/v1/nodes', {'site': self.hidden_site.pk}).status_code, 404)
        self.assertEqual(self.client.get(f'/api/v1/nodes/{hidden.pk}').status_code, 404)
        self.assertEqual(self.client.get(f'/api/v1/entities/devices/{hidden.pk}').status_code, 404)

    def test_environment_history_requires_real_observation_and_preserves_pagination_and_scope(self):
        node = self.node(0)
        gateway = GatewayRegistration.objects.create(
            node=node, site=self.site, credential_hash='unused-test-credential',
        )
        real = []
        for seq in range(1, 9):
            event = IngestedEvent.objects.create(
                node=node, site=self.site, gateway=gateway,
                event_type='TELEMETRY', sequence=seq, payload={},
            )
            reading = self.reading(node, seq)
            reading.source_event = event
            reading.save(update_fields=['source_event'])
            if seq <= 7:
                LocationObservation.objects.create(
                    node=node, site=self.site, event=event, simulated=seq == 7,
                )
            if seq <= 6:
                real.append(reading)
        # A reading without a source event also has no qualifying observation.
        self.reading(node, 9)
        other_channel = MeasurementReading.objects.create(
            node=node, site=self.site, source_event=real[-1].source_event,
            measurement_key='temperature_c', value=20, unit='C', source_seq=6,
            received_at=self.now + 6,
        )
        hidden = Node.objects.create(node_id='HIDDEN', organisation=self.org, site=self.hidden_site)
        hidden_event = IngestedEvent.objects.create(
            node=hidden, site=self.hidden_site, gateway=gateway,
            event_type='TELEMETRY', sequence=10, payload={},
        )
        LocationObservation.objects.create(
            node=hidden, site=self.hidden_site, event=hidden_event, simulated=False,
        )
        hidden_reading = self.reading(hidden, 10, self.hidden_site)
        hidden_reading.source_event = hidden_event
        hidden_reading.save(update_fields=['source_event'])

        # Physical evidence must describe the same device and immutable site.
        # Invalid imported references must neither appear nor inflate totals.
        other_node = Node.objects.create(node_id='OTHER-QUERY', organisation=self.org, site=self.site)
        for seq, observed_node, observed_site in (
                (11, other_node, self.site), (12, node, self.hidden_site)):
            event = IngestedEvent.objects.create(node=node, site=self.site, gateway=gateway,
                event_type='TELEMETRY', sequence=seq, payload={})
            LocationObservation.objects.create(node=observed_node, site=observed_site,
                event=event, simulated=False)
            reading = self.reading(node, seq)
            reading.source_event = event
            reading.save(update_fields=['source_event'])

        url = '/api/v1/environment/readings'
        params = {'site': self.site.pk, 'key': f'{node.pk}:co_ppm', 'page_size': 5}
        with CaptureQueriesContext(connection) as queries:
            first, _ = self.get_counted(url, params)
        count_queries = [query['sql'] for query in queries
                         if 'COUNT(' in query['sql'].upper()
                         and MeasurementReading._meta.db_table in query['sql']]
        self.assertEqual(len(count_queries), 1)
        self.assertNotIn(IngestedEvent._meta.db_table, count_queries[0])
        self.assertEqual((first['total'], first['page'], first['page_size'], first['total_pages']),
                         (6, 1, 5, 2))
        self.assert_readings(first['readings'], list(reversed(real))[:5])
        second, _ = self.get_counted(url, {**params, 'page': 2})
        self.assert_readings(second['readings'], real[:1])
        self.assertEqual((second['total'], second['page'], second['total_pages']), (6, 2, 2))

        unfiltered, _ = self.get_counted(url, {'site': self.site.pk})
        self.assertEqual(unfiltered['total'], 7)
        self.assertEqual({row['id'] for row in unfiltered['readings']},
                         {reading.pk for reading in real} | {other_channel.pk})
        self.assertEqual(self.client.get(url, {'site': self.hidden_site.pk}).status_code, 404)
