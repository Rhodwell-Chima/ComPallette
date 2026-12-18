import { describe, expect, it } from 'vitest';
import { indexPlan, mapFeatures } from '../src/pages/twin/model';
import type { Zone } from '../src/types';

function makeZone(id: number, level: number, level_name: string): Zone {
  return {
    id,
    site: 1,
    level,
    level_name,
    code: `Z-${id}`,
    name: `Zone ${id}`,
    zone_type: 'OPERATIONAL',
    description: '',
    is_restricted: false,
    is_hazardous: false,
    geometry: {},
    active: true,
  };
}

describe('Digital Twin physical depth ordering', () => {
  it('sorts mapped levels by structure name and sort_order when available', () => {
    const zones = new Map<number, Zone>([
      [1, makeZone(1, 30, 'Level 10')],
      [2, makeZone(2, 10, 'Surface')],
      [3, makeZone(3, 20, 'Level 2')],
    ]);

    const geometry = {
      features: [
        { id: 'f1', properties: { zone_id: 1 }, points: [[0, 0], [10, 0], [10, 10], [0, 10]] },
        { id: 'f2', properties: { zone_id: 2 }, points: [[20, 0], [30, 0], [30, 10], [20, 10]] },
        { id: 'f3', properties: { zone_id: 3 }, points: [[40, 0], [50, 0], [50, 10], [40, 10]] },
      ],
    };

    const features = mapFeatures(geometry, zones);

    // Without sort_order metadata, falls back to natural alphabetical order
    const fallback = indexPlan(features);
    expect(fallback.levels.map(([, name]) => name)).toEqual(['Level 2', 'Level 10', 'Surface']);

    // With sort_order metadata from GET /structures/:id/levels
    const levelOrder = new Map([
      [30, { sortOrder: 200, structureName: 'Main Shaft', name: 'Level 10' }],
      [10, { sortOrder: 0, structureName: 'Main Shaft', name: 'Surface' }],
      [20, { sortOrder: 100, structureName: 'Main Shaft', name: 'Level 2' }],
    ]);

    const ordered = indexPlan(features, levelOrder);
    expect(ordered.levels).toEqual([
      [10, 'Surface'],
      [20, 'Level 2'],
      [30, 'Level 10'],
    ]);
  });
});
