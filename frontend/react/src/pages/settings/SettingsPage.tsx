import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Building2,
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

export type SettingsTabId =
  | 'preferences'
  | 'site'
  | 'safety'
  | 'network'
  | 'integrations';

interface SettingsTabDef {
  id: SettingsTabId;
  label: string;
  shortDesc: string;
  icon: LucideIcon;
}

const SETTINGS_TABS: SettingsTabDef[] = [
  {
    id: 'preferences',
    label: 'Operator Preferences',
    shortDesc: 'Display, acoustics & polling',
    icon: Sliders,
  },
  {
    id: 'site',
    label: 'Site Profile',
    shortDesc: 'Taxonomy, timezone & shifts',
    icon: Building2,
  },
  {
    id: 'safety',
    label: 'Safety Thresholds',
    shortDesc: 'Remote changes unavailable',
    icon: ShieldAlert,
  },
  {
    id: 'network',
    label: 'Network & Gateway',
    shortDesc: 'Registration & diagnostics',
    icon: Radio,
  },
  {
    id: 'integrations',
    label: 'System & Compliance',
    shortDesc: 'Integration status & audit',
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
  const activeTabId = SETTINGS_TABS.find(tab => tab.id === searchParams.get('tab'))?.id ?? 'preferences';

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
            {SETTINGS_TABS.map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTabId === tab.id;
              const isTabDirty = dirtyMap[tab.id];
              const params = new URLSearchParams(searchParams);
              params.set('tab', tab.id);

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
                    <Icon size={18} aria-hidden="true" />
                  </div>
                  <div className="nav-item-meta">
                    <span className="nav-item-label">{tab.label}</span>
                    <span className="nav-item-desc">{tab.shortDesc}</span>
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
          </nav>
        </aside>

        <section
          className="settings-content-viewport"
          aria-labelledby={`settings-tab-${activeTabId}`}
        >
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
            <EmptyState title="Remote threshold changes are unavailable" detail="This release preserves device safety thresholds. The browser cannot read or change the active firmware thresholds." />
          )}

          {activeTabId === 'network' && (
            <section className="settings-tab-content"><h2>Network and gateways</h2><p>Register gateways, review discovered hardware, and track provisioning and diagnostics in the gateway workspace. Radio and buffer settings cannot be changed here.</p><Link className="button primary" to="/gateways">Open gateways</Link></section>
          )}

          {activeTabId === 'integrations' && (
            <section className="settings-tab-content"><h2>Integrations and audit</h2><p>Review backend-reported integration status and recorded operator actions. Webhook configuration and remote retention changes are unavailable in this release.</p><Link className="button" to="/integrations">View integrations</Link> <Link className="button" to="/audit">View audit records</Link></section>
          )}
        </section>
      </div>
    </div>
  );
}
