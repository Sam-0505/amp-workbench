import { expect, test, type APIRequestContext } from '@playwright/test';

async function tracedRun(request: APIRequestContext) {
  const runs = await (await request.get('/api/experiments')).json();
  return runs.find((item: any) => item.trace_id && item.status === 'completed' && item.mode === 'preflight');
}

test('execution view explains a real trace and offers optional advanced inspection', async ({ page, request }, testInfo) => {
  const run = await tracedRun(request);
  test.skip(!run, 'Run workbench/telemetry_smoke.py first; no model calls required.');
  const response = await request.get(`/api/experiments/${run.id}/infrastructure`);
  expect(response.ok()).toBe(true);
  const trace = await response.json();
  expect(trace.state).toBe('ready');
  expect(trace.span_count).toBeGreaterThanOrEqual(7);
  await page.goto(`/?run=${run.id}`);
  await page.getByRole('button', { name: 'View execution', exact: true }).click();
  await expect(page.getByRole('tab', { name: 'Execution', exact: true })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: 'Execution trace', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: /Wait in queue/ }).first()).toBeVisible();
  await page.getByRole('button', { name: /Run AMP/ }).first().click();
  await expect(page.getByRole('link', { name: 'Open in Jaeger' })).toHaveAttribute('href', `http://localhost:16686/trace/${run.trace_id}`);
  await expect(page.getByText('Worker ready', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('execution-desktop.png'), fullPage: true });
});

test('execution stays readable on a narrow screen and preserves its deep link', async ({ page, request }, testInfo) => {
  const run = await tracedRun(request);
  test.skip(!run, 'Requires a recorded preflight trace.');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/?run=${run.id}&view=execution`);
  await expect(page.getByRole('tab', { name: 'Execution', exact: true })).toHaveAttribute('aria-selected', 'true');
  const stage = page.getByRole('button', { name: /Run AMP/ }).first();
  await expect(stage).toBeVisible();
  await stage.click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
  expect((await stage.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await page.getByRole('heading', { name: 'Execution trace', exact: true }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('execution-mobile.png'), fullPage: true });
  await page.reload();
  await expect(page.getByRole('tab', { name: 'Execution', exact: true })).toHaveAttribute('aria-selected', 'true');
});

test('trace loading failures stay distinct from unavailable data and can be retried', async ({ page, request }) => {
  const run = await tracedRun(request);
  test.skip(!run, 'Requires a recorded preflight trace.');
  const trace = await (await request.get(`/api/experiments/${run.id}/infrastructure`)).json();
  let attempts = 0;
  await page.route(`**/api/experiments/${run.id}/infrastructure`, route => route.fulfill(++attempts === 1
    ? { status: 503, json: { detail: 'Trace service temporarily unavailable' } }
    : { json: trace }));
  await page.goto(`/?run=${run.id}&view=execution`);
  await expect(page.getByRole('alert')).toContainText('Trace service temporarily unavailable');
  await page.getByRole('button', { name: /Retry/ }).click();
  await expect(page.getByRole('button', { name: /Run AMP/ }).first()).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
});

test('historical evaluations explain missing infrastructure traces without inventing timings', async ({ page, request }) => {
  const runs = await (await request.get('/api/experiments')).json();
  const run = runs.find((item: any) => item.origin === 'imported' && !item.trace_id);
  test.skip(!run, 'Requires an imported evaluation.');
  await page.goto(`/?run=${run.id}&view=execution`);
  await expect(page.getByRole('heading', { name: 'Execution trace', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: /Run AMP/ })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Open in Jaeger' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'No infrastructure trace recorded', exact: true })).toBeVisible();
});
