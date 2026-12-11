import { test, expect } from '@playwright/test';
import { createHash, createHmac, randomBytes, randomInt, timingSafeEqual } from 'node:crypto';
import { readFile, realpath, lstat, writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { POLL_TRACKING_MS } from '../../src/platform/queryKeys';

const origin = 'https://localhost:16443';
const root = fileURLToPath(new URL('../../../../', import.meta.url));
const artifactRoot = path.join(root, 'build/goal-f/live-browser');
const limitMs = 10_000;

type Fixture = {
  installation_id: string;
  site_id: number;
  accounts: { OPERATIONS: { username: string; password: string } };
  gateway: { node_id: string; credential: string; site_id: number };
  wearable: { node_id: string; hardware_id: string; site_id: number };
};

class LabFailure extends Error {
  constructor(readonly code: string) { super(code); }
}
function check(condition: unknown, code: string): asserts condition {
  if (!condition) throw new LabFailure(code);
}
async function guarded<T>(code: string, operation: () => Promise<T>): Promise<T> {
  try { return await operation(); } catch { throw new LabFailure(code); }
}
async function privateJson(filename: string): Promise<any> {
  return guarded('F3_PRIVATE_INPUT_INVALID', async () => {
    check(!(await lstat(filename)).isSymbolicLink(), 'F3_LINKED_PRIVATE_INPUT');
    return JSON.parse((await readFile(filename, 'utf8')).replace(/^\uFEFF/, ''));
  });
}
const digest = (value: string | Buffer) => createHash('sha256').update(value).digest('hex');
const elapsed = (start: bigint) => Number(process.hrtime.bigint() - start) / 1_000_000;

test('signed persisted lab incident reaches the foreground operator UI within ten seconds', async ({ page, context }, info) => {
  const report: Record<string, any> = {
    format: 1, goal: 'F3', status: 'FAIL', recorded_utc: new Date().toISOString(),
    origin, operator_role: 'OPERATIONS', transport: 'real HTTPS POST /api/v1/events',
    polling_ms: POLL_TRACKING_MS, maximum_post_start_to_visible_ms: limitMs,
    api_interception: false, clock_mocking: false, hardware_clock_verified: false,
    capture_time_scope: 'Synthetic Date.now() SIGNED_SYNC metadata; no hardware clock or synchronization claim.',
    tls: { self_signed_localhost_exception: true, installation_trust_verified: false },
    privacy: { trace: false, video: false, automatic_screenshots: false, credentials_frames_raw_responses_logged: false },
    timing_scope: 'Monotonic POST-start to confirmed rendered incident; conservative commit-to-visible upper bound because commit occurs after POST start.',
  };
  let key: Buffer | undefined;
  let privateOutputReady = false;
  try {
    check(info.config.configFile?.endsWith('playwright.goal-f.config.ts'), 'F3_DEDICATED_CONFIG_REQUIRED');
    check(info.project.use.baseURL === origin && info.project.use.ignoreHTTPSErrors === true, 'F3_LOCALHOST_CONFIG_REQUIRED');
    check(info.project.use.trace === 'off' && info.project.use.video === 'off'
      && info.project.use.screenshot === 'off', 'F3_PRIVATE_CAPTURE_SETTINGS_REQUIRED');
    check(!process.env.PWDEBUG && !/(?:pw:|playwright)/i.test(process.env.DEBUG || ''), 'F3_DEBUG_LOGGING_REFUSED');
    check(info.config.reporter.every(([name]) => name === 'line'), 'F3_BOUNDED_REPORTER_REQUIRED');
    check(POLL_TRACKING_MS === 5000 && info.retry === 0 && info.repeatEachIndex === 0, 'F3_SINGLE_REAL_POLL_RUN_REQUIRED');
    check(path.relative(artifactRoot, info.outputDir).split(path.sep)[0] !== '..'
      && !path.isAbsolute(path.relative(artifactRoot, info.outputDir)), 'F3_PRIVATE_OUTPUT_REQUIRED');
    await mkdir(info.outputDir, { recursive: true, mode: 0o700 });
    privateOutputReady = true;
    report.source_sha256 = {};
    for (const name of ['frontend/react/playwright.goal-f.config.ts', 'frontend/react/tests/pilot/goal-f-live.live.ts',
      'frontend/react/src/pages/AlertsPage.tsx', 'frontend/react/src/platform/queryKeys.ts',
      'frontend/react/src/components/AuthGate.tsx']) {
      report.source_sha256[name] = digest(await readFile(path.join(root, name)));
    }

    const supplied = process.env.COMPALLETTE_GOAL_F_FIXTURE;
    check(supplied, 'F3_PRIVATE_FIXTURE_ENV_REQUIRED');
    const expectedPrivate = await realpath(path.join(root, 'build/goal-f/recovery/restored-private'));
    const fixturePath = path.resolve(supplied);
    check(path.basename(fixturePath) === 'fixture.json'
      && await realpath(path.dirname(fixturePath)) === expectedPrivate, 'F3_RESTORED_PRIVATE_FIXTURE_REQUIRED');
    const fixture: Fixture = await privateJson(fixturePath);
    check(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(fixture.installation_id)
      && Number.isSafeInteger(fixture.site_id) && fixture.site_id > 0, 'F3_FIXTURE_CONTEXT_INVALID');
    const operator = fixture.accounts?.OPERATIONS;
    check(operator && typeof operator.username === 'string' && operator.username.length > 0
      && typeof operator.password === 'string' && operator.password.length > 0, 'F3_OPERATIONS_ACCOUNT_REQUIRED');
    check(fixture.gateway?.site_id === fixture.site_id && fixture.wearable?.site_id === fixture.site_id
      && /^[A-Za-z0-9_-]{1,32}$/.test(fixture.gateway.node_id)
      && /^[A-Za-z0-9_-]{1,32}$/.test(fixture.wearable.node_id)
      && /^[A-Za-z0-9_-]{1,32}$/.test(fixture.wearable.hardware_id)
      && typeof fixture.gateway.credential === 'string' && fixture.gateway.credential.length > 0,
    'F3_DEVICE_GATEWAY_CONTEXT_INVALID');
    const enrollmentRoot = path.join(expectedPrivate, 'enrollment');
    check(await realpath(enrollmentRoot) === enrollmentRoot, 'F3_ENROLLMENT_DIRECTORY_ESCAPE');
    const enrollment = await privateJson(path.join(enrollmentRoot, fixture.wearable.hardware_id + '.json'));
    check(enrollment.installation_id === fixture.installation_id && enrollment.site_id === fixture.site_id
      && enrollment.hardware_id === fixture.wearable.hardware_id && /^[0-9a-f]{64}$/i.test(enrollment.key),
    'F3_ENROLLMENT_CONTEXT_INVALID');
    key = Buffer.from(enrollment.key, 'hex');
    report.context = { installation_id: fixture.installation_id, site_id: fixture.site_id,
      node_id: fixture.wearable.node_id, hardware_id: fixture.wearable.hardware_id };

    await guarded('F3_LOGIN_PAGE_UNAVAILABLE', () => page.goto(origin + '/alerts'));
    await guarded('F3_LOGIN_FORM_UNAVAILABLE', () => page.getByRole('button', { name: 'Sign in', exact: true }).waitFor());
    check(new URL(page.url()).origin === origin, 'F3_UNEXPECTED_LOGIN_ORIGIN');
    const before = await context.cookies(origin);
    const csrf = before.find(cookie => cookie.name === 'csrftoken');
    check(csrf && csrf.secure && !csrf.httpOnly && csrf.value.length > 0, 'F3_SECURE_CSRF_COOKIE_REQUIRED');
    // Errors are replaced, with no nested cause/call log containing input values.
    await guarded('F3_UI_USERNAME_ENTRY_FAILED', () => page.getByLabel('Username', { exact: true }).fill(operator.username));
    await guarded('F3_UI_PASSWORD_ENTRY_FAILED', () => page.getByLabel('Password', { exact: true }).fill(operator.password));
    const login = page.waitForResponse(response => response.url() === origin + '/api/v1/auth/session'
      && response.request().method() === 'POST', { timeout: 15_000 });
    const [loginResponse] = await guarded('F3_UI_LOGIN_FAILED', () => Promise.all([
      login, page.getByRole('button', { name: 'Sign in', exact: true }).click(),
    ]));
    check(loginResponse.status() === 200, 'F3_UI_LOGIN_REJECTED');
    check((await loginResponse.request().headerValue('x-csrftoken')) === csrf.value, 'F3_LOGIN_CSRF_HEADER_REQUIRED');
    const site = page.getByRole('combobox', { name: 'Active site' });
    await guarded('F3_ACCESSIBLE_SITE_SELECTION_FAILED', () => site.selectOption(String(fixture.site_id)));
    await guarded('F3_SELECTED_SITE_MISMATCH', () => expect(site).toHaveValue(String(fixture.site_id)));
    await guarded('F3_INCIDENT_SCREEN_UNAVAILABLE', () => page.getByRole('heading', { name: 'Alerts & incidents', exact: true }).waitFor());
    await guarded('F3_INITIAL_INCIDENT_REFRESH_REQUIRED', () => page.getByText('Last successful incident refresh:').locator('time').waitFor());
    const cookies = await context.cookies(origin);
    check(cookies.some(cookie => cookie.name === 'sessionid' && cookie.secure && cookie.httpOnly && cookie.value.length > 0)
      && cookies.some(cookie => cookie.name === 'csrftoken' && cookie.secure && cookie.value.length > 0),
    'F3_AUTHENTICATED_SECURE_COOKIES_REQUIRED');
    report.login = { ui_form: true, csrf_cookie_secure: true, csrf_header_verified: true, session_cookie_secure_http_only: true };
    await page.bringToFront();
    await page.evaluate(() => {
      const state = { initiallyVisible: document.visibilityState === 'visible', everHidden: false };
      Object.assign(window, { __goalFVisibility: state });
      document.addEventListener('visibilitychange', () => { if (document.visibilityState !== 'visible') state.everHidden = true; });
    });
    check(await page.evaluate(() => document.visibilityState === 'visible'), 'F3_FOREGROUND_DOCUMENT_REQUIRED');
    const rows = page.getByRole('region', { name: 'Incident queue' }).getByRole('listitem').getByRole('button');
    const baselineCount = await rows.count();
    check(baselineCount < 100, 'F3_INCIDENT_LIST_ALREADY_CAPPED');
    const marker = 'F3-LIVE-LAB-' + randomBytes(8).toString('hex');
    const sequence = randomInt(200, 2_147_483_647);
    const body = { ver: 3, installation_id: fixture.installation_id, hardware_id: fixture.wearable.hardware_id,
      boot_nonce: randomBytes(16).toString('hex'), type: 'ALERT', seq: sequence,
      sender: fixture.wearable.node_id, role: 'WEARABLE', zone: 'UNASSIGNED', uptime: 1000,
      captured_at_ms: Date.now(), capture_uptime_ms: 1000, clock_quality: 'SIGNED_SYNC',
      payload: { severity: 'CRITICAL', code: 'PANIC_SOS', details: marker, val: 1 } };
    const signedBody = JSON.stringify(body);
    const frame = JSON.stringify({ ver: 3, hardware_id: fixture.wearable.hardware_id,
      signed_body: signedBody, mac: createHmac('sha256', key).update(signedBody, 'utf8').digest('hex') });
    check(Buffer.byteLength(frame, 'utf8') <= 2048, 'F3_FRAME_EXCEEDS_WIRE_LIMIT');
    const bodyDigest = digest(signedBody);
    const start = process.hrtime.bigint();
    const response = await guarded('F3_EVENT_POST_FAILED', () => context.request.post(origin + '/api/v1/events', {
      headers: { 'Content-Type': 'application/json', 'X-Gateway-ID': fixture.gateway.node_id,
        'X-API-Key': fixture.gateway.credential }, data: frame, timeout: 9_000, maxRedirects: 0,
    }));
    const postMs = elapsed(start);
    check(response.status() === 200, 'F3_EVENT_POST_REJECTED');
    const result = await guarded('F3_RECEIPT_JSON_INVALID', () => response.json());
    check(result.status === 'ok' && result.recorded === true && result.deduplicated === false
      && result.node_id === fixture.wearable.node_id && result.seq === sequence && result.event_type === 'ALERT'
      && result.installation_id === fixture.installation_id && result.body_digest === bodyDigest
      && Number.isSafeInteger(result.event_id) && result.event_id > 0
      && Number.isSafeInteger(result.alert_id) && result.alert_id > 0, 'F3_PERSISTED_NEW_INCIDENT_REQUIRED');
    const receipt = result.persistence_receipt;
    check(receipt?.hardware_id === fixture.wearable.hardware_id && typeof receipt.signed_body === 'string'
      && Buffer.byteLength(receipt.signed_body) <= 1536 && /^[0-9a-f]{64}$/i.test(receipt.mac), 'F3_SIGNED_RECEIPT_REQUIRED');
    const expectedMac = createHmac('sha256', key).update(receipt.signed_body, 'utf8').digest();
    check(timingSafeEqual(expectedMac, Buffer.from(receipt.mac, 'hex')), 'F3_RECEIPT_MAC_INVALID');
    const proof = await guarded('F3_RECEIPT_BODY_INVALID', async () => JSON.parse(receipt.signed_body));
    check(proof.kind === 'PERSISTENCE_RECEIPT' && proof.status === 'PERSISTED'
      && proof.installation_id === fixture.installation_id && proof.hardware_id === fixture.wearable.hardware_id
      && proof.sender === fixture.wearable.node_id && proof.event_type === 'ALERT'
      && proof.seq === sequence && proof.body_digest === bodyDigest, 'F3_RECEIPT_IDENTITY_MISMATCH');
    report.persistence = { recorded: true, signed_receipt_verified: true, event_id: result.event_id,
      alert_id: result.alert_id, sequence, wire_bytes: Buffer.byteLength(frame), post_response_ms: postMs };
    const remaining = () => { const value = limitMs - elapsed(start); check(value > 0, 'F3_VISIBILITY_DEADLINE_EXCEEDED'); return value; };
    // No reload, filter change, query invalidation, request interception or fake clock:
    // only the application's real five-second foreground polling can add this row.
    await guarded('F3_POLL_DID_NOT_RENDER_NEW_INCIDENT', () => expect(rows).toHaveCount(baselineCount + 1, { timeout: remaining() }));
    await guarded('F3_NEW_INCIDENT_ROW_NOT_VISIBLE', () => rows.first().waitFor({ state: 'visible', timeout: remaining() }));
    await guarded('F3_NEW_INCIDENT_SELECTION_FAILED', () => rows.first().click({ timeout: remaining() }));
    await guarded('F3_UNIQUE_INCIDENT_DETAILS_NOT_VISIBLE', () => page.locator('.incident-description').filter({ hasText: marker })
      .waitFor({ state: 'visible', timeout: remaining() }));
    check(new URL(page.url()).searchParams.get('alert') === String(result.alert_id), 'F3_RENDERED_INCIDENT_ID_MISMATCH');
    const visibleMs = elapsed(start);
    check(visibleMs <= limitMs, 'F3_VISIBILITY_DEADLINE_EXCEEDED');
    const visibility = await page.evaluate(() => ({
      ...(window as Window & { __goalFVisibility: { initiallyVisible: boolean; everHidden: boolean } }).__goalFVisibility,
      finallyVisible: document.visibilityState === 'visible',
    }));
    check(visibility.initiallyVisible && visibility.finallyVisible && !visibility.everHidden, 'F3_BACKGROUND_OBSERVATION_REFUSED');
    report.visibility = { ...visibility, post_start_to_confirmed_visible_ms: visibleMs,
      commit_to_visible_upper_bound_ms: visibleMs, marker, polling_changed_list_count: true };
    const screenshot = info.outputPath('operator-incidents.png');
    await guarded('F3_OPERATOR_SCREENSHOT_FAILED', () => page.locator('.incident-layout').screenshot({ path: screenshot }));
    report.artifacts = { screenshot: path.relative(artifactRoot, screenshot).split(path.sep).join('/'),
      screenshot_sha256: digest(await readFile(screenshot)) };
    report.status = 'PASS';
  } catch (error) {
    const code = error instanceof LabFailure ? error.code : 'F3_UNEXPECTED_FAILURE';
    report.failure_code = code;
    throw new LabFailure(code);
  } finally {
    key?.fill(0);
    // Deliberately no raw exception, request/response, cookie, password, key or frame.
    if (privateOutputReady) {
      const output = info.outputPath('timing.json');
      await writeFile(output, JSON.stringify(report, null, 2) + '\n', { flag: 'wx', mode: 0o600 });
    }
  }
});
