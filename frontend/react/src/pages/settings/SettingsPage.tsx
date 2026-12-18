import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Building2,
  ChevronRight,
  Info,
  Radio,
  Server,
  ShieldAlert,
  Sliders,
  type LucideIcon,
} from 'lucide-react';
import { usePlatform } from '../../platform/PlatformContext';
import { EmptyState, PageHeader, StatusPill } from '../../platform/ui';
import { OperatorPreferencesTab } from './OperatorPreferencesTab';
import { SiteProfileTab } from './SiteProfileTab';
import './settings.css';

export type SettingsTabId =
  | 'preferences'
  | 'site'
  | 'safety'
  | 'network'
  | 'integrations';

type SettingsGroupId = 'workstation' | 'site' | 'platform';

interface SettingsTabDef {
  id: SettingsTabId;
  group: SettingsGroupId;
  label: string;
  tag?: string;
  icon: LucideIcon;
}

const SETTINGS_GROUPS: Array<{ id: SettingsGroupId; label: string }> = [
  { id: 'workstation', label: 'Workstation' },
  { id: 'site', label: 'Site & Operations' },
  { id: 'platform', label: 'Platform & Logs' },
];

const SETTINGS_TABS: SettingsTabDef[] = [
  {
    id: 'preferences',
    group: 'workstation',
    label: 'Operator Preferences',
    tag: 'Local',
    icon: Sliders,
  },
  {
    id: 'site',
    group: 'site',
    label: 'Site Profile',
    icon: Building2,
  },
  {
    id: 'safety',
    group: 'site',
    label: 'Safety Thresholds',
    tag: 'Locked',
    icon: ShieldAlert,
  },
  {
    id: 'network',
    group: 'platform',
    label: 'Network & Gateway',
    icon: Radio,
  },
  {
    id: 'integrations',
    group: 'platform',
    label: 'System & Compliance',
    icon: Server,
  },
];

export function SettingsPage() {
  const { selectedSiteId } = usePlatform();
  return <SettingsContent key={selectedSiteId ?? 'none'} />;
}

function SettingsContent() {
  const { selectedSite } = usePlatform();
  const [searchParams] = useSearchParams();
  const activeTab = SETTINGS_TABS.find(tab => tab.id === searchParams.get('tab')) ?? SETTINGS_TABS[0];
  const activeTabId = activeTab.id;
  const activeGroupLabel = SETTINGS_GROUPS.find(g => g.id === activeTab.group)?.label ?? 'Settings';

  // Track dirty status per tab to display unsaved pill
  const [dirtyMap, setDirtyMap] = useState<Record<SettingsTabId, boolean>>({
    preferences: false,
    site: false,
    safety: false,
    network: false,
    integrations: false,
  });

  const handleDirtyChange = (tabId: SettingsTabId, isDirty: boolean) => {
    setDirtyMap((prev) => (prev[tabId] === isDirty ? prev : { ...prev, [tabId]: isDirty }));
  };

  return (
    <div className="settings-workspace">
      <PageHeader title="Settings & Controls"
        description="Manage workstation preferences and site settings."
        actions={!selectedSite || !selectedSite.active
          ? <StatusPill value={selectedSite ? 'Inactive site' : 'No site selected'} tone="warning" />
          : undefined} />

      <div className="settings-layout">
        <aside className="settings-nav-sidebar">
          <nav className="settings-nav-list" aria-label="Settings categories">
            {SETTINGS_GROUPS.map((group) => (
              <div key={group.id} className="settings-nav-group">
                <span className="settings-nav-group-label">{group.label}</span>
                {SETTINGS_TABS.filter((tab) => tab.group === group.id).map((tab) => {
                  const Icon = tab.icon;
                  const isActive = activeTabId === tab.id;
                  const isTabDirty = dirtyMap[tab.id];
                  const params = new URLSearchParams(searchParams);
                  params.set('tab', tab.id);
                  const rightTag = tab.id === 'site' && selectedSite?.code ? selectedSite.code : tab.tag;

                  return (
                    <Link
                      key={tab.id}
                      to={{ search: `?${params}` }}
                      replace
                      id={`settings-tab-${tab.id}`}
                      aria-current={isActive ? 'page' : undefined}
                      className={`settings-nav-item ${isActive ? 'active' : ''}`}
                    >
                      <div className="nav-item-icon">
                        <Icon size={16} aria-hidden="true" />
                      </div>
                      <div className="nav-item-meta">
                        <span className="nav-item-label">{tab.label}</span>
                        {!isTabDirty && rightTag && (
                          <span className="nav-item-tag">{rightTag}</span>
                        )}
                      </div>
                      {isTabDirty && (
                        <span
                          className="nav-item-dirty-badge"
                          title="Unsaved modifications pending"
                          aria-label="Unsaved modifications pending"
                        />
                      )}
                    </Link>
                  );
                })}
              </div>
            ))}
          </nav>
        </aside>

        <section
          className="settings-content-viewport"
          aria-labelledby={`settings-tab-${activeTabId}`}
        >
          <div className="settings-column">
            <nav className="settings-breadcrumb" aria-label="Settings path">
              <span>{activeGroupLabel}</span>
              <ChevronRight size={13} aria-hidden="true" />
              <span aria-current="location">{activeTab.label}</span>
            </nav>

            {activeTabId === 'preferences' && (
              <OperatorPreferencesTab
                onDirtyChange={(d) => handleDirtyChange('preferences', d)}
              />
            )}

            {activeTabId === 'site' && (
              selectedSite ? (
                <SiteProfileTab
                  onDirtyChange={(d) => handleDirtyChange('site', d)}
                />
              ) : (
                <EmptyState
                  title="No Site Selected"
                  detail="Select a permitted industrial site from the navigation header to configure site identity, shifts, and industry presets."
                />
              )
            )}

            {activeTabId === 'safety' && (
              <div className="settings-tab-content">
                <div className="settings-section-header">
                  <div>
                    <h2 className="settings-section-title">Safety Thresholds</h2>
                    <p className="settings-section-desc">
                      Device safety limits remain enforced directly on provisioned hardware nodes.
                    </p>
                  </div>
                </div>
                <div className="callout-muted">
                  <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
                  <span>
                    Threshold edits are restricted to field firmware tooling so browser sessions cannot override life-safety alarms.
                  </span>
                </div>
                <div className="settings-divider-section">
                  <EmptyState title="Remote threshold changes are unavailable" detail="This release preserves device safety thresholds. The browser cannot read or change the active firmware thresholds." />
                </div>
              </div>
            )}

            {activeTabId === 'network' && (
              <section className="settings-tab-content">
                <div className="settings-section-header">
                  <div>
                    <h2 className="settings-section-title">Network and gateways</h2>
                    <p className="settings-section-desc">
                      Register gateways, review discovered hardware, and track provisioning and diagnostics in the gateway workspace.
                    </p>
                  </div>
                </div>
                <div className="callout-muted">
                  <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
                  <span>Radio and buffer settings cannot be changed here. Use the gateway workspace for hardware management.</span>
                </div>
                <div className="settings-divider-section">
                  <div className="settings-divider-section-header">
                    <h3>Gateway operations</h3>
                    <p>Manage LoRaWAN/field gateway registration, uplink timing, and health diagnostics.</p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Link className="button primary" to="/gateways">Open gateways</Link>
                  </div>
                </div>
              </section>
            )}

            {activeTabId === 'integrations' && (
              <section className="settings-tab-content">
                <div className="settings-section-header">
                  <div>
                    <h2 className="settings-section-title">Integrations and audit</h2>
                    <p className="settings-section-desc">
                      Review backend-reported integration status and recorded operator actions.
                    </p>
                  </div>
                </div>
                <div className="callout-muted">
                  <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
                  <span>Webhook configuration and remote retention changes are unavailable in this release.</span>
                </div>
                <div className="settings-divider-section">
                  <div className="settings-divider-section-header">
                    <h3>Read-only workspaces</h3>
                    <p>Inspect authoritative backend integration status and immutable operator action records.</p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Link className="button primary" to="/integrations">View integrations</Link>
                    <Link className="button secondary" to="/audit">View audit records</Link>
                  </div>
                </div>
              </section>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
