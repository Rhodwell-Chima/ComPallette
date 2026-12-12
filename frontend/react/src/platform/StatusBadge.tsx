import { type ReactNode } from 'react';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from './navigation/styles';

const statusBadgeVariants = cva('cp-badge tabular-nums', {
  variants: {
    variant: {
      online: 'cp-badge--online',
      confirmed: 'cp-badge--online',
      stale: 'cp-badge--stale',
      warning: 'cp-badge--stale',
      timeout: 'cp-badge--timeout',
      offline: 'cp-badge--offline',
      critical: 'cp-badge--offline',
      queued: 'cp-badge--queued',
      neutral: 'cp-badge--neutral',
    },
    size: {
      sm: 'cp-badge--sm',
      md: 'cp-badge--md',
    },
  },
  defaultVariants: {
    variant: 'neutral',
    size: 'md',
  },
});

export type StatusBadgeVariant = NonNullable<VariantProps<typeof statusBadgeVariants>['variant']>;

export interface StatusBadgeProps extends VariantProps<typeof statusBadgeVariants> {
  children: ReactNode;
  dot?: boolean;
  pulse?: boolean;
  icon?: ReactNode;
  className?: string;
  title?: string;
}

/** Semantic status badge with optional live indicator dot for control-plane views. */
export function StatusBadge({
  variant = 'neutral',
  size = 'md',
  dot = false,
  pulse = false,
  icon,
  children,
  className,
  title,
}: StatusBadgeProps) {
  return (
    <span className={cn(statusBadgeVariants({ variant, size }), className)} title={title}>
      {dot && <span className={cn('cp-dot', pulse && 'cp-dot--pulse')} aria-hidden="true" />}
      {icon && <span className="cp-badge-icon" aria-hidden="true">{icon}</span>}
      <span>{children}</span>
    </span>
  );
}
