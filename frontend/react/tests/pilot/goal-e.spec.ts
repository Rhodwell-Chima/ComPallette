import { expect, test, type Page } from '@playwright/test';

const control = (page: Page, change: Record<string, unknown>) => page.evaluate(detail => {
  window.dispatchEvent(new CustomEvent('goal-e-control', { detail }));
}, change);
const notes = (page: Page) => page.getByRole('textbox', { name: 'Investigation / resolution notes' });
test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  page.on('request', request => {
    if (new URL(request.url()).pathname.startsWith('/api/')) throw new Error('Fixture attempted a real API request');
  });
});

test('foreground polling updates incidents and capped announcements without losing drafts or repeating on reorder/retry', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.clock.install();
  await page.goto('/alerts?fixture=goal-e');
  await expect(page.getByRole('button', { name: /TEST-ALARM-1/ })).toBeVisible();
  const live = page.getByRole('status', { name: 'New incidents' });
  await expect(live).toBeEmpty();
  await notes(page).fill('Bench feedback draft');
  await control(page, { ids: [1, 3] });
  await page.clock.runFor(5100);
  await expect(page.getByRole('button', { name: /TEST-ALARM-3/ })).toBeVisible();
  await expect(live).toHaveText('1 new incident received: #3 TEST-ALARM-3.');
  await expect(notes(page)).toHaveValue('Bench feedback draft');
  await live.evaluate(element => {
    document.documentElement.dataset.fixturePilotAnnouncements = '0';
    new MutationObserver(() => { document.documentElement.dataset.fixturePilotAnnouncements = String(Number(document.documentElement.dataset.fixturePilotAnnouncements) + 1); })
      .observe(element, { childList: true, characterData: true, subtree: true });
  });
  await control(page, { ids: [3, 1] });
  await page.clock.runFor(5100);
  const refreshedAt = await page.getByText('Last successful incident refresh:').locator('time').getAttribute('datetime');
  await control(page, { failed: true });
  await page.clock.runFor(7100);
  await expect(page.getByText(/Refresh failed. Showing previously loaded alerts/)).toBeVisible();
  await expect(page.getByText('Last successful incident refresh:').locator('time')).toHaveAttribute('datetime', refreshedAt!);
  await expect(notes(page)).toHaveValue('Bench feedback draft');
  await control(page, { failed: false });
  await page.clock.runFor(5100);
  await expect(page.getByText(/Refresh failed. Showing previously loaded alerts/)).toHaveCount(0);
  await expect(page.locator('html')).toHaveAttribute('data-fixture-pilot-announcements', '0');
  await page.screenshot({ path: testInfo.outputPath('goal-e-desktop.png'), fullPage: true });
});

test('revoked-site incidents and drafts disappear while the other site retains its draft and keyboard workflow at 390px', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.clock.install();
  await page.goto('/alerts?fixture=goal-e');
  await notes(page).fill('Private site one');
  const site = page.getByRole('combobox', { name: 'Active site' });
  await site.selectOption('2');
  await notes(page).fill('Keep site two');
  await site.selectOption('1');
  await expect(notes(page)).toHaveValue('Private site one');
  await control(page, { revoke: true });
  await page.clock.runFor(6100);
  await expect(site).toHaveValue('2');
  await expect(notes(page)).toHaveValue('Keep site two');
  await expect(page.getByRole('button', { name: /TEST-ALARM-1\b/ })).toHaveCount(0);
  const requests = await page.locator('html').getAttribute('data-fixture-pilot-site-one-requests');
  await page.clock.runFor(11000);
  await expect(page.locator('html')).toHaveAttribute('data-fixture-pilot-site-one-requests', requests!);
  await expect(site.locator('option[value="1"]')).toHaveCount(0);
  const resolve = page.getByRole('button', { name: 'Resolve', exact: true });
  await resolve.focus(); await page.keyboard.press('Enter');
  await expect(page.getByRole('button', { name: 'Cancel', exact: true })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(resolve).toBeFocused();
  await expect(page.getByText('CRITICAL', { exact: true }).first()).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: testInfo.outputPath('goal-e-390.png'), fullPage: true });
});

test('old-site requests are aborted and their late responses cannot replace the new site', async ({ page }) => {
  await page.clock.install();
  await page.goto('/alerts?fixture=goal-e');
  await expect(page.getByRole('button', { name: /TEST-ALARM-1/ })).toBeVisible();
  await control(page, { hold: true });
  await page.clock.runFor(5100);
  await page.getByRole('combobox', { name: 'Active site' }).selectOption('2');
  await expect(page.getByRole('button', { name: /TEST-ALARM-21/ })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('data-fixture-pilot-aborted', 'true');
  await control(page, { release: true });
  await expect(page.locator('html')).toHaveAttribute('data-fixture-pilot-late-completed', 'true');
  await expect(page.getByRole('button', { name: /TEST-ALARM-1\b/ })).toHaveCount(0);
  await expect(page.getByRole('status', { name: 'New incidents' })).toBeEmpty();
});

test('a late incident action after logout cannot reconcile or restore protected data', async ({ page }) => {
  await page.clock.install();
  await page.goto('/alerts?fixture=goal-e');
  await notes(page).fill('Do not restore after logout');
  await control(page, { holdMutation: true });
  await page.getByRole('button', { name: 'Assign to me' }).click();
  await expect(page.getByRole('button', { name: 'Assigning…' })).toBeDisabled();
  await page.getByRole('button', { name: 'Account for TEST-OPERATOR' }).click();
  await page.getByRole('menuitem', { name: /Sign out/ }).click();
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('data-fixture-pilot-mutation-aborted', 'true');
  const requests = await page.locator('html').getAttribute('data-fixture-pilot-site-one-requests');
  await control(page, { release: true });
  await expect(page.locator('html')).toHaveAttribute('data-fixture-pilot-mutation-completed', 'true');
  await page.clock.runFor(11000);
  await expect(page.locator('html')).toHaveAttribute('data-fixture-pilot-site-one-requests', requests!);
  await expect(notes(page)).toHaveCount(0);
});

test('gateway diagnostics distinguish stale worker progress, reported connectivity and missing success', async ({ page }, testInfo) => {
  await page.goto('/gateways?fixture=goal-e');
  const region = page.getByRole('region', { name: 'Service worker progress' });
  await expect(region.getByText('Stale loop report')).toBeVisible();
  await expect(region.getByText('Connected', { exact: true })).toBeVisible();
  await expect(region.getByText('Missing', { exact: true })).toBeVisible();
  await expect(region.getByText('Unknown', { exact: true })).toBeVisible();
  await expect(region.getByText('Last successful progress').first().locator('..')).toContainText('Unavailable');
  const processing = page.getByRole('region', { name: 'Processing evidence' });
  await expect(processing.getByText('Persisted logical events retained for this site').locator('..')).toContainText('0');
  await expect(processing.getByRole('status')).toContainText('shared rejection log is full');
  await expect(processing.getByText('Duplicate deliveries').locator('..')).toContainText('2');
  await expect(processing.getByText('Maximum server receipt preparation time').locator('..')).toContainText('Unavailable');
  await processing.screenshot({ path: testInfo.outputPath('goal-e-processing.png') });
});
