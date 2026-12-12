import { type ReactNode } from 'react';
import { cn } from './navigation/styles';
import { StatusBadge, type StatusBadgeVariant } from './StatusBadge';

export interface ControlPanelProps {
  children: ReactNode;
  className?: string;
  as?: 'section' | 'div' | 'article';
  'aria-labelledby'?: string;
  'aria-label'?: string;
}

/** Crisp 1px-bordered control-plane surface container without heavy shadow noise. */
export function ControlPanel({
  children,
  className,
  as: Component = 'section',
  ...aria
}: ControlPanelProps) {
  return (
    <Component className={cn('cp-panel', className)} {...aria}>
      {children}
    </Component>
  );
}

export interface PanelHeaderProps {
  title: string;
  titleId?: string;
  titleRef?: React.Ref<HTMLHeadingElement>;
  titleTabIndex?: number;
  subtitle?: ReactNode;
  badge?: ReactNode;
  actions?: ReactNode;
  className?: string;
}

/** Consistent dense header bar for control-plane panels. */
export function PanelHeader({
  title,
  titleId,
  titleRef,
  titleTabIndex,
  subtitle,
  badge,
  actions,
  className,
}: PanelHeaderProps) {
  return (
    <div className={cn('cp-panel-header', className)}>
      <div className="cp-panel-header-main">
        <div className="cp-panel-title-row">
          <h2 id={titleId} ref={titleRef} tabIndex={titleTabIndex}>{title}</h2>
          {badge}
        </div>
        {subtitle && <p className="cp-panel-subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="cp-panel-actions">{actions}</div>}
    </div>
  );
}

export interface MasterDetailSplitProps {
  master: ReactNode;
  detail: ReactNode;
  className?: string;
}

/** Responsive two-column master-detail layout for fleet directories and live inspectors. */
export function MasterDetailSplit({ master, detail, className }: MasterDetailSplitProps) {
  return (
    <div className={cn('cp-split-layout', className)}>
      <div className="cp-split-master">{master}</div>
      <div className="cp-split-detail">{detail}</div>
    </div>
  );
}

export function MetricStrip({
  children,
  className,
  'aria-label': ariaLabel,
}: {
  children: ReactNode;
  className?: string;
  'aria-label'?: string;
}) {
  return (
    <div className={cn('cp-telemetry-strip', className)} role={ariaLabel ? 'region' : undefined} aria-label={ariaLabel}>
      {children}
    </div>
  );
}

export interface MetricPillProps {
  label: string;
  value: ReactNode;
  tone?: StatusBadgeVariant;
  badgeLabel?: string;
  meta?: ReactNode;
  className?: string;
}

/** Compact inline metric pill for telemetry strips and status bars. */
export function MetricPill({ label, value, tone, badgeLabel, meta, className }: MetricPillProps) {
  return (
    <div className={cn('cp-metric-pill', className)}>
      <span className="cp-metric-pill-label">{label}</span>
      <div className="cp-metric-pill-value-row">
        <strong className="tabular-nums">{value}</strong>
        {badgeLabel && <StatusBadge variant={tone ?? 'neutral'} size="sm" dot>{badgeLabel}</StatusBadge>}
      </div>
      {meta && <span className="cp-metric-pill-meta">{meta}</span>}
    </div>
  );
}

export interface ActionEmptyStateProps {
  icon?: ReactNode;
  title: string;
  description: string;
  actions?: ReactNode;
  compact?: boolean;
  className?: string;
}

/** Structured empty state that guides operator action rather than leaving blank whitespace. */
export function ActionEmptyState({
  icon,
  title,
  description,
  actions,
  compact = false,
  className,
}: ActionEmptyStateProps) {
  return (
    <div className={cn('cp-empty-state', compact && 'cp-empty-state--compact', className)}>
      {icon && <div className="cp-empty-icon" aria-hidden="true">{icon}</div>}
      <div className="cp-empty-copy">
        <h3>{title}</h3>
        <p>{description}</p>
      </div>
      {actions && <div className="cp-empty-actions">{actions}</div>}
    </div>
  );
}
