import type { SiteMembership } from '../../types';

export interface UserMembershipScope {
  orgWide?: SiteMembership;
  siteSpecific?: SiteMembership;
  isOrgWideOnly: boolean;
  hasDualMembership: boolean;
}

export const ALL_MEMBERSHIP_ROLES = [
  'ORG_ADMIN',
  'SITE_ADMIN',
  'OPERATIONS',
  'SAFETY',
  'TECHNICIAN',
  'VIEWER',
] as const;

export function assignableRoles(isSuperuser: boolean | undefined): string[] {
  return ALL_MEMBERSHIP_ROLES.filter((role) => isSuperuser || role !== 'ORG_ADMIN');
}

/**
 * Separates org-wide (`site === null`) and site-specific (`site === siteId`)
 * memberships per user so PostgreSQL's NULLS FIRST ordering never hides scope
 * mismatches (`account_views.py:25`).
 */
export function indexMembershipsByUser(
  memberships: SiteMembership[],
  siteId: number,
): Map<number, UserMembershipScope> {
  const byUser = new Map<number, { orgWide?: SiteMembership; siteSpecific?: SiteMembership }>();

  for (const membership of memberships) {
    const entry = byUser.get(membership.user) ?? {};
    if (membership.site === null) {
      entry.orgWide = membership;
    } else if (membership.site === siteId) {
      entry.siteSpecific = membership;
    }
    byUser.set(membership.user, entry);
  }

  const result = new Map<number, UserMembershipScope>();
  for (const [userId, entry] of byUser.entries()) {
    result.set(userId, {
      orgWide: entry.orgWide,
      siteSpecific: entry.siteSpecific,
      isOrgWideOnly: Boolean(entry.orgWide && !entry.siteSpecific),
      hasDualMembership: Boolean(entry.orgWide && entry.siteSpecific),
    });
  }
  return result;
}
