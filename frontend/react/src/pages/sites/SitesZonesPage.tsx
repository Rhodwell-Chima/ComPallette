import { type FormEvent, useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Building2, Edit2, Eye, Plus, Save, Search, Sparkles } from 'lucide-react';
import { useOperatorSession } from '../../components/AuthGate';
import { platformApi } from '../../services/api';
import { usePlatform } from '../../platform/PlatformContext';
import { ControlPanel, MasterDetailSplit, PanelHeader } from '../../platform/ControlPanel';
import { StatusBadge } from '../../platform/StatusBadge';
import { EmptyState, ErrorState, LoadingState, PageHeader } from '../../platform/ui';
import type { Site, Structure, Zone } from '../../types';
import { CreateLevelModal } from './CreateLevelModal';
import { CreateSiteModal } from './CreateSiteModal';
import { CreateStructureModal } from './CreateStructureModal';
import { CreateZoneModal } from './CreateZoneModal';
import { SpatialHierarchyPanel, type ZoneHierarchyFilter } from './SpatialHierarchyPanel';
import { useSiteSpatialHierarchy } from './useSpatialHierarchy';
import { ZoneEditorDrawer } from './ZoneEditorDrawer';
import { buildDemoGeometry } from './zoneSafety';

type ZoneActiveFilter = 'active' | 'inactive' | 'all';

export function SitesZonesPage({ extraHeaderActions }: { extraHeaderActions?: React.ReactNode }) {
  const [searchParams] = useSearchParams();
  const targetedZoneId = Number(searchParams.get('zone'));
  const { session } = useOperatorSession();
  const { selectedSite, selectedSiteId, organisations = [], setSelectedSiteId, can } = usePlatform();
  const canManageSites = can('manage_sites');
  const canManageUsers = can('manage_users');
  const queryClient = useQueryClient();

  const [showZoneModal, setShowZoneModal] = useState(false);
  const [showSiteModal, setShowSiteModal] = useState(false);
  const [createdSiteBanner, setCreatedSiteBanner] = useState<Site | null>(null);
  const [showStructureModal, setShowStructureModal] = useState(false);
  const [levelTargetStructure, setLevelTargetStructure] = useState<Structure | null>(null);
  const [editingZoneId, setEditingZoneId] = useState<number | null>(null);

  const [hierarchyFilter, setHierarchyFilter] = useState<ZoneHierarchyFilter>({ kind: 'all' });
  const [activeFilter, setActiveFilter] = useState<ZoneActiveFilter>('active');
  const [zoneSearch, setZoneSearch] = useState('');
  const [layoutText, setLayoutText] = useState('');
  const [layoutNotice, setLayoutNotice] = useState('');
  const [zoneNotice, setZoneNotice] = useState('');

  const hierarchy = useSiteSpatialHierarchy(selectedSiteId);

  const membershipsQuery = useQuery({
    queryKey: ['memberships', selectedSiteId],
    queryFn: ({ signal }) => platformApi.memberships(selectedSiteId, signal),
    enabled: Boolean(selectedSiteId && canManageUsers && !session.is_superuser),
    staleTime: 60_000,
  });

  const hasOrgWideOrgAdmin = Boolean(
    membershipsQuery.data?.memberships.some(
      (m) =>
        m.username === session.username &&
        m.site === null &&
        m.active &&
        m.role === 'ORG_ADMIN',
    ),
  );
  const canCreateSite =
    canManageSites &&
    organisations.length > 0 &&
    (Boolean(session.is_superuser) || hasOrgWideOrgAdmin);

  const zones = useQuery({
    queryKey: ['zones', selectedSiteId],
    queryFn: ({ signal }) => platformApi.zones(selectedSiteId!, signal),
    enabled: Boolean(selectedSiteId),
  });

  const layout = useQuery({
    queryKey: ['layout', selectedSiteId],
    queryFn: () => platformApi.layout(selectedSiteId!),
    enabled: Boolean(selectedSiteId),
  });

  const saveLayout = useMutation({
    mutationFn: (geometry: Record<string, unknown>) =>
      platformApi.updateLayout(selectedSiteId!, geometry, layout.data!.version),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['layout', selectedSiteId] });
      void queryClient.invalidateQueries({ queryKey: ['twin', selectedSiteId] });
      void queryClient.invalidateQueries({ queryKey: ['digital-twin', selectedSiteId] });
    },
  });

  useEffect(() => {
    if (layout.data) setLayoutText(JSON.stringify(layout.data.geometry, null, 2));
  }, [layout.data]);

  useEffect(() => {
    if (targetedZoneId && zones.data) {
      setActiveFilter('all');
      const el = document.getElementById(`zone-card-${targetedZoneId}`);
      if (el) {
        el.scrollIntoView({
          behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
          block: 'center',
        });
      }
    }
  }, [targetedZoneId, zones.data]);

  const allZones = useMemo(() => zones.data?.zones ?? [], [zones.data?.zones]);

  const filteredZones = useMemo(() => {
    const q = zoneSearch.trim().toLowerCase();
    return allZones.filter((zone) => {
      if (activeFilter === 'active' && !zone.active) return false;
      if (activeFilter === 'inactive' && zone.active) return false;

      if (hierarchyFilter.kind === 'unassigned' && zone.level != null) return false;
      if (hierarchyFilter.kind === 'level' && zone.level !== hierarchyFilter.levelId) return false;
      if (hierarchyFilter.kind === 'structure') {
        const levelIds = new Set(
          (hierarchy.levelsByStructure.get(hierarchyFilter.structureId) ?? []).map((l) => l.id),
        );
        if (zone.level == null || !levelIds.has(zone.level)) return false;
      }

      if (q) {
        const haystack = [zone.name, zone.code, zone.zone_type, zone.level_name, zone.description]
          .filter(Boolean)
          .join(' ')
          .toLowerCase();
        if (!haystack.includes(q)) return false;
      }
      return true;
    });
  }, [allZones, activeFilter, hierarchyFilter, hierarchy.levelsByStructure, zoneSearch]);

  const editingZone: Zone | null = useMemo(
    () => (editingZoneId != null ? allZones.find((z) => z.id === editingZoneId) ?? null : null),
    [allZones, editingZoneId],
  );

  const handleLoadDemoGeometry = () => {
    const { geometry, boundCount, unboundCodes } = buildDemoGeometry(allZones);
    setLayoutText(JSON.stringify(geometry, null, 2));
    setLayoutNotice(
      unboundCodes.length > 0
        ? `Bound ${boundCount} active zone(s). Structural polygons for uncreated demo codes (${unboundCodes.join(', ')}) were saved without zone_id bindings.`
        : `Bound all ${boundCount} demo zone features to active site zones.`,
    );
    saveLayout.mutate(geometry);
  };

  if (!selectedSiteId || !selectedSite) {
    return (
      <EmptyState
        title="No site selected"
        detail="Select a permitted site before editing its hierarchy or facility layout."
      />
    );
  }
  if (zones.isLoading || hierarchy.isLoading || layout.isLoading) {
    return <LoadingState label="Loading site configuration…" />;
  }
  if (zones.isError || hierarchy.isError || layout.isError || !zones.data || !layout.data) {
    return (
      <ErrorState
        message="Site configuration could not be loaded."
        retry={() => {
          void zones.refetch();
          hierarchy.refetch();
          void layout.refetch();
        }}
      />
    );
  }

  const submitLayout = (event: FormEvent) => {
    event.preventDefault();
    setLayoutNotice('');
    try {
      saveLayout.mutate(JSON.parse(layoutText));
    } catch {
      setLayoutNotice('Facility layout must be valid JSON.');
    }
  };

  return (
    <div className="infra-workspace grid gap-4">
      <PageHeader
        title="Sites & zones"
        description="Manage the selected site's spatial hierarchy, operational zones, and Digital Twin facility layout."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {extraHeaderActions}
            {canCreateSite && (
              <button
                type="button"
                className="button secondary"
                onClick={() => setShowSiteModal(true)}
              >
                <Building2 size={15} aria-hidden="true" /> New Site
              </button>
            )}
            {canManageSites && (
              <button
                type="button"
                className="button primary"
                onClick={() => setShowZoneModal(true)}
              >
                <Plus size={16} aria-hidden="true" /> Add zone
              </button>
            )}
          </div>
        }
      />

      {createdSiteBanner && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--primary)] bg-[color-mix(in_srgb,var(--primary)_8%,var(--surface))] px-3.5 py-2.5 text-xs font-medium text-[var(--text)]"
        >
          <span>
            Site <strong>{createdSiteBanner.name}</strong> (<span className="font-mono">{createdSiteBanner.code}</span>) created.
          </span>
          <button
            type="button"
            className="button secondary cp-btn-compact"
            onClick={() => {
              const targetId = createdSiteBanner.id;
              setCreatedSiteBanner(null);
              setSelectedSiteId(targetId);
            }}
          >
            Switch to {createdSiteBanner.name}
          </button>
        </div>
      )}

      {zoneNotice && (
        <p
          role="status"
          className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-3.5 py-2.5 text-xs font-medium text-[var(--text)]"
        >
          {zoneNotice}
        </p>
      )}

      <MasterDetailSplit
        master={
          <SpatialHierarchyPanel
            site={selectedSite}
            structures={hierarchy.structures}
            levelsByStructure={hierarchy.levelsByStructure}
            zones={allZones}
            filter={hierarchyFilter}
            canManageSites={canManageSites}
            levelsLoading={hierarchy.levelsLoading}
            onSelectFilter={setHierarchyFilter}
            onAddStructure={() => setShowStructureModal(true)}
            onAddLevel={(structure) => setLevelTargetStructure(structure)}
          />
        }
        detail={
          <ControlPanel aria-labelledby="managed-zones-heading">
            <PanelHeader
              title="Managed zones"
              titleId="managed-zones-heading"
              subtitle={`${filteredZones.length} shown · ${allZones.length} total configured`}
              badge={<StatusBadge variant="neutral" size="sm">{allZones.length}</StatusBadge>}
            />

            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface-muted)] px-4 py-2.5">
              <div className="registry-search" style={{ minWidth: 'min(260px, 100%)' }}>
                <Search size={15} aria-hidden="true" />
                <input
                  value={zoneSearch}
                  onChange={(e) => setZoneSearch(e.target.value)}
                  placeholder="Search zones by code, name, or level…"
                  aria-label="Filter managed zones"
                />
              </div>

              <div className="segmented" style={{ margin: 0 }} role="group" aria-label="Zone status visibility">
                {(['active', 'inactive', 'all'] as const).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    aria-pressed={activeFilter === mode}
                    className={activeFilter === mode ? 'active' : ''}
                    onClick={() => setActiveFilter(mode)}
                  >
                    {mode === 'active' ? 'Active' : mode === 'inactive' ? 'Inactive' : 'All'}
                  </button>
                ))}
              </div>
            </div>

            {filteredZones.length ? (
              <ul className="m-0 list-none p-0">
                {filteredZones.map((zone) => {
                  const targeted = zone.id === targetedZoneId;
                  return (
                    <li
                      id={`zone-card-${zone.id}`}
                      key={zone.id}
                      aria-current={targeted || undefined}
                      className={`zone-row ${targeted ? 'bg-[var(--surface-muted)] outline outline-2 -outline-offset-2 outline-[var(--primary)]' : ''}`}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <strong className="text-sm text-[var(--text)]">{zone.name}</strong>
                          <span className="font-mono text-xs text-[var(--muted)]">{zone.code}</span>
                        </div>
                        <small className="mt-0.5 block text-xs text-[var(--muted)]">
                          {zone.zone_type} · {zone.level_name || 'Unassigned to level'}
                        </small>
                        {zone.description && (
                          <p className="mb-0 mt-1 max-w-[65ch] text-xs text-[var(--muted)]">
                            {zone.description}
                          </p>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        {!zone.active && <StatusBadge variant="neutral" size="sm">Inactive</StatusBadge>}
                        {zone.is_restricted && <StatusBadge variant="warning" size="sm">Restricted</StatusBadge>}
                        {zone.is_hazardous && <StatusBadge variant="critical" size="sm">Hazard</StatusBadge>}
                        <button
                          type="button"
                          className="button secondary cp-btn-compact"
                          onClick={() => setEditingZoneId(zone.id)}
                        >
                          {canManageSites ? (
                            <>
                              <Edit2 size={13} aria-hidden="true" /> Edit
                            </>
                          ) : (
                            <>
                              <Eye size={13} aria-hidden="true" /> Inspect
                            </>
                          )}
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <div className="p-4">
                <EmptyState
                  title="No matching zones"
                  detail={
                    allZones.length
                      ? 'Adjust your hierarchy, status, or search filter to inspect other zones.'
                      : 'Create an operational zone to associate location reports with this site.'
                  }
                />
              </div>
            )}
          </ControlPanel>
        }
      />

      <CreateSiteModal
        isOpen={showSiteModal}
        managedSiteId={selectedSiteId}
        onClose={() => setShowSiteModal(false)}
        onCreated={(created) => setCreatedSiteBanner(created)}
      />

      <CreateZoneModal
        isOpen={showZoneModal}
        siteId={selectedSiteId}
        structures={hierarchy.structures}
        levelsByStructure={hierarchy.levelsByStructure}
        initialLevelId={hierarchyFilter.kind === 'level' ? hierarchyFilter.levelId : null}
        onClose={() => setShowZoneModal(false)}
        onCreated={(created) => setZoneNotice(`Zone ${created.name} (${created.code}) created.`)}
      />

      <CreateStructureModal
        isOpen={showStructureModal}
        siteId={selectedSiteId}
        onClose={() => setShowStructureModal(false)}
        onCreated={(created) => setZoneNotice(`Structure ${created.name} created.`)}
      />

      <CreateLevelModal
        isOpen={Boolean(levelTargetStructure)}
        siteId={selectedSiteId}
        structure={levelTargetStructure}
        onClose={() => setLevelTargetStructure(null)}
        onCreated={(created) => setZoneNotice(`Level ${created.name} (order ${created.sort_order}) created.`)}
      />

      <ZoneEditorDrawer
        zone={editingZone}
        siteId={selectedSiteId}
        canEdit={canManageSites}
        structures={hierarchy.structures}
        levelsByStructure={hierarchy.levelsByStructure}
        layout={layout.data}
        onClose={() => setEditingZoneId(null)}
        onSaved={(updated) => setZoneNotice(`Zone ${updated.name} (${updated.code}) saved.`)}
      />

      <form className="panel layout-editor" onSubmit={submitLayout} aria-labelledby="facility-layout-heading">
        <div className="panel-heading">
          <div>
            <h2 id="facility-layout-heading">Facility layout</h2>
            <p>Saved version {layout.data.version} · Used by the 2D plan and 3D schematic</p>
          </div>
        </div>
        <textarea
          value={layoutText}
          onChange={(event) => setLayoutText(event.target.value)}
          disabled={!canManageSites}
          aria-label="Facility layout geometry JSON"
        />
        {canManageSites && (
          <div className="page-actions flex flex-wrap items-center gap-3">
            <button
              type="button"
              className="button secondary"
              onClick={handleLoadDemoGeometry}
              disabled={saveLayout.isPending}
              title="Populate and save multi-level underground mining facility geometry"
            >
              <Sparkles size={16} aria-hidden="true" /> Load and save demo geometry
            </button>
            <button className="button primary" disabled={saveLayout.isPending}>
              <Save size={16} aria-hidden="true" /> Save layout
            </button>
          </div>
        )}
        {layoutNotice && (
          <p role="status" className="mx-[18px] mt-3 text-xs text-[var(--muted)]">
            {layoutNotice}
          </p>
        )}
        {saveLayout.isError && (
          <p role="alert" className="form-error mx-[18px] mt-3">
            {saveLayout.error.message}
          </p>
        )}
      </form>
    </div>
  );
}
