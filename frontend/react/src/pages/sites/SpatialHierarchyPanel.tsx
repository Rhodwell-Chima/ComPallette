import { Building2, ChevronDown, ChevronRight, Layers, Plus } from 'lucide-react';
import { useState } from 'react';
import { ControlPanel, PanelHeader } from '../../platform/ControlPanel';
import { StatusBadge } from '../../platform/StatusBadge';
import type { Level, Site, Structure, Zone } from '../../types';

export type ZoneHierarchyFilter =
  | { kind: 'all' }
  | { kind: 'unassigned' }
  | { kind: 'structure'; structureId: number }
  | { kind: 'level'; structureId: number; levelId: number };

export function SpatialHierarchyPanel({
  site,
  structures,
  levelsByStructure,
  zones,
  filter,
  canManageSites,
  levelsLoading,
  onSelectFilter,
  onAddStructure,
  onAddLevel,
}: {
  site: Site;
  structures: Structure[];
  levelsByStructure: Map<number, Level[]>;
  zones: Zone[];
  filter: ZoneHierarchyFilter;
  canManageSites: boolean;
  levelsLoading: boolean;
  onSelectFilter: (next: ZoneHierarchyFilter) => void;
  onAddStructure: () => void;
  onAddLevel: (structure: Structure) => void;
}) {
  const [collapsed, setCollapsed] = useState<Record<number, boolean>>({});
  const unassignedCount = zones.filter((z) => z.level == null).length;

  const zoneCountForLevel = (levelId: number) => zones.filter((z) => z.level === levelId).length;
  const zoneCountForStructure = (structureId: number) => {
    const levelIds = new Set((levelsByStructure.get(structureId) ?? []).map((l) => l.id));
    return zones.filter((z) => z.level != null && levelIds.has(z.level)).length;
  };

  return (
    <div className="grid gap-4">
      <ControlPanel aria-labelledby="site-configuration-heading">
        <PanelHeader
          title={site.name}
          titleId="site-configuration-heading"
          subtitle={<span className="font-mono">{site.code} · {site.timezone}</span>}
          badge={
            <StatusBadge variant={site.active ? 'online' : 'neutral'} size="sm" dot>
              {site.active ? 'Active' : 'Inactive'}
            </StatusBadge>
          }
        />
        <div className="cp-panel-body">
          <dl className="grid grid-cols-2 gap-3 text-xs">
            <div>
              <dt className="text-[0.68rem] font-bold uppercase tracking-wider text-[var(--muted)]">Organisation</dt>
              <dd className="mt-0.5 font-semibold text-[var(--text)]">{site.organisation_name}</dd>
            </div>
            <div>
              <dt className="text-[0.68rem] font-bold uppercase tracking-wider text-[var(--muted)]">Industry</dt>
              <dd className="mt-0.5 font-semibold text-[var(--text)]">{site.industry}</dd>
            </div>
          </dl>
        </div>
      </ControlPanel>

      <ControlPanel aria-labelledby="spatial-hierarchy-heading">
        <PanelHeader
          title="Structures & levels"
          titleId="spatial-hierarchy-heading"
          subtitle="Ordered by depth sort_order for Digital Twin"
          badge={<StatusBadge variant="neutral" size="sm">{structures.length}</StatusBadge>}
          actions={
            canManageSites ? (
              <button type="button" className="button secondary cp-btn-compact" onClick={onAddStructure}>
                <Plus size={14} aria-hidden="true" /> Add structure
              </button>
            ) : undefined
          }
        />
        <div className="cp-panel-body grid gap-2">
          <div className="grid gap-1">
            <button
              type="button"
              aria-pressed={filter.kind === 'all'}
              onClick={() => onSelectFilter({ kind: 'all' })}
              className={`flex w-full items-center justify-between rounded-md border px-3 py-2 text-left text-xs font-semibold transition-colors ${
                filter.kind === 'all'
                  ? 'border-[var(--primary)] bg-[color-mix(in_srgb,var(--primary)_10%,var(--surface))] text-[var(--primary)]'
                  : 'border-[var(--border)] bg-[var(--surface)] text-[var(--text)] hover:bg-[var(--surface-muted)]'
              }`}
            >
              <span>All site zones</span>
              <span className="tabular-nums text-[var(--muted)]">{zones.length}</span>
            </button>
            <button
              type="button"
              aria-pressed={filter.kind === 'unassigned'}
              onClick={() => onSelectFilter({ kind: 'unassigned' })}
              className={`flex w-full items-center justify-between rounded-md border px-3 py-2 text-left text-xs font-semibold transition-colors ${
                filter.kind === 'unassigned'
                  ? 'border-[var(--primary)] bg-[color-mix(in_srgb,var(--primary)_10%,var(--surface))] text-[var(--primary)]'
                  : 'border-[var(--border)] bg-[var(--surface)] text-[var(--text)] hover:bg-[var(--surface-muted)]'
              }`}
            >
              <span>Unassigned to level</span>
              <span className="tabular-nums text-[var(--muted)]">{unassignedCount}</span>
            </button>
          </div>

          {structures.length === 0 ? (
            <div className="rounded-md border border-dashed border-[var(--border)] p-4 text-center text-xs text-[var(--muted)]">
              <Building2 size={18} className="mx-auto mb-1.5" aria-hidden="true" />
              <p className="m-0">No structures configured yet.</p>
              {canManageSites && (
                <button type="button" className="button secondary cp-btn-compact mt-2" onClick={onAddStructure}>
                  <Plus size={14} aria-hidden="true" /> Create first structure
                </button>
              )}
            </div>
          ) : (
            <ul className="m-0 grid list-none gap-2 p-0">
              {structures.map((structure) => {
                const levels = levelsByStructure.get(structure.id) ?? [];
                const isCollapsed = Boolean(collapsed[structure.id]);
                const isStructureActive =
                  filter.kind === 'structure' && filter.structureId === structure.id;

                return (
                  <li
                    key={structure.id}
                    className="rounded-md border border-[var(--border)] bg-[var(--surface)]"
                  >
                    <div className="flex items-center justify-between gap-2 px-2.5 py-2">
                      <div className="flex min-w-0 flex-1 items-center gap-1.5">
                        <button
                          type="button"
                          className="icon-button"
                          aria-label={isCollapsed ? `Expand ${structure.name}` : `Collapse ${structure.name}`}
                          aria-expanded={!isCollapsed}
                          onClick={() =>
                            setCollapsed((prev) => ({ ...prev, [structure.id]: !isCollapsed }))
                          }
                        >
                          {isCollapsed ? <ChevronRight size={15} /> : <ChevronDown size={15} />}
                        </button>
                        <button
                          type="button"
                          aria-pressed={isStructureActive}
                          onClick={() =>
                            onSelectFilter({ kind: 'structure', structureId: structure.id })
                          }
                          className={`min-w-0 flex-1 rounded px-1.5 py-1 text-left transition-colors ${
                            isStructureActive
                              ? 'bg-[color-mix(in_srgb,var(--primary)_10%,var(--surface))] text-[var(--primary)]'
                              : 'hover:bg-[var(--surface-muted)]'
                          }`}
                        >
                          <div className="truncate text-xs font-bold text-[var(--text)]">
                            {structure.name}
                          </div>
                          <div className="flex items-center gap-1.5 text-[11px] text-[var(--muted)]">
                            <span className="font-mono">{structure.structure_type}</span>
                            <span>·</span>
                            <span className="tabular-nums">{zoneCountForStructure(structure.id)} zones</span>
                          </div>
                        </button>
                      </div>
                      {canManageSites && (
                        <button
                          type="button"
                          className="button ghost cp-btn-compact"
                          onClick={() => onAddLevel(structure)}
                          title={`Add level to ${structure.name}`}
                        >
                          <Plus size={13} aria-hidden="true" /> Level
                        </button>
                      )}
                    </div>

                    {structure.description && !isCollapsed && (
                      <p className="mx-3 mb-2 mt-0 text-[11px] text-[var(--muted)]">
                        {structure.description}
                      </p>
                    )}

                    {!isCollapsed && (
                      <div className="border-t border-[var(--border)] bg-[var(--surface-muted)] px-2.5 py-2">
                        {levelsLoading && levels.length === 0 ? (
                          <p className="m-0 text-[11px] text-[var(--muted)]">Loading levels…</p>
                        ) : levels.length === 0 ? (
                          <p className="m-0 text-[11px] text-[var(--muted)]">
                            No levels defined yet.
                          </p>
                        ) : (
                          <ul className="m-0 grid list-none gap-1 p-0">
                            {levels.map((level) => {
                              const activeLevel =
                                filter.kind === 'level' && filter.levelId === level.id;
                              return (
                                <li key={level.id}>
                                  <button
                                    type="button"
                                    aria-pressed={activeLevel}
                                    onClick={() =>
                                      onSelectFilter({
                                        kind: 'level',
                                        structureId: structure.id,
                                        levelId: level.id,
                                      })
                                    }
                                    className={`flex w-full items-center justify-between gap-2 rounded border px-2.5 py-1.5 text-left text-xs transition-colors ${
                                      activeLevel
                                        ? 'border-[var(--primary)] bg-[var(--surface)] font-semibold text-[var(--primary)]'
                                        : 'border-transparent bg-[var(--surface)] text-[var(--text)] hover:border-[var(--border)]'
                                    }`}
                                  >
                                    <span className="flex min-w-0 items-center gap-1.5">
                                      <Layers size={13} className="shrink-0 text-[var(--muted)]" aria-hidden="true" />
                                      <span className="truncate">{level.name}</span>
                                    </span>
                                    <span className="flex shrink-0 items-center gap-2 tabular-nums text-[11px] text-[var(--muted)]">
                                      <span>#{level.sort_order}</span>
                                      <span>· {zoneCountForLevel(level.id)}</span>
                                    </span>
                                  </button>
                                </li>
                              );
                            })}
                          </ul>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </ControlPanel>
    </div>
  );
}
