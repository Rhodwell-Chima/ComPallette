from rest_framework import serializers
from .models import (
    Asset, AuditEntry, DeviceCapability, FacilityLayout, Level, MeasurementReading,
    LocationEvidence, Node, OperationalRole, Organisation, Personnel, ProvisioningRequest, SafetyAlert, Site, TelemetryRecord,
    Structure, Zone, SiteMembership,
)
from .personnel import wearable_location
from .time_policy import (observation_fields, node_freshness, communication_status,
                          prime_anchor_cache, location_current, qualified_anchor,
                          anchor_for, LOCATION_MAX_AGE_MS)
from types import SimpleNamespace


def location_fields(node):
    fields = observation_fields()
    if node and node.location_captured_at_ms is not None:
        fields = observation_fields(SimpleNamespace(captured_at_ms=node.location_captured_at_ms,
            capture_uptime_ms=None, clock_quality='SIGNED_SYNC', time_quality='TRUSTED', authenticated=True),
            maximum=LOCATION_MAX_AGE_MS)
        fields['is_current'] = location_current(node)
    return fields


class ProjectionListSerializer(serializers.ListSerializer):
    def to_representation(self, data):
        records = list(data.all() if hasattr(data, 'all') else data)
        nodes = [record if isinstance(record, Node) else record.assigned_node for record in records]
        prime_anchor_cache([node for node in nodes if node],
                           [record.asset_anchor_id for record in records if getattr(record, 'asset_anchor_id', None)])
        return super().to_representation(records)


class ObservationSerializerMixin:
    def to_representation(self, instance):
        data = super().to_representation(instance)
        record = instance if isinstance(instance, MeasurementReading) else instance.source_event
        data.update(observation_fields(record))
        if getattr(instance, 'is_simulated', False):
            data['is_current'] = False
        return data

class NodeSerializer(serializers.ModelSerializer):
    site_name = serializers.CharField(source='site.name', read_only=True)
    zone_name = serializers.CharField(source='zone_ref.name', read_only=True)
    assigned_person = serializers.CharField(source='assigned_person.display_name', read_only=True)
    assigned_asset = serializers.CharField(source='assigned_asset.name', read_only=True)

    class Meta:
        model = Node
        exclude = ('retired_hardware_id',)
        list_serializer_class = ProjectionListSerializer

    def to_representation(self, node):
        data = super().to_representation(node)
        data.update(node_freshness(node))
        data['status'] = communication_status(node)
        if not data['telemetry_is_current']:
            for name in ('latest_co', 'latest_temp', 'latest_hum', 'latest_pressure', 'latest_gas_resistance'):
                data[name] = None
        if not data['battery_is_current']:
            data['battery_v'] = None
        if not data['location_is_current'] and data['location_evidence'] in ('CURRENT', 'CONFIRMED'):
            data['location_evidence'] = 'LAST_KNOWN' if node.current_zone != 'UNASSIGNED' else 'UNKNOWN'
        return data


class TelemetryRecordSerializer(ObservationSerializerMixin, serializers.ModelSerializer):
    node_id = serializers.CharField(source='node.node_id', read_only=True)

    class Meta:
        model = TelemetryRecord
        fields = [
            'id', 'node_id', 'seq', 'zone', 'co_ppm', 'temp_c',
            'humidity_pct', 'fall_detected', 'battery_v',
            'is_simulated', 'sensor_ok', 'uptime_ms', 'received_at'
        ]


class SafetyAlertSerializer(ObservationSerializerMixin, serializers.ModelSerializer):
    node_id = serializers.CharField(source='node.node_id', read_only=True)
    assigned_to_username = serializers.CharField(source='assigned_to.username', read_only=True)

    class Meta:
        model = SafetyAlert
        fields = [
            'id', 'node_id', 'zone', 'severity', 'alert_code', 'details',
            'trigger_value', 'status', 'seq', 'created_at',
            'acknowledged_at', 'acknowledged_by',
            'resolved_at', 'resolved_by', 'resolution_notes',
            'assigned_to', 'assigned_to_username', 'assigned_at', 'investigation_notes',
        ]


class AuditEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditEntry
        fields = ['id', 'timestamp', 'actor', 'action', 'details', 'site']


class ProvisioningRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProvisioningRequest
        fields = '__all__'


class OrganisationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organisation
        fields = ['id', 'name', 'slug', 'active']


class SiteSerializer(serializers.ModelSerializer):
    organisation_name = serializers.CharField(source='organisation.name', read_only=True)

    def validate(self, attrs):
        if self.instance and attrs.get('organisation', self.instance.organisation) != self.instance.organisation:
            raise serializers.ValidationError('Site organisation cannot be changed.')
        return attrs

    class Meta:
        model = Site
        fields = ['id', 'organisation', 'organisation_name', 'name', 'code', 'industry', 'timezone', 'active']


class StructureSerializer(serializers.ModelSerializer):
    class Meta:
        model = Structure
        fields = ['id', 'site', 'name', 'structure_type', 'description']


class LevelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Level
        fields = ['id', 'structure', 'name', 'sort_order', 'description']


class ZoneSerializer(serializers.ModelSerializer):
    level_name = serializers.CharField(source='level.name', read_only=True)

    def validate(self, attrs):
        site = attrs.get('site', getattr(self.instance, 'site', None))
        level = attrs.get('level', getattr(self.instance, 'level', None))
        if self.instance and site != self.instance.site:
            raise serializers.ValidationError('Zone site cannot be changed.')
        if level and level.structure.site_id != site.pk:
            raise serializers.ValidationError('Level and zone must belong to the same site.')
        return attrs

    class Meta:
        model = Zone
        fields = ['id', 'site', 'level', 'level_name', 'code', 'name', 'zone_type', 'description', 'is_restricted', 'is_hazardous', 'geometry', 'active']


class FacilityLayoutSerializer(serializers.ModelSerializer):
    class Meta:
        model = FacilityLayout
        fields = ['site', 'version', 'geometry', 'updated_at']


class PersonnelSerializer(serializers.ModelSerializer):
    operational_role = serializers.ChoiceField(
        choices=OperationalRole.choices, allow_null=True, required=False,
        error_messages={'invalid_choice': 'Select a supported operational role or leave it unassigned.'},
    )
    operational_role_label = serializers.CharField(source='get_operational_role_display', read_only=True)
    employment_status = serializers.ChoiceField(choices=Personnel.EMPLOYMENT_STATUSES, required=False)
    node_id = serializers.CharField(source='assigned_node.node_id', read_only=True)
    current_zone = serializers.CharField(source='assigned_node.current_zone', read_only=True)
    location_evidence = serializers.CharField(source='assigned_node.location_evidence', read_only=True)
    location_observed_at = serializers.IntegerField(source='assigned_node.location_observed_at', read_only=True)
    node_status = serializers.CharField(source='assigned_node.status', read_only=True)

    class Meta:
        model = Personnel
        read_only_fields = ['assigned_node', 'archived']
        fields = [
            'id', 'organisation', 'site', 'identifier', 'display_name', 'operational_role',
            'operational_role_label', 'team', 'employment_status', 'assigned_node', 'node_id',
            'current_zone', 'location_evidence', 'location_observed_at', 'node_status', 'archived',
        ]
        validators = []
        list_serializer_class = ProjectionListSerializer

    def validate(self, attrs):
        if Personnel.objects.filter(organisation=attrs['organisation'], identifier=attrs['identifier']).exists():
            raise serializers.ValidationError({'identifier': 'This personnel ID is already used in this organisation.'})
        return attrs

    def to_representation(self, person):
        data = super().to_representation(person)
        data.update(location_fields(None))
        if person.assigned_node:
            data['node_status'] = communication_status(person.assigned_node)
        if person.assigned_node and person.assigned_node.site_id != person.site_id:
            data.update(assigned_node=None, node_id=None, node_status=None)
        node = wearable_location(person)
        if node is None:
            data.update(current_zone=None, location_evidence=LocationEvidence.UNKNOWN, location_observed_at=None)
        else:
            data.update(location_fields(node))
            if not data['is_current'] and data['location_evidence'] in ('CURRENT', 'CONFIRMED'):
                data['location_evidence'] = LocationEvidence.LAST_KNOWN
        return data


class AssetSerializer(serializers.ModelSerializer):
    node_id = serializers.CharField(source='assigned_node.node_id', read_only=True)
    current_zone = serializers.CharField(source='assigned_node.current_zone', read_only=True)
    location_evidence = serializers.CharField(source='assigned_node.location_evidence', read_only=True)
    location_observed_at = serializers.IntegerField(source='assigned_node.location_observed_at', read_only=True)
    node_status = serializers.CharField(source='assigned_node.status', read_only=True)

    class Meta:
        model = Asset
        fields = ['id', 'organisation', 'site', 'identifier', 'name', 'asset_type', 'operational_status', 'assigned_node', 'node_id', 'current_zone', 'location_evidence', 'location_observed_at', 'node_status', 'archived']
        read_only_fields = ['assigned_node', 'archived']
        validators = []
        list_serializer_class = ProjectionListSerializer

    def validate(self, attrs):
        if Asset.objects.filter(organisation=attrs['organisation'], identifier=attrs['identifier']).exists():
            raise serializers.ValidationError({'identifier': 'This asset ID is already used in this organisation.'})
        return attrs

    def to_representation(self, asset):
        from .assets import EVIDENCE

        data = super().to_representation(asset)
        node = asset.assigned_node
        data.update(location_fields(None))
        if node:
            data['node_status'] = communication_status(node)
        if node and (node.site_id != asset.site_id or node.organisation_id != asset.organisation_id):
            data.update(assigned_node=None, node_id=None, node_status=None)
        if node and not node.last_seen_ts:
            data['node_status'] = None
        observed = getattr(asset, 'asset_observed_at', None)
        data.update(
            current_zone=getattr(asset, 'asset_zone', None),
            location_evidence=EVIDENCE.get(getattr(asset, 'asset_observation_quality', None), 'UNKNOWN'),
            location_observed_at=int(observed.timestamp() * 1000) if observed else None,
            tracker_started_at=getattr(asset, 'tracker_started_at', None),
            custodian=None,
        )
        if observed and node and node.site_id == asset.site_id and node.organisation_id == asset.organisation_id:
            record = SimpleNamespace(**{field: getattr(asset, 'asset_' + field, None)
                for field in ('captured_at_ms', 'capture_uptime_ms', 'clock_quality', 'time_quality', 'authenticated')})
            data.update(observation_fields(record, maximum=LOCATION_MAX_AGE_MS))
            data['is_current'] = bool(data['is_current'] and data['location_evidence'] in ('CURRENT', 'CONFIRMED')
                and qualified_anchor(anchor_for(node, getattr(asset, 'asset_anchor_id', None)), node,
                                     data['current_zone']))
        if not data['is_current'] and data['location_evidence'] in ('CURRENT', 'CONFIRMED'):
            data['location_evidence'] = LocationEvidence.LAST_KNOWN
        if getattr(asset, 'custodian_id', None):
            data['custodian'] = {'id': asset.custodian_id, 'name': asset.custodian_name,
                                 'identifier': asset.custodian_identifier, 'started_at': asset.custody_started_at}
        return data


class DeviceCapabilitySerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceCapability
        fields = ['id', 'node', 'measurement_key', 'display_name', 'unit', 'warning_threshold', 'critical_threshold', 'active']


class MeasurementReadingSerializer(ObservationSerializerMixin, serializers.ModelSerializer):
    node_id = serializers.CharField(source='node.node_id', read_only=True)

    class Meta:
        model = MeasurementReading
        fields = ['id', 'node', 'node_id', 'capability', 'measurement_key', 'value', 'unit', 'source_seq', 'received_at', 'zone', 'quality']

    def to_representation(self, reading):
        data = super().to_representation(reading)
        if reading.node.is_simulated or (reading.node.sensor_health or {}).get(reading.measurement_key) is False:
            data['is_current'] = False
        return data


class LocationObservationSerializer(serializers.ModelSerializer):
    class Meta:
        from .models import LocationObservation
        model = LocationObservation
        fields = '__all__'

    def to_representation(self, observation):
        data = super().to_representation(observation)
        data.update(observation_fields(observation.event, maximum=LOCATION_MAX_AGE_MS))
        current = data['is_current'] and not observation.simulated and observation.quality in ('VALID', 'CONFIRMED')
        if current and observation.node.role == 'WEARABLE':
            current = qualified_anchor(anchor_for(observation.node, observation.anchor_id), observation.node,
                                       observation.reported_zone)
        data['is_current'] = bool(current)
        return data


class SiteMembershipSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    site_name = serializers.CharField(source='site.name', read_only=True)
    organisation_name = serializers.CharField(source='organisation.name', read_only=True)

    class Meta:
        model = SiteMembership
        fields = ['id', 'user', 'username', 'organisation', 'organisation_name', 'site', 'site_name', 'role', 'active']
