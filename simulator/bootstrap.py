"""Safe production-Docker bootstrap, key enrollment, and teardown for virtual ESP32 fleets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .docker_env import (
    compose_exec_backend_python,
    compose_running_services,
    parse_dotenv,
    pick_primary_host,
    resolve_https_ca_cert,
    resolve_mqtt_ca_cert,
    write_private_json,
)

DEFAULT_PROFILE_REL = Path("simulator") / ".state" / "profile.json"

_BOOTSTRAP_SCRIPT = r"""
import hashlib, json, os, re, secrets, sys
from pathlib import Path
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "compallette.settings")
django.setup()

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from mining_api.device_trust import ensure_device_key
from mining_api.installation import installation_id
from mining_api.models import (
    Asset, DeviceAssignment, GatewayRegistration, IngestedEvent, Node, Personnel, Site, Zone
)

opts = json.loads(sys.stdin.read())
site_sel = opts.get("site")
wearables_count = max(1, min(10, int(opts.get("wearables", 3))))
ensure_zones = bool(opts.get("ensure_zones", False))
gateway_id = str(opts.get("gateway_id", "GW-SIM-01")).strip()

if not re.fullmatch(r"(?:GW-SIM-|SIM-)[A-Za-z0-9_-]{1,18}", gateway_id) or len(gateway_id) > 23:
    print(json.dumps({"error": "Simulated gateway ID must match (GW-SIM-|SIM-)[A-Za-z0-9_-]{1,18} and <= 23 chars."}))
    sys.exit(0)

install_uuid = installation_id()

def ensure_sim_key(hw_id, site_pk, secret_hex=None):
    if not hw_id.startswith("SIM"):
        raise ValueError("Refusing to manage non-SIM hardware key.")
    key_dir = Path(settings.COMPALLETTE_DEVICE_KEY_DIR)
    key_file = key_dir / f"{hw_id}.json"
    if key_file.exists():
        try:
            existing = json.loads(key_file.read_text(encoding="utf-8"))
            if existing.get("site_id") != site_pk or existing.get("installation_id") != install_uuid:
                key_file.unlink()
            elif secret_hex and existing.get("key") != secret_hex:
                key_file.unlink()
        except Exception:
            key_file.unlink(missing_ok=True)
    return ensure_device_key(hw_id, site_pk, secret_hex=secret_hex).hex()

def next_sequence_for(node):
    max_ing = IngestedEvent.objects.filter(node=node).aggregate(m=Max("sequence"))["m"] or 0
    return max(int(node.last_seq or 0), int(max_ing), 0) + 10

sites_qs = Site.objects.select_related("organisation").filter(active=True, organisation__active=True)
if site_sel is not None and str(site_sel).strip():
    s = str(site_sel).strip()
    site = sites_qs.filter(pk=int(s)).first() if s.isdigit() else sites_qs.filter(code=s).first()
else:
    site = sites_qs.order_by("pk").first()

if site is None:
    print(json.dumps({"error": "No active Site found in Django. Create/bootstrap a site in the Cockpit first."}))
    sys.exit(0)

DEFAULT_ZONES = [
    ("SIM-PORTAL", "Surface Portal (Sim)", "PORTAL", False),
    ("SIM-LVL1-STA", "Level 1 Station (Sim)", "STATION", False),
    ("SIM-LVL2-NORTH", "Level 2 North Drift (Sim)", "DRIFT", False),
    ("SIM-LVL3-STOPE", "Level 3 Active Stope (Sim)", "STOPE", True),
]
PERSON_NAMES = [
    ("SIM-P01", "Moses Banda (Sim)", "UNDERGROUND_MINER", "Alpha Shift"),
    ("SIM-P02", "Chileshe Phiri (Sim)", "UNDERGROUND_MINER", "Alpha Shift"),
    ("SIM-P03", "Peter Mwape (Sim)", "SAFETY_OFFICER", "Gas Patrol"),
    ("SIM-P04", "Mutale Mulenga (Sim)", "MAINTENANCE_TECHNICIAN", "Mesh Maint"),
    ("SIM-P05", "Bwalya Tembo (Sim)", "EQUIPMENT_OPERATOR", "Haulage"),
    ("SIM-P06", "Chanda Lungu (Sim)", "SHIFT_SUPERVISOR", "Alpha Shift"),
]

with transaction.atomic():
    zones = list(Zone.objects.filter(site=site, active=True).order_by("pk"))
    if not zones or (ensure_zones and len(zones) < 4):
        for code, name, ztype, hazardous in DEFAULT_ZONES:
            z, _ = Zone.objects.get_or_create(
                site=site,
                code=code,
                defaults={
                    "name": name,
                    "zone_type": ztype,
                    "is_hazardous": hazardous,
                    "active": True,
                },
            )
            if not z.active:
                z.active = True
                z.save(update_fields=["active"])
        zones = list(Zone.objects.filter(site=site, active=True).order_by("pk"))

    if not zones:
        print(json.dumps({"error": "Site has no active zones."}))
        sys.exit(0)

    physical_nodes = list(
        Node.objects.filter(site=site, archived=False)
        .exclude(node_id__startswith="SIM-")
        .exclude(node_id__startswith="GW-SIM-")
        .values("node_id", "hardware_id", "role", "commissioned", "status", "current_zone")
        .order_by("role", "node_id")
    )

    active_zones = zones[:32]
    gw_hw = (
        "SIMGW01"
        if gateway_id == "GW-SIM-01"
        else f"SIMGW{hashlib.sha256(gateway_id.encode('utf-8')).hexdigest()[:8].upper()}"
    )
    gw_zone = active_zones[0]
    gw_node, _ = Node.objects.update_or_create(
        node_id=gateway_id,
        defaults={
            "hardware_id": gw_hw,
            "site": site,
            "organisation": site.organisation,
            "role": "GATEWAY",
            "commissioned": True,
            "archived": False,
            "is_simulated": False,
            "installation_zone": gw_zone,
            "zone_ref": gw_zone,
            "current_zone": gw_zone.code,
            "location_evidence": "CONFIRMED",
        },
    )
    gw_credential = secrets.token_urlsafe(32)
    gw_reg = GatewayRegistration.objects.filter(node=gw_node).first()
    if gw_reg is None:
        gw_reg = GatewayRegistration.objects.create(
            node=gw_node,
            site=site,
            active=True,
            credential_hash=make_password(gw_credential),
            credential_version=1,
            credentials_installed=True,
        )
    else:
        gw_reg.site = site
        gw_reg.active = True
        gw_reg.credentials_installed = True
        gw_reg.credential_hash = make_password(gw_credential)
        gw_reg.credential_version += 1
        gw_reg.save(update_fields=["site", "active", "credentials_installed", "credential_hash", "credential_version"])

    gw_key_hex = ensure_sim_key(gw_hw, site.pk)
    gw_info = {
        "node_id": gw_node.node_id,
        "hardware_id": gw_hw,
        "key_hex": gw_key_hex,
        "credential": gw_credential,
        "zone_code": gw_zone.code,
        "next_seq": next_sequence_for(gw_node),
    }

    anchors = []
    for idx, zone in enumerate(active_zones, start=1):
        anc_id = f"SIM-ANC-{idx:02d}"
        anc_hw = f"SIMANC{idx:02d}"
        anc_node, _ = Node.objects.update_or_create(
            node_id=anc_id,
            defaults={
                "hardware_id": anc_hw,
                "site": site,
                "organisation": site.organisation,
                "role": "ANCHOR",
                "commissioned": True,
                "archived": False,
                "is_simulated": False,
                "installation_zone": zone,
                "zone_ref": zone,
                "current_zone": zone.code,
                "location_evidence": "CONFIRMED",
            },
        )
        anc_key_hex = ensure_sim_key(anc_hw, site.pk)
        anchors.append({
            "node_id": anc_id,
            "hardware_id": anc_hw,
            "key_hex": anc_key_hex,
            "zone_code": zone.code,
            "zone_name": zone.name,
            "next_seq": next_sequence_for(anc_node),
        })

    User = get_user_model()
    actor = User.objects.filter(is_active=True).order_by("-is_superuser", "pk").first()
    wearables = []
    warnings = []
    if actor is None:
        warnings.append("No active Django user exists yet; Personnel DeviceAssignments were skipped.")

    for idx in range(1, wearables_count + 1):
        w_id = f"SIM-W{idx:02d}"
        w_hw = f"SIMTAG{idx:02d}"
        profile = "mq7_legacy" if (wearables_count >= 3 and idx == 3) else "bme688"
        anchor = anchors[(idx - 1) % len(anchors)]
        w_node, _ = Node.objects.update_or_create(
            node_id=w_id,
            defaults={
                "hardware_id": w_hw,
                "site": site,
                "organisation": site.organisation,
                "role": "WEARABLE",
                "commissioned": True,
                "archived": False,
                "is_simulated": False,
            },
        )
        w_key_hex = ensure_sim_key(w_hw, site.pk)
        p_id, p_name, p_role, p_team = PERSON_NAMES[(idx - 1) % len(PERSON_NAMES)]
        if idx > len(PERSON_NAMES):
            p_id = f"SIM-P{idx:02d}"
            p_name = f"Sim Miner {idx:02d}"

        if actor is not None:
            person, _ = Personnel.objects.update_or_create(
                organisation=site.organisation,
                identifier=p_id,
                defaults={
                    "site": site,
                    "display_name": p_name,
                    "operational_role": p_role,
                    "team": p_team,
                    "employment_status": "ACTIVE",
                    "archived": False,
                },
            )
            active_node_assign = DeviceAssignment.objects.filter(node=w_node, ended_at__isnull=True).first()
            active_person_assign = DeviceAssignment.objects.filter(personnel=person, ended_at__isnull=True).first()
            if active_node_assign and (active_node_assign.personnel_id != person.pk or active_node_assign.site_id != site.pk):
                active_node_assign.ended_at = timezone.now()
                active_node_assign.ended_by = actor
                active_node_assign.end_reason = "Simulator rebootstrap"
                active_node_assign.save(update_fields=["ended_at", "ended_by", "end_reason"])
                if active_node_assign.personnel_id:
                    Personnel.objects.filter(pk=active_node_assign.personnel_id).update(assigned_node=None)
                if active_node_assign.asset_id:
                    Asset.objects.filter(pk=active_node_assign.asset_id).update(assigned_node=None)
                active_node_assign = None
            if active_person_assign and (active_person_assign.node_id != w_node.pk or active_person_assign.site_id != site.pk):
                active_person_assign.ended_at = timezone.now()
                active_person_assign.ended_by = actor
                active_person_assign.end_reason = "Simulator rebootstrap"
                active_person_assign.save(update_fields=["ended_at", "ended_by", "end_reason"])
                active_person_assign = None
            if active_node_assign is None and active_person_assign is None:
                DeviceAssignment.objects.create(
                    node=w_node,
                    personnel=person,
                    site=site,
                    started_by=actor,
                    reason="Simulator demo wearable binding",
                )
            Personnel.objects.filter(assigned_node=w_node).exclude(pk=person.pk).update(assigned_node=None)
            Asset.objects.filter(assigned_node=w_node).update(assigned_node=None)
            if person.assigned_node_id != w_node.pk:
                person.assigned_node = w_node
                person.save(update_fields=["assigned_node"])
        else:
            p_name = w_id

        wearables.append({
            "node_id": w_id,
            "hardware_id": w_hw,
            "key_hex": w_key_hex,
            "personnel_name": p_name,
            "profile": profile,
            "zone_code": anchor["zone_code"],
            "anchor_id": anchor["node_id"],
            "next_seq": next_sequence_for(w_node),
        })

print(json.dumps({
    "installation_id": install_uuid,
    "site": {"id": site.pk, "code": site.code, "name": site.name},
    "zones": [{"id": z.pk, "code": z.code, "name": z.name, "is_hazardous": z.is_hazardous} for z in active_zones],
    "gateway": gw_info,
    "anchors": anchors,
    "wearables": wearables,
    "physical_nodes": physical_nodes,
    "warnings": warnings,
}))
"""

_ENROLL_PENDING_SCRIPT = r"""
import json, os, re, sys
from pathlib import Path
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "compallette.settings")
django.setup()

from django.conf import settings
from mining_api.device_trust import ensure_device_key
from mining_api.installation import installation_id

opts = json.loads(sys.stdin.read())
hw_id = str(opts.get("hardware_id", "")).strip()
site_id = int(opts["site_id"])
key_hex = str(opts.get("key_hex", "")).strip()

if not re.fullmatch(r"SIM[A-Za-z0-9_-]{1,29}", hw_id):
    print(json.dumps({"error": "Only SIM* hardware IDs can be enrolled by the simulator."}))
    sys.exit(0)

install_uuid = installation_id()
key_file = Path(settings.COMPALLETTE_DEVICE_KEY_DIR) / f"{hw_id}.json"
if key_file.exists():
    try:
        existing = json.loads(key_file.read_text(encoding="utf-8"))
        if existing.get("site_id") != site_id or existing.get("installation_id") != install_uuid or existing.get("key") != key_hex:
            key_file.unlink()
    except Exception:
        key_file.unlink(missing_ok=True)

ensure_device_key(hw_id, site_id, secret_hex=key_hex)
print(json.dumps({"status": "ok", "hardware_id": hw_id, "site_id": site_id}))
"""

_TEARDOWN_SCRIPT = r"""
import json, os, re, sys
from pathlib import Path
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "compallette.settings")
django.setup()

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from mining_api.models import (
    Asset, AssetCustody, AuditEntry, DeviceAssignment, DeviceCapability, DeviceCommand,
    DeviceDiscovery, GatewayRegistration, IngestedEvent, LocationObservation,
    MeasurementReading, Node, Personnel, QuarantinedEvent, SafetyAlert, TelemetryRecord
)

opts = json.loads(sys.stdin.read())
purge = bool(opts.get("purge", False))

sim_node_q = (
    Q(node_id__startswith="SIM-")
    | Q(node_id__startswith="GW-SIM-")
    | Q(hardware_id__startswith="SIM")
)
sim_gw_q = Q(gateway__node_id__startswith="GW-SIM-") | Q(gateway__node_id__startswith="SIM-")

key_dir = Path(settings.COMPALLETTE_DEVICE_KEY_DIR) if settings.COMPALLETTE_DEVICE_KEY_DIR else None
removed_keys = []
if key_dir and key_dir.is_dir():
    for entry in key_dir.iterdir():
        if entry.is_file() and re.fullmatch(r"SIM[A-Za-z0-9_-]*\.json", entry.name):
            entry.unlink()
            removed_keys.append(entry.name)

User = get_user_model()
actor = User.objects.filter(is_active=True).order_by("-is_superuser", "pk").first()

with transaction.atomic():
    sim_nodes = list(Node.objects.filter(sim_node_q))
    sim_node_ids = [n.pk for n in sim_nodes]

    if not purge:
        revoked_gws = GatewayRegistration.objects.filter(node_id__in=sim_node_ids).update(
            active=False, credentials_installed=False, credential_hash="!"
        )
        now = timezone.now()
        if actor is not None:
            DeviceAssignment.objects.filter(
                Q(node_id__in=sim_node_ids) | Q(personnel__identifier__startswith="SIM-"),
                ended_at__isnull=True,
            ).update(ended_at=now, ended_by=actor, end_reason="Simulator teardown")
        Personnel.objects.filter(
            Q(identifier__startswith="SIM-") | Q(assigned_node_id__in=sim_node_ids)
        ).update(assigned_node=None)
        Personnel.objects.filter(identifier__startswith="SIM-").update(archived=True)
        Asset.objects.filter(assigned_node_id__in=sim_node_ids).update(assigned_node=None)
        archived_nodes = Node.objects.filter(pk__in=sim_node_ids).update(
            archived=True, commissioned=False, status="OFFLINE"
        )
        DeviceDiscovery.objects.filter(Q(hardware_id__startswith="SIM") | sim_gw_q).delete()
        summary = {
            "mode": "archive",
            "revoked_gateways": revoked_gws,
            "archived_nodes": archived_nodes,
            "removed_keys": sorted(removed_keys),
        }
    else:
        Personnel.objects.filter(
            Q(identifier__startswith="SIM-") | Q(assigned_node_id__in=sim_node_ids)
        ).update(assigned_node=None)
        Asset.objects.filter(assigned_node_id__in=sim_node_ids).update(assigned_node=None)
        LocationObservation.objects.filter(Q(node_id__in=sim_node_ids) | Q(event__gateway__node_id__in=sim_node_ids)).delete()
        MeasurementReading.objects.filter(Q(node_id__in=sim_node_ids) | Q(source_event__gateway__node_id__in=sim_node_ids)).delete()
        TelemetryRecord.objects.filter(Q(node_id__in=sim_node_ids) | Q(source_event__gateway__node_id__in=sim_node_ids)).delete()
        SafetyAlert.objects.filter(Q(node_id__in=sim_node_ids) | Q(source_event__gateway__node_id__in=sim_node_ids)).delete()
        IngestedEvent.objects.filter(Q(node_id__in=sim_node_ids) | sim_gw_q).delete()
        DeviceAssignment.objects.filter(Q(node_id__in=sim_node_ids) | Q(personnel__identifier__startswith="SIM-")).delete()
        AssetCustody.objects.filter(personnel__identifier__startswith="SIM-").delete()
        DeviceCommand.objects.filter(Q(node_id__in=sim_node_ids) | sim_gw_q).delete()
        QuarantinedEvent.objects.filter(
            Q(sender_id__startswith="SIM-") | Q(sender_id__startswith="PROV-SIM") | sim_gw_q
        ).delete()
        DeviceDiscovery.objects.filter(Q(hardware_id__startswith="SIM") | sim_gw_q).delete()
        DeviceCapability.objects.filter(node_id__in=sim_node_ids).delete()
        GatewayRegistration.objects.filter(node_id__in=sim_node_ids).delete()
        AuditEntry.objects.filter(Q(actor__startswith="SIM-") | Q(entity_id__in=sim_node_ids)).delete()
        deleted_personnel, _ = Personnel.objects.filter(identifier__startswith="SIM-").delete()
        deleted_nodes, _ = Node.objects.filter(pk__in=sim_node_ids).delete()
        summary = {
            "mode": "purge",
            "deleted_nodes": deleted_nodes,
            "deleted_personnel": deleted_personnel,
            "removed_keys": sorted(removed_keys),
        }

print(json.dumps(summary))
"""


def default_profile_path(project_root: Path) -> Path:
    return project_root / DEFAULT_PROFILE_REL


def load_profile(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(
            f"Simulator profile not found at {path}. Run 'python -m simulator bootstrap' first."
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "gateway" not in data or "installation_id" not in data:
        raise ValueError(f"Invalid simulator profile: {path}")
    return data


def bootstrap_production_docker(
    project_root: Path,
    *,
    profile_path: Path | None = None,
    compose_file: str = "docker-compose.yml",
    site: str | None = None,
    wearables: int = 3,
    ensure_zones: bool = False,
    gateway_id: str = "GW-SIM-01",
    backend_url: str | None = None,
    connect_host: str = "127.0.0.1",
    connect_port: int = 443,
) -> dict[str, Any]:
    """Provision virtual SIM-* devices in production Docker & save local simulator profile."""
    env = parse_dotenv(project_root / ".env")
    result = compose_exec_backend_python(
        project_root,
        _BOOTSTRAP_SCRIPT,
        {
            "site": site,
            "wearables": wearables,
            "ensure_zones": ensure_zones,
            "gateway_id": gateway_id,
        },
        compose_file=compose_file,
    )

    primary_host = pick_primary_host(env.get("ALLOWED_HOSTS", ""))
    resolved_url = backend_url or f"https://{primary_host}"
    ca_cert = resolve_https_ca_cert(project_root, env)
    mqtt_ca_cert = resolve_mqtt_ca_cert(project_root, env)

    warnings = list(result["warnings"])
    running_services: set[str] = set()
    for candidate_compose in dict.fromkeys([compose_file, "docker-compose.mqtt.yml"]):
        if (project_root / candidate_compose).is_file():
            try:
                running_services |= compose_running_services(project_root, compose_file=candidate_compose)
            except RuntimeError:
                pass
    if "mqtt-worker" in running_services:
        warnings.append(
            "Service 'mqtt-worker' is running: it consumes QUEUED Cockpit PROVISION/DIAGNOSTIC commands onto MQTT, "
            "so switch the simulator to MQTT TLS mode or stop 'mqtt-worker' when testing live Cockpit commissioning over HTTPS."
        )

    profile: dict[str, Any] = {
        "schema_version": 1,
        "installation_id": result["installation_id"],
        "site": result["site"],
        "zones": result["zones"],
        "transport": {
            "mode": "https",
            "backend_url": resolved_url,
            "connect_host": connect_host,
            "connect_port": int(connect_port),
            "ca_cert": ca_cert,
            "insecure_tls": False,
            "mqtt_host": primary_host,
            "mqtt_port": 8883,
            "mqtt_ca_cert": mqtt_ca_cert,
        },
        "gateway": result["gateway"],
        "anchors": result["anchors"],
        "wearables": result["wearables"],
        "physical_nodes": result["physical_nodes"],
        "warnings": warnings,
        "compose_file": compose_file,
    }

    target = profile_path or default_profile_path(project_root)
    write_private_json(target, profile)
    return profile


def enroll_pending_device_key(
    project_root: Path,
    *,
    site_id: int,
    hardware_id: str,
    key_hex: str,
    compose_file: str = "docker-compose.yml",
) -> dict[str, Any]:
    """Pre-install a virtual SIM* device key in /run/device-keys for live Cockpit commissioning."""
    return compose_exec_backend_python(
        project_root,
        _ENROLL_PENDING_SCRIPT,
        {"site_id": int(site_id), "hardware_id": hardware_id, "key_hex": key_hex},
        compose_file=compose_file,
    )


def teardown_production_docker(
    project_root: Path,
    *,
    profile_path: Path | None = None,
    compose_file: str = "docker-compose.yml",
    purge: bool = False,
) -> dict[str, Any]:
    """Revoke/archive or purge strictly SIM-* / GW-SIM-* entities and keys."""
    target = profile_path or default_profile_path(project_root)

    result = compose_exec_backend_python(
        project_root,
        _TEARDOWN_SCRIPT,
        {"purge": purge},
        compose_file=compose_file,
    )
    if target.is_file():
        target.unlink()
    return result
