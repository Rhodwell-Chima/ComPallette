import { createContext, ReactNode, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useOperatorSession } from '../components/AuthGate';
import { ApiError, platformApi, restoreOperatorSite, revokeOperatorSite, subscribeSiteAccessLoss } from '../services/api';
import { Organisation, Site } from '../types';
import { ErrorState, LoadingState } from './ui';
import { API_CONTRACT_VERSION } from '../services/api';

interface PlatformContextValue {
  organisations: Organisation[];
  buildRevision: string;
  sites: Site[];
  selectedSite?: Site;
  selectedSiteId?: number;
  setSelectedSiteId: (siteId: number) => void;
  capabilities: string[];
  can: (capability: string) => boolean;
  theme: 'light' | 'dark';
  toggleTheme: () => void;
  isLoading: boolean;
  scopeUnverified?: boolean;
}

const PlatformContext = createContext<PlatformContextValue | null>(null);
const SITE_STORAGE_KEY = 'compallette.selected-site';
const THEME_STORAGE_KEY = 'compallette.theme';

// Existing query-key contracts put the site in different positions. Never match
// an arbitrary number: it may be a record ID, page number or organisation ID.
export function queryBelongsToSite(key: readonly unknown[], site: number): boolean {
  if (key[0] === 'entity') return key[3] === site;
  if (key[0] === 'user-detail' || key[0] === 'environment-overview' || key[0] === 'environment-readings') return key[2] === site;
  return ['alerts', 'dashboard', 'devices', 'node-history', 'node-capabilities', 'system-summary', 'personnel', 'assets', 'gateways', 'zones', 'structures', 'structure-levels', 'site-detail', 'layout',
    'twin', 'digital-twin', 'audit', 'reports', 'memberships', 'admin-users', 'eligible-devices',
    'eligible-custodians', 'link-accounts', 'navbar-search', 'asset-impact', 'assets-return', 'personnel-return']
    .includes(String(key[0])) && key[1] === site;
}

export function PlatformProvider({ children }: { children: ReactNode }) {
  const { session } = useOperatorSession();
  const client = useQueryClient();
  const [revoked, setRevoked] = useState<number[]>([]);
  const previousSites = useRef<number[]>((session.sites ?? []).map(site => site.id));
  const bootstrap = useQuery({ queryKey: ['platform-bootstrap', session.username], queryFn: ({ signal }) => platformApi.bootstrap(signal), staleTime: 0, refetchInterval: 15_000 });
  useEffect(() => subscribeSiteAccessLoss(site => {
    setRevoked(previous => previous.includes(site) ? previous : [...previous, site]);
    const filters = { predicate: (query: { queryKey: readonly unknown[] }) => queryBelongsToSite(query.queryKey, site) };
    void client.cancelQueries(filters);
    client.removeQueries(filters);
  }), [client]);
  useEffect(() => {
    if (bootstrap.isSuccess && bootstrap.data) {
      const permitted = bootstrap.data.sites.map(site => site.id);
      for (const site of previousSites.current) if (!permitted.includes(site)) revokeOperatorSite(site);
      for (const site of permitted) restoreOperatorSite(site);
      setRevoked(previous => previous.filter(site => !permitted.includes(site)));
      previousSites.current = permitted;
    } else if (bootstrap.error instanceof ApiError && bootstrap.error.status === 403) {
      for (const site of previousSites.current) revokeOperatorSite(site);
    }
  }, [bootstrap.data, bootstrap.dataUpdatedAt, bootstrap.isSuccess, bootstrap.error]);
  const siteStorageKey = `${SITE_STORAGE_KEY}:${session.username ?? 'operator'}`;
  const [requestedSiteId, setSelectedSite] = useState<number | undefined>(() => {
    const stored = window.localStorage.getItem(siteStorageKey);
    return stored ? Number(stored) : undefined;
  });
  const [theme, setTheme] = useState<'light' | 'dark'>(() => window.localStorage.getItem(THEME_STORAGE_KEY) === 'dark' ? 'dark' : 'light');
  const sites = useMemo(() => (bootstrap.data?.sites ?? session.sites ?? []).filter(site => !revoked.includes(site.id)), [bootstrap.data, session.sites, revoked]);
  const selectedSiteId = sites.some((site: Site) => site.id === requestedSiteId) ? requestedSiteId : sites[0]?.id;
  const scopeUnverified = Boolean(bootstrap.data && bootstrap.isError && bootstrap.error instanceof ApiError
    && (bootstrap.error.kind === 'unavailable' || bootstrap.error.kind === 'server'));

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  }, [theme]);

  const value = useMemo<PlatformContextValue>(() => ({
    organisations: bootstrap.data?.organisations ?? [],
    buildRevision: bootstrap.data?.build_revision ?? '',
    sites,
    selectedSiteId,
    selectedSite: sites.find((site: Site) => site.id === selectedSiteId),
    setSelectedSiteId: (siteId) => {
      if (!sites.some((site: Site) => site.id === siteId)) return;
      if (selectedSiteId !== undefined && siteId !== selectedSiteId) {
        void client.cancelQueries({ predicate: query => queryBelongsToSite(query.queryKey, selectedSiteId) });
      }
      window.localStorage.setItem(siteStorageKey, String(siteId));
      setSelectedSite(siteId);
    },
    capabilities: bootstrap.data?.site_capabilities?.[String(selectedSiteId)] ?? [],
    can: (capability) => (bootstrap.data?.site_capabilities?.[String(selectedSiteId)] ?? []).includes(capability),
    theme,
    toggleTheme: () => setTheme(current => current === 'light' ? 'dark' : 'light'),
    isLoading: bootstrap.isLoading,
    scopeUnverified,
  }), [bootstrap.data, bootstrap.isLoading, scopeUnverified, selectedSiteId, siteStorageKey, sites, theme, client]);

  if (bootstrap.isLoading) return <LoadingState label="Checking platform compatibility…" />;
  if (bootstrap.isError && !scopeUnverified) return <ErrorState message="Platform configuration could not be loaded." retry={() => void bootstrap.refetch()} />;
  if (bootstrap.data?.contract_version !== API_CONTRACT_VERSION) return <ErrorState message={`Incompatible backend contract. This frontend requires contract ${API_CONTRACT_VERSION}; deploy matching frontend and backend releases.`} retry={() => void bootstrap.refetch()} />;
  return <PlatformContext.Provider value={value}>{children}</PlatformContext.Provider>;
}

export function usePlatform(): PlatformContextValue {
  const context = useContext(PlatformContext);
  if (!context) throw new Error('usePlatform must be used inside PlatformProvider.');
  return context;
}
