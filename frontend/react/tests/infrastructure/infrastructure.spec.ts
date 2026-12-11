import { expect, test } from '@playwright/test';

const fixture = '?fixture=infrastructure-registry';

test('opens exact reporting counts and returns focus to the filtered registry row', async ({ page }) => {
  await page.goto('/infrastructure' + fixture);
  const reporting = page.getByRole('region', { name: 'Device reporting' });
  await expect(reporting.getByRole('link', { name: 'Online 27', exact: true })).toBeVisible();
  await expect(reporting.getByRole('link', { name: 'Never reported 1' })).toBeVisible();
  await expect(reporting.getByRole('link', { name: 'Unknown 1' })).toBeVisible();
  await reporting.getByRole('link', { name: 'Offline 1', exact: true }).click();
  const results = page.getByRole('region', { name: 'Device results' });
  await expect(results.getByRole('link', { name: 'OFFLINE-GATEWAY' })).toBeVisible();
  await expect(results.getByText(/STALE-ANCHOR/)).toHaveCount(0);
  await expect(page.locator('html')).toHaveAttribute('data-fixture-registry-requests', '1');
  await results.getByRole('link', { name: 'OFFLINE-GATEWAY' }).press('Enter');
  await expect(page.getByRole('heading', { name: 'OFFLINE-GATEWAY', exact: true })).toBeVisible();
  const evidence = page.getByRole('region', { name: 'Device reporting' });
  await expect(evidence.getByRole('heading', { name: 'Communication', exact: true }).locator('..')).toContainText('Offline');
  await expect(evidence.getByRole('heading', { name: 'Commissioning and location' }).locator('..')).toContainText('Commissioned');
  await expect(evidence.getByRole('heading', { name: 'Stored diagnostics' }).locator('..')).toContainText('Stored sensor flag');
  await page.getByRole('link', { name: 'Back to devices' }).click();
  await expect(page.getByRole('combobox', { name: 'Reporting status' })).toHaveValue('offline');
  await expect(results.getByRole('link', { name: 'OFFLINE-GATEWAY' })).toBeFocused();
  await page.goBack();
  await expect(page.getByRole('heading', { name: 'Infrastructure', level: 1 })).toBeVisible();
});

test('clamps pagination and exposes archived, simulated, and never-reported records', async ({ page }) => {
  await page.goto('/devices' + fixture + '&page=99&size=10');
  const results = page.getByRole('region', { name: 'Device results' });
  await expect(page.getByRole('status').filter({ hasText: '31 devices' })).toHaveText('31 devices · Page 4 of 4');
  await expect(page).toHaveURL(/page=4/);
  await page.getByRole('searchbox', { name: 'Device ID' }).fill('missing');
  await expect(page.getByRole('heading', { name: 'No matching devices' })).toBeVisible();
  await expect(page).not.toHaveURL(/page=/);
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await page.getByRole('combobox', { name: 'Records' }).selectOption('archived');
  await expect(results.getByRole('link', { name: 'ARCHIVED-HARDWARE' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Records' }).selectOption('simulated');
  await expect(results.getByRole('link', { name: 'SIMULATED-HARDWARE' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Records' }).selectOption('active');
  await page.getByRole('combobox', { name: 'Reporting status' }).selectOption('never');
  await expect(results.getByRole('link', { name: 'WAITING-FOR-REPORT' })).toBeVisible();
  await expect(results.getByText('Online', { exact: true })).toHaveCount(0);
});

test('protects device detail across sites and hides the technician actions for a viewer', async ({ page }) => {
  await page.goto('/devices/SECOND-SITE-TAG' + fixture);
  await expect(page.getByRole('heading', { name: 'Record belongs to another site' })).toBeVisible();
  await expect(page.getByText('Stored sensor flag')).toHaveCount(0);
  await page.getByRole('button', { name: 'Switch to TEST SITE 2' }).click();
  await expect(page.getByRole('heading', { name: 'SECOND-SITE-TAG' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Transfer site' })).toHaveCount(0);
  await page.getByRole('link', { name: 'Back to devices' }).click();
  await expect(page.getByRole('button', { name: 'Commission Device' })).toHaveCount(0);
  await page.goto('/devices/RESTRICTED-TAG' + fixture);
  await expect(page.getByText('Record could not be loaded or is outside your access.')).toBeVisible();
  await expect(page.getByText('Stored sensor flag')).toHaveCount(0);
});

for (const scenario of ['failure', 'forbidden'] as const) {
  test(`handles a registry refresh ${scenario}`, async ({ page }) => {
    await page.goto(`/devices?fixture=infrastructure-${scenario}`);
    await expect(page.getByRole('link', { name: 'TRACK-01', exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Refresh registry' }).click();
    if (scenario === 'failure') {
      await expect(page.getByText('Registry refresh failed. Showing previously loaded records.')).toBeVisible();
      await expect(page.getByRole('link', { name: 'TRACK-01', exact: true })).toBeVisible();
    } else {
      await expect(page.getByText('The registry is outside your access or the site is no longer available.')).toBeVisible();
      await expect(page.getByRole('link', { name: 'TRACK-01', exact: true })).toHaveCount(0);
      await expect(page.getByRole('button', { name: 'Commission Device' })).toHaveCount(0);
    }
  });
}

test('aborts the old registry request on site switch and ignores its late response', async ({ page }) => {
  await page.goto('/devices?fixture=infrastructure-race');
  await expect(page.locator('html')).toHaveAttribute('data-fixture-registry-requests', '1');
  await page.getByRole('combobox', { name: 'Active site' }).selectOption('2');
  await expect(page.getByRole('link', { name: 'SECOND-SITE-TAG' })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('data-fixture-registry-aborted', 'true');
  await expect(page.locator('html')).toHaveAttribute('data-fixture-registry-late', 'true');
  await expect(page.getByRole('link', { name: 'TRACK-01' })).toHaveCount(0);
});

test('requires hardware selection and links the queued command to its history', async ({ page }) => {
  await page.goto('/devices?fixture=infrastructure-commissioning');
  await page.getByRole('button', { name: 'Commission Device', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Commission Discovered Hardware' });
  const submit = dialog.getByRole('button', { name: 'Commission Device', exact: true });
  await dialog.getByPlaceholder('e.g. WEARABLE-105').fill('TAG-NEW');
  await expect(submit).toBeDisabled();
  await dialog.getByRole('combobox', { name: /Discovered Hardware/ }).selectOption('10');
  await submit.click();
  await expect(dialog.getByRole('status')).toContainText('QUEUED. Awaiting device confirmation.');
  const command = await page.locator('html').getAttribute('data-fixture-command-id');
  expect(command).toBeTruthy();
  await dialog.getByRole('link', { name: 'View command history' }).click();
  await expect(page.getByRole('heading', { name: 'Command history' })).toBeFocused();
  const history = page.getByRole('region', { name: 'Command history' });
  await expect(history.getByText(`· Command ${command}`, { exact: true })).toBeVisible();
  await expect(history.getByText('QUEUED', { exact: true })).toBeVisible();
});

test('distinguishes a linked managed zone from the saved layout on a narrow screen', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 740 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/sites-zones' + fixture + '&zone=7');
  const zone = page.getByRole('region', { name: 'Managed zones' }).getByRole('listitem');
  await expect(zone).toHaveAttribute('aria-current', 'true');
  await expect(zone).toContainText('North access');
  await expect(zone).toContainText('Restricted');
  const layout = page.getByRole('form', { name: 'Facility layout' });
  await expect(layout).toContainText('Saved version 1');
  await expect(layout.getByRole('button', { name: 'Save layout' })).toBeEnabled();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

for (const [width, theme] of [[320, 'light'], [768, 'dark'], [1440, 'light']] as const) {
  test(`reflows Infrastructure and Devices at ${width}px in ${theme}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 920 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.addInitScript(value => localStorage.setItem('compallette.theme', value), theme);
    await page.goto('/infrastructure' + fixture);
    await expect(page.getByRole('heading', { name: 'Infrastructure', level: 1 })).toBeVisible();
    const stale = page.getByRole('link', { name: 'Stale 1', exact: true });
    await expect(stale).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: testInfo.outputPath('overview.png') });
    await stale.press('Enter');
    const results = page.getByRole('region', { name: 'Device results' });
    await results.focus();
    await expect(results).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: testInfo.outputPath('devices.png') });
    await results.getByRole('link', { name: /STALE-ANCHOR/ }).press('Enter');
    await expect(page.getByText('North access (NORTH ACCESS)')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: testInfo.outputPath('detail.png') });
  });
}
