import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AccessPage } from '../src/pages/access/AccessPage';
import { ApiError, platformApi } from '../src/services/api';
import type { AdminUserItem, SiteMembership } from '../src/types';

let mockSuperuser = false;

vi.mock('../src/components/AuthGate', () => ({
  useOperatorSession: () => ({
    session: { username: 'orgadmin', authenticated: true, is_superuser: mockSuperuser },
  }),
}));

vi.mock('../src/platform/PlatformContext', () => ({
  usePlatform: () => ({
    selectedSiteId: 1,
    selectedSite: {
      id: 1,
      organisation: 1,
      organisation_name: 'Copperbelt Mining',
      name: 'North Shaft',
      code: 'NS-1',
      industry: 'mining',
      timezone: 'Africa/Lusaka',
      active: true,
    },
    can: (cap: string) => cap === 'manage_users',
  }),
}));

const USERS: AdminUserItem[] = [
  {
    id: 10,
    username: 'org_only',
    email: 'org@mine.local',
    first_name: 'Org',
    last_name: 'Lead',
    full_name: 'Org Lead',
    role: 'ORG_ADMIN',
    status: 'ACTIVE',
    last_active: null,
    site_id: 1,
    site_name: 'North Shaft',
    organisation_name: 'Copperbelt Mining',
    capabilities: ['view', 'manage_users'],
  },
  {
    id: 11,
    username: 'site_op',
    email: 'op@mine.local',
    first_name: 'Site',
    last_name: 'Operator',
    full_name: 'Site Operator',
    role: 'SAFETY',
    status: 'ACTIVE',
    last_active: null,
    site_id: 1,
    site_name: 'North Shaft',
    organisation_name: 'Copperbelt Mining',
    assigned_personnel_id: '77',
    assigned_node_id: 'WEARABLE-1',
    capabilities: ['view', 'operate_alerts'],
  },
];

const MEMBERSHIPS: SiteMembership[] = [
  {
    id: 1,
    user: 10,
    username: 'org_only',
    organisation: 1,
    organisation_name: 'Copperbelt Mining',
    site: null,
    role: 'ORG_ADMIN',
    active: true,
  },
  {
    id: 2,
    user: 11,
    username: 'site_op',
    organisation: 1,
    organisation_name: 'Copperbelt Mining',
    site: 1,
    site_name: 'North Shaft',
    role: 'SAFETY',
    active: true,
  },
];

function renderAccessPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AccessPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  mockSuperuser = false;
  vi.spyOn(platformApi, 'users').mockResolvedValue({
    users: USERS,
    total: 2,
    page: 1,
    page_size: 25,
    total_pages: 1,
  });
  vi.spyOn(platformApi, 'memberships').mockResolvedValue({ memberships: MEMBERSHIPS });
  vi.spyOn(platformApi, 'userDetail').mockImplementation(async (userId) =>
    USERS.find((u) => u.id === userId) ?? USERS[0],
  );
});

describe('AccessPage & multi-site memberships', () => {
  it('renders Org-wide vs Site-specific badges, excludes org-wide-only rows from bulk selection, and removes PENDING', async () => {
    renderAccessPage();

    expect(await screen.findByText('@org_only')).toBeVisible();
    expect(screen.getByText('Org-wide')).toBeVisible();
    expect(screen.getByText('Site-specific')).toBeVisible();

    expect(screen.getByRole('button', { name: 'Select org_only' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Select site_op' })).toBeEnabled();

    const statusFilter = screen.getByRole('combobox', { name: 'Filter by status' });
    expect(within(statusFilter).queryByRole('option', { name: 'PENDING' })).not.toBeInTheDocument();
  });

  it('disables site-local PATCH on org-wide-only user in drawer and surfaces PATCH errors visibly', async () => {
    vi.spyOn(platformApi, 'updateUser').mockRejectedValue(
      new ApiError('You cannot suspend your own membership.', 400, 'validation'),
    );

    renderAccessPage();
    await screen.findByText('@org_only');

    await userEvent.click(screen.getByRole('button', { name: 'Edit org_only' }));
    const drawer = await screen.findByRole('dialog');
    expect(within(drawer).getByText(/Site-local role or status updates require a site-specific membership row/i)).toBeVisible();
    expect(within(drawer).getByRole('button', { name: 'Save Changes' })).toBeDisabled();
    expect(within(drawer).queryByRole('option', { name: 'PENDING' })).not.toBeInTheDocument();

    await userEvent.click(within(drawer).getByRole('button', { name: 'Close details' }));
    await userEvent.click(screen.getByRole('button', { name: 'Edit site_op' }));
    const opDrawer = await screen.findByRole('dialog');
    await userEvent.click(within(opDrawer).getByRole('button', { name: 'Save Changes' }));
    expect(await within(opDrawer).findByRole('alert')).toHaveTextContent(
      'You cannot suspend your own membership.',
    );
  });

  it('grants site access via POST /api/v1/access/memberships and pivots to Create Operator on 404', async () => {
    const assign = vi
      .spyOn(platformApi, 'assignMembership')
      .mockRejectedValueOnce(new ApiError('User not found', 404, 'validation'))
      .mockResolvedValueOnce({
        id: 99,
        user: 12,
        username: 'tech_existing',
        organisation: 1,
        organisation_name: 'Copperbelt Mining',
        site: 1,
        site_name: 'North Shaft',
        role: 'TECHNICIAN',
        active: true,
      });

    renderAccessPage();
    await screen.findByText('@site_op');

    await userEvent.click(screen.getByRole('button', { name: 'Grant Site Access' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByRole('option', { name: 'ORG_ADMIN' })).not.toBeInTheDocument();

    await userEvent.type(within(dialog).getByLabelText(/Existing Username/), 'unknown_user');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Grant Access' }));

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(/unknown_user/);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create new operator instead' }));

    const createDialog = await screen.findByRole('dialog');
    expect(within(createDialog).getByLabelText(/Django Username/)).toHaveValue('unknown_user');
    await userEvent.click(within(createDialog).getByRole('button', { name: 'Cancel' }));

    await userEvent.click(screen.getByRole('button', { name: 'Grant Site Access' }));
    const grantDialog2 = await screen.findByRole('dialog');
    await userEvent.type(within(grantDialog2).getByLabelText(/Existing Username/), 'tech_existing');
    await userEvent.selectOptions(within(grantDialog2).getByLabelText(/Site Role/), 'TECHNICIAN');
    await userEvent.click(within(grantDialog2).getByRole('button', { name: 'Grant Access' }));

    await waitFor(() =>
      expect(assign).toHaveBeenLastCalledWith(1, 'tech_existing', 'TECHNICIAN'),
    );
  });

  it('surfaces bulkMutation errors visibly in role=alert', async () => {
    vi.spyOn(platformApi, 'bulkUserAction').mockRejectedValue(
      new ApiError('Cannot suspend your own membership.', 400, 'validation'),
    );
    renderAccessPage();
    await screen.findByText('@site_op');

    await userEvent.click(screen.getByRole('button', { name: 'Select site_op' }));
    await userEvent.click(screen.getByRole('button', { name: 'Suspend' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot suspend your own membership.');
  });

  it('submits first/last name on operator creation, prompts password setup, confirms bulk role change, and links assigned records', async () => {
    mockSuperuser = true;
    const createUser = vi.spyOn(platformApi, 'createUser').mockResolvedValue({
      id: 42,
      username: 'jdoe_shift1',
      role: 'SAFETY',
      status: 'ACTIVE',
      message: 'Account provisioned; set an initial password before first login.',
    });
    const bulkAction = vi.spyOn(platformApi, 'bulkUserAction').mockResolvedValue({
      updated_count: 1,
      action: 'change_role',
    });

    renderAccessPage();
    await screen.findByText('@site_op');

    // Assigned personnel/node links inside UserDetailDrawer
    await userEvent.click(screen.getByRole('button', { name: 'Edit site_op' }));
    const opDrawer = await screen.findByRole('dialog');
    expect(within(opDrawer).getByRole('link', { name: 'Personnel #77' })).toHaveAttribute('href', '/personnel/77');
    expect(within(opDrawer).getByRole('link', { name: 'WEARABLE-1' })).toHaveAttribute('href', '/devices/WEARABLE-1');
    await userEvent.click(within(opDrawer).getByRole('button', { name: 'Close details' }));

    // Bulk role change confirmation modal
    await userEvent.click(screen.getByRole('button', { name: 'Select site_op' }));
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Bulk role' }), 'TECHNICIAN');
    await userEvent.click(screen.getByRole('button', { name: 'Apply role' }));
    const confirmModal = await screen.findByRole('dialog');
    expect(confirmModal).toHaveTextContent(/Confirm Bulk Role Change/i);
    await userEvent.click(within(confirmModal).getByRole('button', { name: 'Confirm Role Change' }));
    await waitFor(() =>
      expect(bulkAction).toHaveBeenCalledWith('change_role', [11], 1, { role: 'TECHNICIAN' }),
    );

    // Operator creation with first/last name + post-creation password banner CTA
    await userEvent.click(screen.getByRole('button', { name: 'Add Operator' }));
    const createDialog = await screen.findByRole('dialog');
    await userEvent.type(within(createDialog).getByLabelText(/Django Username/), 'jdoe_shift1');
    await userEvent.type(within(createDialog).getByLabelText(/First Name/), 'Jane');
    await userEvent.type(within(createDialog).getByLabelText(/Last Name/), 'Doe');
    await userEvent.type(within(createDialog).getByLabelText(/Email Address/), 'jane@mine.local');
    await userEvent.selectOptions(within(createDialog).getByLabelText(/^Role/), 'SAFETY');
    await userEvent.click(within(createDialog).getByRole('button', { name: 'Create Account' }));

    await waitFor(() =>
      expect(createUser).toHaveBeenCalledWith(1, {
        username: 'jdoe_shift1',
        first_name: 'Jane',
        last_name: 'Doe',
        email: 'jane@mine.local',
        role: 'SAFETY',
      }),
    );

    const passwordCta = await screen.findByRole('button', { name: 'Set initial password' });
    await userEvent.click(passwordCta);
    const pwDrawer = await screen.findByRole('dialog');
    await waitFor(() => expect(within(pwDrawer).getByLabelText(/New Password/i)).toHaveFocus());
  });
});
