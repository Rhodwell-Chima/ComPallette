from django.conf import settings
from django.db import models


class RejectedEvent(models.Model):
    """Bounded device-authenticated rejection evidence; never raw traffic."""
    site_id = models.PositiveBigIntegerField()
    gateway_id = models.PositiveBigIntegerField()
    hardware_id = models.CharField(max_length=32)
    body_digest = models.CharField(max_length=64)
    reason = models.CharField(max_length=24)
    transport = models.CharField(max_length=8)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=['site_id', '-created_at'], name='rejection_site_time_idx')]


class WorkerHealth(models.Model):
    """Two bounded last-reporter snapshots, never a timer-fed health promise."""
    role = models.CharField(max_length=16, primary_key=True)
    process_id = models.UUIDField()
    started_at = models.DateTimeField()
    last_loop_at = models.DateTimeField()
    last_success_at = models.DateTimeField(null=True)
    connected = models.BooleanField(default=False)
    state = models.CharField(max_length=16)
    error_code = models.CharField(max_length=16, blank=True)
    metrics = models.JSONField(default=dict)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(role__in=['mqtt', 'watchdog']),
                                              name='worker_health_fixed_roles')]


class LoginAttemptState(models.Model):
    """Credential failures shared by operator API and Django admin login."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, primary_key=True,
                               on_delete=models.CASCADE, related_name='login_attempt_state')
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(failed_attempts__lte=5),
                                              name='login_failures_at_most_five')]


class NodeRole(models.TextChoices):
    WEARABLE = 'WEARABLE', 'Wearable Miner Badge'
    ANCHOR = 'ANCHOR', 'Stationary Infrastructure Anchor'
    GATEWAY = 'GATEWAY', 'Surface/Shaft Gateway Bridge'

class NodeStatus(models.TextChoices):
    ONLINE = 'ONLINE', 'Active Online'
    STALE = 'STALE', 'Stale / Missing Heartbeats'
    OFFLINE = 'OFFLINE', 'Communication Lost'

class AlertSeverity(models.TextChoices):
    INFO = 'INFO', 'Informational'
    WARNING = 'WARNING', 'Warning Hazard'
    CRITICAL = 'CRITICAL', 'Critical Emergency'

class AlertStatus(models.TextChoices):
    NEW = 'NEW', 'Unacknowledged Alarm'
    ACKNOWLEDGED = 'ACKNOWLEDGED', 'Under Investigation'
    INVESTIGATING = 'INVESTIGATING', 'Assigned for Investigation'
    RESOLVED = 'RESOLVED', 'Cleared & Closed'

class ProvisioningStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending Assignment'
    ASSIGNED = 'ASSIGNED', 'Assigned & Dispatched'
    CONFIRMED = 'CONFIRMED', 'Commissioned & Active'


class LocationEvidence(models.TextChoices):
    CURRENT = 'CURRENT', 'Current direct anchor link'
    CONFIRMED = 'CONFIRMED', 'Confirmed direct evidence'
    TRANSITIONING = 'TRANSITIONING', 'Transitioning between anchors'
    AMBIGUOUS = 'AMBIGUOUS', 'Ambiguous anchor evidence'
    LAST_KNOWN = 'LAST_KNOWN', 'Stale last-known zone'
    ESTIMATED = 'ESTIMATED', 'Estimated zone'
    UNKNOWN = 'UNKNOWN', 'Unknown or unassigned'


class MembershipRole(models.TextChoices):
    ORG_ADMIN = 'ORG_ADMIN', 'Organisation Administrator'
    SITE_ADMIN = 'SITE_ADMIN', 'Site Administrator'
    OPERATIONS = 'OPERATIONS', 'Operations Controller'
    SAFETY = 'SAFETY', 'Safety Officer'
    TECHNICIAN = 'TECHNICIAN', 'Technician'
    VIEWER = 'VIEWER', 'Read-only Viewer'


class Organisation(models.Model):
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Site(models.Model):
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name='sites')
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=32)
    industry = models.CharField(max_length=40, default='MINING')
    timezone = models.CharField(max_length=64, default='Africa/Lusaka')
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['organisation', 'code'], name='unique_site_code_per_org')]

    def __str__(self):
        return f'{self.organisation.name} / {self.name}'


class Structure(models.Model):
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name='structures')
    name = models.CharField(max_length=120)
    structure_type = models.CharField(max_length=40, default='FACILITY')
    description = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['site', 'name'], name='unique_structure_name_per_site')]


class Level(models.Model):
    structure = models.ForeignKey(Structure, on_delete=models.CASCADE, related_name='levels')
    name = models.CharField(max_length=120)
    sort_order = models.IntegerField(default=0)
    description = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['sort_order', 'name']
        constraints = [models.UniqueConstraint(fields=['structure', 'name'], name='unique_level_name_per_structure')]


class Zone(models.Model):
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name='zones')
    level = models.ForeignKey(Level, null=True, blank=True, on_delete=models.SET_NULL, related_name='zones')
    code = models.CharField(max_length=64)
    name = models.CharField(max_length=120)
    zone_type = models.CharField(max_length=40, default='OPERATIONAL')
    description = models.TextField(blank=True, default='')
    is_restricted = models.BooleanField(default=False)
    is_hazardous = models.BooleanField(default=False)
    geometry = models.JSONField(default=dict, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['code']
        constraints = [models.UniqueConstraint(fields=['site', 'code'], name='unique_zone_code_per_site')]

    def __str__(self):
        return f'{self.site.code} / {self.code}'


class FacilityLayout(models.Model):
    site = models.OneToOneField(Site, on_delete=models.CASCADE, related_name='layout')
    version = models.PositiveIntegerField(default=1)
    geometry = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class SiteMembership(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='compallette_memberships')
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name='memberships')
    site = models.ForeignKey(Site, null=True, blank=True, on_delete=models.CASCADE, related_name='memberships')
    role = models.CharField(max_length=24, choices=MembershipRole.choices, default=MembershipRole.VIEWER)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'organisation', 'site'], name='unique_user_organisation_site_membership')]


class OperationalRole(models.TextChoices):
    UNDERGROUND_MINER = 'UNDERGROUND_MINER', 'Underground miner'
    SHIFT_SUPERVISOR = 'SHIFT_SUPERVISOR', 'Shift supervisor'
    MAINTENANCE_TECHNICIAN = 'MAINTENANCE_TECHNICIAN', 'Maintenance technician'
    EQUIPMENT_OPERATOR = 'EQUIPMENT_OPERATOR', 'Equipment operator'
    SAFETY_OFFICER = 'SAFETY_OFFICER', 'Safety officer'


class Personnel(models.Model):
    EMPLOYMENT_STATUSES = [('ACTIVE', 'Active'), ('INACTIVE', 'Inactive')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='personnel_identities')
    archived = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name='personnel')
    site = models.ForeignKey(Site, null=True, blank=True, on_delete=models.SET_NULL, related_name='personnel')
    identifier = models.CharField(max_length=32)
    display_name = models.CharField(max_length=120)
    operational_role = models.CharField(max_length=32, choices=OperationalRole.choices, null=True, blank=True)
    team = models.CharField(max_length=80, blank=True, default='')
    employment_status = models.CharField(max_length=24, default='ACTIVE')
    assigned_node = models.OneToOneField('Node', null=True, blank=True, on_delete=models.SET_NULL, related_name='assigned_person')

    class Meta:
        ordering = ['display_name', 'identifier']
        constraints = [models.UniqueConstraint(fields=['organisation', 'identifier'], name='person_identifier_per_org'), models.UniqueConstraint(fields=['organisation', 'user'], condition=models.Q(user__isnull=False), name='person_user_per_org')]


class Asset(models.Model):
    archived = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name='assets')
    site = models.ForeignKey(Site, null=True, blank=True, on_delete=models.SET_NULL, related_name='assets')
    identifier = models.CharField(max_length=32)
    name = models.CharField(max_length=120)
    asset_type = models.CharField(max_length=80, blank=True, default='')
    operational_status = models.CharField(max_length=24, default='ACTIVE')
    assigned_node = models.OneToOneField('Node', null=True, blank=True, on_delete=models.SET_NULL, related_name='assigned_asset')

    class Meta:
        ordering = ['name', 'identifier']
        constraints = [models.UniqueConstraint(fields=['organisation', 'identifier'], name='asset_identifier_per_org')]


class DeviceCapability(models.Model):
    node = models.ForeignKey('Node', on_delete=models.CASCADE, related_name='capabilities')
    measurement_key = models.CharField(max_length=48)
    display_name = models.CharField(max_length=80)
    unit = models.CharField(max_length=24)
    warning_threshold = models.FloatField(null=True, blank=True)
    critical_threshold = models.FloatField(null=True, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['node', 'measurement_key'], name='unique_node_measurement_capability')]


class MeasurementReading(models.Model):
    site = models.ForeignKey('Site', null=True, on_delete=models.PROTECT)
    source_event = models.ForeignKey('IngestedEvent', null=True, on_delete=models.PROTECT)
    node = models.ForeignKey('Node', on_delete=models.CASCADE, related_name='measurements')
    capability = models.ForeignKey(DeviceCapability, null=True, blank=True, on_delete=models.SET_NULL, related_name='readings')
    measurement_key = models.CharField(max_length=48)
    value = models.FloatField()
    quality = models.JSONField(null=True, blank=True)
    captured_at_ms = models.BigIntegerField(null=True, blank=True)
    capture_uptime_ms = models.BigIntegerField(null=True, blank=True)
    clock_quality = models.CharField(max_length=16, null=True, blank=True)
    time_quality = models.CharField(max_length=20, null=True, blank=True)
    authenticated = models.BooleanField(null=True, blank=True)
    unit = models.CharField(max_length=24)
    source_seq = models.PositiveIntegerField(default=0)
    received_at = models.BigIntegerField()
    zone = models.CharField(max_length=64, blank=True, default='')

    class Meta:
        ordering = ['-received_at']
        constraints = [models.UniqueConstraint(fields=['node', 'measurement_key', 'source_seq'], name='unique_measurement_source_event')]
        indexes = [
            models.Index(fields=['measurement_key', '-received_at']),
            models.Index(fields=['node', '-received_at'], name='reading_node_time_idx'),
            models.Index(fields=['site', 'node', 'measurement_key', '-received_at'],
                         include=['source_event'], name='reading_stream_time_idx'),
        ]


class Node(models.Model):
    archived = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    commissioned = models.BooleanField(default=False)
    hardware_id = models.CharField(max_length=32, null=True, blank=True, unique=True)
    # Historical attribution only. Live authentication always uses hardware_id.
    retired_hardware_id = models.CharField(max_length=32, null=True, blank=True, editable=False)
    installation_zone = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.PROTECT, related_name='installed_nodes')
    """Represents any tracked physical or simulated node in the mine network."""
    node_id = models.CharField(max_length=32, primary_key=True)
    role = models.CharField(max_length=24, choices=NodeRole.choices, default=NodeRole.WEARABLE)
    current_zone = models.CharField(max_length=64, default='UNASSIGNED')
    last_seen_ts = models.BigIntegerField(default=0)
    last_seq = models.PositiveIntegerField(default=0)
    battery_v = models.FloatField(null=True, blank=True)
    free_heap = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, choices=NodeStatus.choices, default=NodeStatus.ONLINE)
    is_simulated = models.BooleanField(default=True)
    sensor_ok = models.BooleanField(default=True)
    sensor_health = models.JSONField(null=True, blank=True)
    diagnostics = models.JSONField(null=True, blank=True)
    latest_co = models.FloatField(null=True, blank=True)
    latest_temp = models.FloatField(null=True, blank=True)
    latest_hum = models.FloatField(null=True, blank=True)
    latest_pressure = models.FloatField(null=True, blank=True, help_text="Atmospheric pressure in Pa")
    latest_gas_resistance = models.BigIntegerField(null=True, blank=True, help_text="Gas resistance in Ohms from BME688")
    organisation = models.ForeignKey(Organisation, null=True, blank=True, on_delete=models.SET_NULL, related_name='nodes')
    site = models.ForeignKey(Site, null=True, blank=True, on_delete=models.SET_NULL, related_name='nodes')
    zone_ref = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.SET_NULL, related_name='nodes')
    location_evidence = models.CharField(max_length=16, choices=LocationEvidence.choices, default=LocationEvidence.UNKNOWN)
    location_observed_at = models.BigIntegerField(default=0)
    communication_observed_at_ms = models.BigIntegerField(null=True, blank=True)
    telemetry_observed_at_ms = models.BigIntegerField(null=True, blank=True)
    battery_observed_at_ms = models.BigIntegerField(null=True, blank=True)
    location_captured_at_ms = models.BigIntegerField(null=True, blank=True)
    location_anchor_id = models.CharField(max_length=32, null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['node_id']
        verbose_name = 'Subterranean Node'
        verbose_name_plural = 'Subterranean Nodes'

    def __str__(self):
        return f"{self.node_id} ({self.role}) @ {self.current_zone}"


class TelemetryRecord(models.Model):
    site = models.ForeignKey('Site', null=True, on_delete=models.PROTECT)
    source_event = models.ForeignKey('IngestedEvent', null=True, on_delete=models.PROTECT)
    """Time-series sensor telemetry received from underground wearable tags."""
    node = models.ForeignKey(Node, on_delete=models.PROTECT, related_name='telemetry')
    seq = models.PositiveIntegerField()
    zone = models.CharField(max_length=64, blank=True, default='')
    co_ppm = models.FloatField(null=True, blank=True)
    temp_c = models.FloatField(null=True, blank=True)
    humidity_pct = models.FloatField(null=True, blank=True)
    fall_detected = models.BooleanField(default=False)
    battery_v = models.FloatField(null=True, blank=True)
    is_simulated = models.BooleanField(default=True)
    sensor_ok = models.BooleanField(default=True)
    uptime_ms = models.BigIntegerField(default=0)
    received_at = models.BigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('node', 'seq')
        ordering = ['-received_at']
        indexes = [
            models.Index(fields=['node', '-received_at']),
            models.Index(fields=['site', '-received_at'], name='telemetry_site_time_idx'),
        ]
        verbose_name = 'Telemetry Record'
        verbose_name_plural = 'Telemetry Records'

    def __str__(self):
        return f"{self.node_id} #{self.seq} - CO {self.co_ppm} ppm"


class SafetyAlert(models.Model):
    site = models.ForeignKey('Site', null=True, on_delete=models.PROTECT)
    source_event = models.ForeignKey('IngestedEvent', null=True, on_delete=models.PROTECT)
    """Safety hazard alarms with an auditable acknowledgement and resolution lifecycle."""
    node = models.ForeignKey(Node, on_delete=models.PROTECT, related_name='alerts')
    zone = models.CharField(max_length=64, blank=True, default='')
    severity = models.CharField(max_length=16, choices=AlertSeverity.choices, default=AlertSeverity.WARNING)
    alert_code = models.CharField(max_length=32)
    details = models.TextField(blank=True, default='')
    trigger_value = models.FloatField(default=0.0)
    status = models.CharField(max_length=16, choices=AlertStatus.choices, default=AlertStatus.NEW)
    seq = models.PositiveIntegerField(default=0)
    created_at = models.BigIntegerField()
    acknowledged_at = models.BigIntegerField(null=True, blank=True)
    acknowledged_by = models.CharField(max_length=64, blank=True, default='')
    resolved_at = models.BigIntegerField(null=True, blank=True)
    resolved_by = models.CharField(max_length=64, blank=True, default='')
    resolution_notes = models.TextField(blank=True, default='')
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='assigned_safety_alerts')
    assigned_at = models.BigIntegerField(null=True, blank=True)
    investigation_notes = models.TextField(blank=True, default='')

    class Meta:
        unique_together = ('node', 'seq', 'alert_code')
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'severity']),
        ]
        verbose_name = 'Safety Alert'
        verbose_name_plural = 'Safety Alerts'

    def __str__(self):
        return f"[{self.severity}] {self.alert_code} - {self.node_id} ({self.status})"


class AuditEntry(models.Model):
    actor_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    entity_type = models.CharField(max_length=32, blank=True)
    entity_id = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    """Chronological operations ledger capturing officer actions and system events."""
    timestamp = models.BigIntegerField()
    actor = models.CharField(max_length=64)
    action = models.CharField(max_length=32)
    details = models.TextField(blank=True, default='')
    site = models.ForeignKey(Site, null=True, blank=True, on_delete=models.SET_NULL, related_name='audit_entries')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-timestamp']
        verbose_name = 'Audit Entry'
        verbose_name_plural = 'Audit Log Entries'

    def __str__(self):
        return f"{self.action} by {self.actor} @ {self.timestamp}"


class ProvisioningRequest(models.Model):
    """Tracks uncommissioned physical ESP32 nodes discovered via Option 1 mesh beacons."""
    chip_id = models.CharField(max_length=16, primary_key=True)
    chip_mac = models.CharField(max_length=24, blank=True, default='')
    mesh_node_id = models.BigIntegerField(default=0)
    fw_version = models.CharField(max_length=16, default='1.1.0')
    battery_v = models.FloatField(default=0.0)
    mq_healthy = models.BooleanField(default=False)
    mpu_healthy = models.BooleanField(default=False)
    status = models.CharField(max_length=16, choices=ProvisioningStatus.choices, default=ProvisioningStatus.PENDING)

    # Assigned fields once dispatcher commissions the node
    assigned_id = models.CharField(max_length=32, blank=True, default='')
    assigned_role = models.CharField(max_length=24, choices=NodeRole.choices, default=NodeRole.WEARABLE)
    assigned_zone = models.CharField(max_length=64, blank=True, default='')
    assigned_by = models.CharField(max_length=64, blank=True, default='')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        verbose_name = 'Provisioning Request'
        verbose_name_plural = 'Provisioning Requests'

    def __str__(self):
        return f"Chip #{self.chip_id} ({self.status}) -> {self.assigned_id or 'Unassigned'}"


from .domain_models import (DeviceAssignment, AssetCustody, PlatformOperation, SiteTransfer,
                            GatewayRegistration, DeviceDiscovery, IngestedEvent,
                            LocationObservation, DeviceCommand, QuarantinedEvent)
