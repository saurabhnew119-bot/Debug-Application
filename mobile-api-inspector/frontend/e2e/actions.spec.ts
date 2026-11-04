import http from 'node:http';
import { AddressInfo } from 'node:net';
import { expect, test } from '@playwright/test';

// Synthetic "iOS" and "Android" clients (real User-Agent strings) sent from this PC through the real proxy.
// This exercises the same capture path as a phone; it is not traffic from a physical device.
const API = 'http://127.0.0.1:8000';
const PROXY_PORT = 8091;
const IOS_APP = 'ShopApp/5.1.2 CFNetwork/1494.0.7 Darwin/23.4.0';
const ANDROID_APP = 'okhttp/4.12.0';

test('record an action across iOS + Android clients, then End session wipes it', async ({ page, request }) => {
  test.setTimeout(90_000);
  const upstream = http.createServer((incoming, response) => {
    incoming.resume();
    response.writeHead(200, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify({ path: incoming.url, ok: true }));
  });
  await new Promise<void>((resolve) => upstream.listen(0, '127.0.0.1', resolve));
  const upstreamPort = (upstream.address() as AddressInfo).port;
  const network = await (await request.get(`${API}/api/v1/network`)).json() as { addresses: string[] };
  test.skip(network.addresses.length === 0, 'No private LAN address available for the proxy listener.');
  const proxyHost = network.addresses[0];

  const send = (agent: string, path: string) => new Promise<number>((resolve, reject) => {
    const outgoing = http.request({
      host: proxyHost, port: PROXY_PORT, method: 'GET', path: `http://127.0.0.1:${upstreamPort}${path}`,
      headers: { Host: `127.0.0.1:${upstreamPort}`, 'User-Agent': agent },
    }, (response) => { response.resume(); response.on('end', () => resolve(response.statusCode ?? 0)); });
    outgoing.on('error', reject);
    outgoing.end();
  });

  const session = await (await request.post(`${API}/api/v1/sessions`, { data: { name: `actions ${Date.now()}`, platform: 'both' } })).json() as { id: number };
  const started = await request.post(`${API}/api/v1/proxy/start`, { data: { session_id: session.id, host: proxyHost, port: PROXY_PORT } });
  expect(started.ok()).toBeTruthy();
  try {
    await page.goto('/#/traffic');
    await page.getByLabel('Active session').selectOption(String(session.id));
    await page.getByLabel('Action name').fill('Checkout');
    await page.getByRole('button', { name: '● Start action' }).click();
    await expect(page.getByRole('region', { name: 'Action recording' })).toContainText('Recording Checkout');

    expect(await send(IOS_APP, '/checkout/ios')).toBe(200);
    expect(await send(ANDROID_APP, '/checkout/android')).toBe(200);
    await expect(page.getByRole('region', { name: 'Action recording' })).toContainText('2 requests', { timeout: 15_000 });
    await page.getByRole('button', { name: 'Stop action' }).click();
    expect(await send(IOS_APP, '/after-action')).toBe(200);

    // Stopping filters the list to the action: only its two requests, not the later one.
    const list = page.getByRole('listbox', { name: 'Captured requests' });
    await expect(list.getByRole('option')).toHaveCount(2);
    await expect(list).not.toContainText('/after-action');
    await expect(page.getByLabel('App', { exact: true })).toContainText('ShopApp (iOS app)');
    await expect(page.getByLabel('App', { exact: true })).toContainText('Android app (okhttp)');

    await list.getByRole('option').filter({ hasText: '/checkout/android' }).click();
    const overview = page.getByRole('region', { name: 'Selected request overview' });
    await expect(overview).toContainText('Android app (okhttp) · Android');
    await expect(overview).toContainText('Checkout');

    await page.getByLabel('Action', { exact: true }).selectOption('');
    await expect(list.getByRole('option')).toHaveCount(3);

    // End session: export first, then wipe the session's data and logs.
    await page.getByRole('button', { name: 'End session' }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toContainText('permanently delete');
    await dialog.getByRole('button', { name: 'End session and delete data' }).click();
    await expect(page.getByRole('status').filter({ hasText: 'Session ended: 3 captured request(s) deleted, proxy stopped' })).toBeVisible({ timeout: 20_000 });
    expect((await request.get(`${API}/api/v1/sessions/${session.id}`)).status()).toBe(404);
    const flows = await (await request.get(`${API}/api/v1/flows?session_id=${session.id}`)).json() as { total: number };
    expect(flows.total).toBe(0);
    expect(((await (await request.get(`${API}/api/v1/proxy/status`)).json()) as { running: boolean }).running).toBe(false);
  } finally {
    await request.post(`${API}/api/v1/proxy/stop`);
    upstream.close();
  }
});
