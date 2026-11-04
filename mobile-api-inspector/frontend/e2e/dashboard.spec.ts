import http from 'node:http';
import { AddressInfo } from 'node:net';
import { expect, test } from '@playwright/test';

// Requires the backend on 127.0.0.1:8000 (run.cmd). Traffic here is synthetic: a local Node server
// reached through the real mitmproxy listener. It is not iPhone traffic.
const API = 'http://127.0.0.1:8000';

test('every page renders without client errors', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  await expect(page).toHaveTitle('Mobile Application Inspector');
  for (const name of ['Dashboard', 'Live Traffic', 'API Catalog', 'Validation Rules', 'Findings', 'Sessions', 'Reports',
    'Device Setup', 'Proxy Settings', 'Help & Diagnostics']) {
    await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name }).click();
    await expect(page.getByRole('heading', { level: 1 }).or(page.getByText('No session selected')).first()).toBeAttached();
  }
  await page.getByRole('button', { name: /toggle light\/dark theme/i }).click();
  expect(errors).toEqual([]);
});

test('real proxy capture flows into inspector, validation, findings and reports', async ({ page, request }) => {
  test.setTimeout(90_000);
  const upstream = http.createServer((_, response) => {
    const body = JSON.stringify({ id: 5, status: 'BROKEN', email: 'person@example.test' });
    response.writeHead(200, { 'Content-Type': 'application/json' });
    response.end(body);
  });
  await new Promise<void>((resolve) => upstream.listen(0, '127.0.0.1', resolve));
  const upstreamPort = (upstream.address() as AddressInfo).port;

  const network = await (await request.get(`${API}/api/v1/network`)).json() as { addresses: string[] };
  test.skip(network.addresses.length === 0, 'No private LAN address available for the proxy listener.');
  const session = await (await request.post(`${API}/api/v1/sessions`, { data: { name: `e2e ${Date.now()}`, platform: 'ios' } })).json() as { id: number; name: string };
  const ruleSet = `e2e-${Date.now()}`;
  const rule = await (await request.post(`${API}/api/v1/rules`, { data: {
    name: 'Item status must be OK', rule_set: ruleSet, url_pattern: '/api/items/*', assertion_type: 'json_path_in',
    json_path: '$.status', expected: ['OK'], severity: 'high',
  } })).json() as { id: number };

  try {
    await page.goto('/#/proxy');
    await page.getByLabel('Active session').selectOption(String(session.id));
    const ack = page.getByRole('checkbox', { name: /authorized to inspect/i });
    if (await ack.isVisible()) await ack.check();
    await page.getByRole('button', { name: 'Start proxy' }).click();
    await expect(page.locator('.proxy-controls .badge')).toHaveText(/running/i, { timeout: 20_000 });

    const proxyHost = network.addresses[0];
    const status = await new Promise<number>((resolve, reject) => {
      const outgoing = http.request({
        host: proxyHost, port: 8080, method: 'GET',
        path: `http://127.0.0.1:${upstreamPort}/api/items/5?token=e2e-secret-canary&view=full`,
        headers: { Host: `127.0.0.1:${upstreamPort}`, Authorization: 'Bearer e2e-auth-canary' },
      }, (response) => { response.resume(); response.on('end', () => resolve(response.statusCode ?? 0)); });
      outgoing.on('error', reject);
      outgoing.end();
    });
    expect(status).toBe(200);

    await page.goto('/#/traffic');
    const row = page.getByRole('option').filter({ hasText: '/api/items/5' });
    await expect(row).toBeVisible({ timeout: 15_000 });
    await row.click();
    await page.getByRole('tab', { name: 'Response Body' }).click();
    await expect(page.getByRole('tabpanel')).toContainText('BROKEN');
    await expect(page.getByRole('tabpanel')).toContainText('[REDACTED]');
    await page.getByRole('tab', { name: 'Query Parameters' }).click();
    await expect(page.getByRole('tabpanel')).toContainText('view');
    await expect(page.locator('body')).not.toContainText('e2e-secret-canary');
    await expect(page.locator('body')).not.toContainText('e2e-auth-canary');
    await expect(page.locator('body')).not.toContainText('person@example.test');

    await page.goto('/#/rules');
    await page.getByLabel('Rule set').selectOption(ruleSet);
    await page.getByRole('button', { name: /Run on session/ }).click();
    await expect(page.getByRole('status').filter({ hasText: 'FAIL 1' })).toBeVisible();

    await page.goto('/#/findings');
    await expect(page.getByRole('cell', { name: '"BROKEN"' }).first()).toBeVisible();

    await page.goto('/#/reports');
    await page.getByRole('button', { name: 'Generate' }).click();
    await expect(page.getByRole('cell', { name: new RegExp(`session-${session.id}-.*\\.xlsx`) })).toBeVisible();
  } finally {
    await request.post(`${API}/api/v1/proxy/stop`);
    await request.delete(`${API}/api/v1/rules/${rule.id}`);
    upstream.close();
  }
});
