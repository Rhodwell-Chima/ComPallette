import type { FacilityLayout, NodeItem, Zone } from '../../types';

export const ANCHOR_ZONE_CODE_MAX_BYTES = 23;

const textEncoder = new TextEncoder();

export function utf8ByteLength(value: string): number {
  return textEncoder.encode(value).length;
}

export interface ZoneSafetyImpact {
  affectedAnchors: NodeItem[];
  affectedLayoutFeatureIds: string[];
  hasImpact: boolean;
}

/**
 * Evaluates live telemetry and facility layout dependencies that break if a
 * zone code is renamed or a zone is deactivated (`time_policy.py:88-90`).
 */
export function findZoneImpact(
  zone: Zone,
  devices: NodeItem[] | undefined,
  layout: FacilityLayout | undefined,
): ZoneSafetyImpact {
  const affectedAnchors = (devices ?? []).filter(
    (node) =>
      !node.archived &&
      (node.role === 'ANCHOR' || node.role === 'GATEWAY') &&
      node.installation_zone === zone.id,
  );

  const features = Array.isArray(layout?.geometry?.features)
    ? (layout.geometry.features as Record<string, unknown>[])
    : [];

  const affectedLayoutFeatureIds: string[] = [];
  for (const feature of features) {
    if (!feature || typeof feature !== 'object') continue;
    const props = feature.properties;
    if (
      props &&
      typeof props === 'object' &&
      !Array.isArray(props) &&
      (props as Record<string, unknown>).zone_id === zone.id
    ) {
      affectedLayoutFeatureIds.push(String(feature.id ?? 'unnamed-feature'));
    }
  }

  return {
    affectedAnchors,
    affectedLayoutFeatureIds,
    hasImpact: affectedAnchors.length > 0 || affectedLayoutFeatureIds.length > 0,
  };
}

interface DemoTemplateFeature {
  id: string;
  label: string;
  zone_code?: string;
  points: [number, number][];
}

const DEMO_TEMPLATE_FEATURES: DemoTemplateFeature[] = [
  {
    id: 'surface-portal',
    label: 'Surface Portal & Adit',
    zone_code: 'SURFACE-PORTAL',
    points: [[20, 25], [90, 25], [90, 65], [20, 65]],
  },
  {
    id: 'headframe-hoist',
    label: 'Shaft Headframe & Hoist',
    points: [[145, 15], [205, 15], [205, 65], [145, 65]],
  },
  {
    id: 'surface-vent-substation',
    label: 'Intake Vent & Substation',
    points: [[235, 20], [305, 20], [305, 60], [235, 60]],
  },
  {
    id: 'surface-transfer-yard',
    label: 'Surface Transfer Apron',
    points: [[85, 48], [240, 48], [240, 68], [85, 68]],
  },
  {
    id: 'main-shaft-barrel',
    label: 'Main Hoisting Shaft Barrel',
    points: [[165, 65], [185, 65], [185, 415], [165, 415]],
  },
  {
    id: 'secondary-vent-raise',
    label: 'Emergency Return Vent Raise',
    points: [[260, 60], [275, 60], [275, 395], [260, 395]],
  },
  {
    id: 'decline-spiral-ramp-s1',
    label: 'Decline Ramp (S -> L1)',
    points: [[45, 65], [65, 65], [95, 125], [75, 125]],
  },
  {
    id: 'level-1-station',
    label: 'Level 1 Station & Inset',
    zone_code: 'LEVEL-1-STATION',
    points: [[140, 115], [210, 115], [210, 160], [140, 160]],
  },
  {
    id: 'level-1-battery-bay',
    label: 'Level 1 Battery & Charging',
    points: [[60, 125], [140, 125], [140, 165], [60, 165]],
  },
  {
    id: 'level-1-pump-station',
    label: 'Dewatering Pump & Sump',
    points: [[210, 120], [260, 120], [260, 165], [210, 165]],
  },
  {
    id: 'decline-ramp-1-to-2',
    label: 'Decline Ramp (L1 -> L2)',
    points: [[75, 165], [95, 165], [65, 225], [45, 225]],
  },
  {
    id: 'level-2-haulage',
    label: 'Level 2 Arterial Haulage Way',
    zone_code: 'LEVEL-2-HAULAGE-WAY',
    points: [[40, 215], [245, 215], [245, 255], [40, 255]],
  },
  {
    id: 'level-2-workshop',
    label: 'Underground Heavy Fleet Workshop',
    points: [[50, 255], [130, 255], [130, 295], [50, 295]],
  },
  {
    id: 'level-2-passing-loop',
    label: 'Arterial Passing Siding',
    points: [[130, 250], [225, 250], [225, 280], [130, 280]],
  },
  {
    id: 'level-2-north-drift',
    label: 'Level 2 North Drift',
    zone_code: 'LEVEL-2-NORTH-DRIFT',
    points: [[245, 195], [335, 195], [335, 240], [245, 240]],
  },
  {
    id: 'level-2-drill-cubby',
    label: 'Diamond Drill Cubby',
    points: [[305, 165], [345, 165], [345, 195], [305, 195]],
  },
  {
    id: 'central-ore-pass',
    label: 'Gravity Ore Pass Chute',
    points: [[220, 240], [240, 240], [240, 345], [220, 345]],
  },
  {
    id: 'decline-ramp-2-to-250',
    label: 'Decline Ramp (L2 -> L250)',
    points: [[55, 295], [75, 295], [95, 340], [75, 340]],
  },
  {
    id: 'level-250-south',
    label: 'Level 250 Refuge Station',
    zone_code: 'LEVEL-250-SOUTH',
    points: [[70, 335], [165, 335], [165, 385], [70, 385]],
  },
  {
    id: 'level-250-magazine',
    label: 'Explosives Magazine Bunker',
    points: [[15, 340], [65, 340], [65, 380], [15, 380]],
  },
  {
    id: 'decline-ramp-250-to-3',
    label: 'Production Decline (L250 -> L3)',
    points: [[120, 385], [140, 385], [175, 420], [155, 420]],
  },
  {
    id: 'level-3-active-stope',
    label: 'Level 3 Active Production Stope',
    zone_code: 'LEVEL-3-ACTIVE-STOPE',
    points: [[235, 385], [335, 385], [335, 440], [235, 440]],
  },
  {
    id: 'level-3-footwall-drift',
    label: 'Footwall Mucking Drift',
    points: [[155, 410], [250, 410], [250, 440], [155, 440]],
  },
  {
    id: 'level-3-drawpoints',
    label: 'Stope Undercut Drawpoints',
    points: [[250, 425], [305, 425], [305, 445], [250, 445]],
  },
  {
    id: 'level-3-vent-drift',
    label: 'Return Air Exhaust Drift',
    points: [[315, 395], [355, 395], [355, 435], [315, 435]],
  },
];

/**
 * Builds demo layout geometry compliant with `FacilityLayoutView.put` (`views.py:621-635`),
 * binding `properties.zone_id` when a matching active zone exists and never emitting
 * `zone_code` without `properties.zone_id`.
 */
export function buildDemoGeometry(zones: Zone[]): {
  geometry: { version: number; features: Record<string, unknown>[] };
  boundCount: number;
  unboundCodes: string[];
} {
  const activeZonesByCode = new Map(
    zones.filter((zone) => zone.active).map((zone) => [zone.code, zone]),
  );
  let boundCount = 0;
  const unboundCodes: string[] = [];

  const features = DEMO_TEMPLATE_FEATURES.map(({ id, label, zone_code, points }) => {
    if (!zone_code) {
      return { id, label, points };
    }
    const match = activeZonesByCode.get(zone_code);
    if (match) {
      boundCount += 1;
      return {
        id,
        label,
        points,
        properties: { zone_id: match.id, label },
      };
    }
    unboundCodes.push(zone_code);
    return { id, label, points };
  });

  return {
    geometry: { version: 1, features },
    boundCount,
    unboundCodes,
  };
}
