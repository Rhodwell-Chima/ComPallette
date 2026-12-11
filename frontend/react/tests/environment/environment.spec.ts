import { expect, test } from '@playwright/test';

const path = '/environment?fixture=environment-workspace&site=1&zone=code%3ANORTH+ACCESS';

test('keeps the bounded preview independent of the paginated history', async ({ page }) => {
  await page.goto(path);
  const preview = page.getByRole('region', { name: 'Recent readings preview' });
  const history = page.getByRole('region', { name: 'Reading history' });
  const plot = preview.getByRole('img', { name: /97 readings in °C/ });
  await expect(plot).toBeVisible();
  await expect(preview).toContainText('100 loaded of 123 recorded');
  await expect(plot.locator('polyline')).toHaveCount(0);
  await expect(history.getByRole('cell', { name: '0 °C', exact: true })).toBeVisible();
  await expect(history.getByRole('cell', { name: 'Not reported', exact: true })).toBeVisible();
  await expect(history.getByRole('cell', { name: 'Invalid timestamp' })).toBeVisible();
  await expect(history.getByRole('cell', { name: /future-dated/ })).toBeVisible();
  await expect(history.getByRole('cell', { name: 'OLD BAY' }).first()).toBeVisible();
  await history.getByRole('button', { name: 'Next page' }).click();
  await expect(history.getByRole('status')).toContainText('Loading page 2 · showing page 1');
  await expect(history.getByRole('cell', { name: '25 °C', exact: true })).toBeVisible();
  await expect(plot).toBeVisible();
  await preview.getByRole('button', { name: 'Show preview records in table' }).press('Enter');
  await expect(history.getByRole('heading')).toBeFocused();
  await expect(history.getByRole('combobox', { name: 'Items per page' })).toHaveValue('100');
  await expect(history.getByRole('row')).toHaveCount(101);
  await expect(page.locator('html')).toHaveAttribute('data-fixture-environment-readings', '3');
});

test('distinguishes capture, receipt, freshness and per-sample validity', async ({ page }) => {
  await page.goto(path.replace('environment-workspace', 'environment-evidence'));
  const temperature = page.getByRole('region', { name: 'Temperature', exact: true });
  await expect(temperature.getByText('0 °C', { exact: true }).first()).toBeVisible();
  await expect(temperature.getByText('Current at refresh', { exact: true }).first()).toBeVisible();
  await expect(temperature.getByText('Valid when recorded', { exact: true }).first()).toBeVisible();
  await expect(temperature.getByText('Gas sensor warming', { exact: true })).toHaveCount(0);
  const captured = await temperature.getByText('Captured', { exact: true }).first().locator('+ dd time').getAttribute('datetime');
  const received = await temperature.getByText('Received by server', { exact: true }).first().locator('+ dd time').getAttribute('datetime');
  expect(Date.parse(received!) - Date.parse(captured!)).toBe(10_000);

  await page.getByRole('combobox', { name: 'Latest recorded zone' }).selectOption('code:SERVICE BAY');
  const gas = page.getByRole('region', { name: 'Gas resistance', exact: true });
  await expect(gas.getByText('Unavailable', { exact: true })).toBeVisible();
  await expect(gas.getByText('Historical', { exact: true }).first()).toBeVisible();
  await expect(gas.getByText('Recorded sample quality').locator('+ dd')).toHaveText('Validity unreported');
  const records = gas.getByRole('region', { name: 'Historical readings', exact: true });
  await expect(records.getByRole('cell', { name: '55000 Ω', exact: true })).toBeVisible();
  await expect(records.getByRole('cell', { name: 'Gas sensor warming', exact: true })).toBeVisible();
  await expect(gas.getByRole('link', { name: 'Device details' })).toHaveAttribute('href', '/devices/SOUTH-2');
  await expect(page.locator('html')).toHaveAttribute('data-fixture-environment-readings', '4');
});

test('restores zone selection on back and isolates site access and empty states', async ({ page }) => {
  await page.goto(path);
  const zone = page.getByRole('combobox', { name: 'Latest recorded zone' });
  await expect(zone).toHaveValue('code:NORTH ACCESS');
  await expect(page.getByRole('heading', { name: 'Temperature' })).toBeVisible();
  await zone.selectOption('code:SERVICE BAY');
  await expect(page.getByRole('heading', { name: 'Gas resistance' })).toBeVisible();
  await expect(page.getByText('55000 Ω', { exact: true }).first()).toBeVisible();
  await page.goBack();
  await expect(zone).toHaveValue('code:NORTH ACCESS');
  await page.getByRole('combobox', { name: 'Active site' }).selectOption('2');
  await expect(page.getByRole('heading', { name: 'No environmental readings recorded' })).toBeVisible();
  await expect(page.getByText('NORTH-1', { exact: false })).toHaveCount(0);
  await page.getByRole('button', { name: 'Switch to linked site' }).click();
  await expect(zone).toHaveValue('code:NORTH ACCESS');
  await page.goto('/environment?fixture=environment-workspace&site=999&stream=restricted');
  await expect(page.getByText('The linked filters are unavailable for this site.', { exact: false })).toBeVisible();
  await expect(page.getByText('restricted', { exact: true })).toHaveCount(0);
});

test('hides cached site data after access is revoked', async ({ page }) => {
  await page.goto(path.replace('environment-workspace', 'environment-revoked'));
  await expect(page.getByRole('heading', { name: 'Temperature' })).toBeVisible();
  await page.getByRole('button', { name: 'Refresh readings' }).click();
  await expect(page.getByText('Environmental data is outside your access or the site is no longer available.')).toBeVisible();
  await expect(page.getByText('NORTH-1', { exact: false })).toHaveCount(0);
});

test('keeps a late history response out of the new site', async ({ page }) => {
  await page.goto(path.replace('environment-workspace', 'environment-late'));
  const history = page.getByRole('region', { name: 'Reading history' });
  await history.getByRole('button', { name: 'Next page' }).click();
  await expect(history.getByRole('status')).toContainText('Loading page 2');
  await page.getByRole('combobox', { name: 'Active site' }).selectOption('2');
  await expect(page.getByRole('heading', { name: 'No environmental readings recorded' })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('data-fixture-environment-aborted', 'true');
  await expect(page.locator('html')).toHaveAttribute('data-fixture-environment-late-response', 'true');
  await expect(history).toHaveCount(0);
  await expect(page.getByText('NORTH-1', { exact: false })).toHaveCount(0);
});

test('keeps cached history readable while the browser is offline', async ({ page, context }) => {
  await page.goto(path);
  const history = page.getByRole('region', { name: 'Reading history' });
  await expect(history.getByRole('cell', { name: '0 °C', exact: true })).toBeVisible();
  await context.setOffline(true);
  await expect(page.getByText('Browser offline.', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Refresh readings' })).toBeDisabled();
  await expect(history.getByRole('cell', { name: '0 °C', exact: true })).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText('Browser offline.', { exact: false })).toHaveCount(0);
});

for (const [width, theme] of [[320, 'light'], [768, 'dark'], [1440, 'light']] as const) {
  test(`fits ${width}px in ${theme} mode with keyboard inspection`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.addInitScript(value => localStorage.setItem('compallette.theme', value), theme);
    await page.goto(path);
    const method = page.getByText('Measurement and data quality', { exact: true });
    await method.press('Enter');
    await expect(page.getByText('Air temperature in degrees Celsius.')).toBeVisible();
    const table = page.getByRole('region', { name: 'Historical readings' });
    await table.focus();
    await expect(table).toBeFocused();
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.getByRole('heading', { name: 'Environmental monitoring' }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath('workspace.png') });
  });
}
