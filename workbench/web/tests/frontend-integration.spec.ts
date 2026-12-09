import { expect, test } from '@playwright/test';

test('action errors survive successful polling and clear after a successful retry', async ({ page, request }) => {
  const runs = await (await request.get('/api/experiments')).json();
  const choices = runs.filter((run: any) => run.status === 'completed' && run.mode === 'evaluation' && run.report);
  test.skip(choices.length < 2, 'Needs two existing recorded evaluations.');
  let attempts = 0;
  await page.route('**/api/comparisons', route => route.fulfill({
    status: ++attempts === 1 ? 500 : 200,
    json: attempts === 1 ? { detail: 'Comparison service test failure' } : { decision: 'pass', reasons: [], checks: [] },
  }));
  await page.goto('/');
  await page.getByRole('button', { name: 'Compare runs', exact: true }).click();
  await page.getByRole('combobox', { name: 'Baseline', exact: true }).selectOption(choices[0].id);
  await page.getByRole('combobox', { name: 'Candidate', exact: true }).selectOption(choices[1].id);
  await page.getByRole('button', { name: 'Compare evaluations', exact: true }).click();
  await expect(page.locator('.action-error')).toContainText('Comparison service test failure');
  await page.waitForResponse(response => response.url().endsWith('/api/health') && response.ok());
  await page.waitForResponse(response => response.url().endsWith('/api/health') && response.ok());
  await expect(page.locator('.action-error')).toBeVisible();
  await page.getByRole('button', { name: 'Compare evaluations', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Acceptance checks passed' })).toBeVisible();
  await expect(page.locator('.action-error')).toHaveCount(0);
});

test('older deep links, pagination, global totals and comparison selectors work beyond 100 runs', async ({ page, request }) => {
  const existing = await (await request.get('/api/experiments')).json();
  const old = existing.find((run: any) => run.origin === 'imported' && run.report);
  test.skip(!old, 'Needs an existing evaluation for read-only deep-link testing.');
  const newer = Array.from({ length: 104 }, (_, index) => ({ ...old, id: `synthetic-history-${index}`, name: `Newer history ${index}`, created_at: old.created_at + 1000 - index }));
  const history = [...newer, old];
  let individualFetched = false;
  page.on('request', request => { if (new URL(request.url()).pathname === `/api/experiments/${old.id}`) individualFetched = true; });
  await page.route(/\/api\/experiments(?:\?.*)?$/, route => {
    const url = new URL(route.request().url());
    const offset = Number(url.searchParams.get('offset') ?? 0);
    return route.fulfill({ json: history.slice(offset, offset + 100) });
  });
  await page.route('**/api/experiments/stats', route => route.fulfill({ json: {
    total: 105, imported: 105, queued: 0, running: 0, cancelling: 0, scored_episodes: 730, model_requests: 1212,
  } }));
  await page.goto(`/?run=${old.id}`);
  await expect(page.getByRole('region', { name: 'Experiment details' }).getByRole('heading', { name: old.name, exact: true })).toBeVisible();
  expect(individualFetched).toBe(true);
  await expect(page.locator('.stats-grid .stat').filter({ hasText: 'Scored episodes' }).locator('strong')).toHaveText('730');
  await expect(page.locator('.history-scope')).toContainText('100 of 105');
  await page.getByRole('button', { name: 'Load older experiments', exact: true }).click();
  await expect(page.locator('.history-scope')).toContainText('105 of 105');
  await page.getByRole('button', { name: 'Compare runs', exact: true }).click();
  await expect(page.getByRole('combobox', { name: 'Baseline', exact: true }).locator(`option[value="${old.id}"]`)).toHaveCount(1);
});

test('artifact loading, failure, retry and loaded states are distinct', async ({ page, request }) => {
  const runs = await (await request.get('/api/experiments')).json();
  const run = runs.find((run: any) => run.origin === 'imported' && run.report);
  test.skip(!run, 'Needs an existing imported evaluation.');
  const files = await (await request.get(`/api/experiments/${run.id}/artifacts`)).json();
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  let attempts = 0;
  await page.route(`**/api/experiments/${run.id}/artifacts`, async route => {
    if (++attempts === 1) {
      await held;
      await route.fulfill({ status: 503, json: { detail: 'Artifact service temporarily unavailable' } });
    } else await route.fulfill({ json: files });
  });
  try {
    await page.goto(`/?run=${run.id}`);
    await page.getByRole('tab', { name: 'Artifacts', exact: true }).click();
    await expect(page.getByText('Loading artifacts…', { exact: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'No artifacts yet' })).toHaveCount(0);
    await expect(page.getByText(/No video was recorded/)).toHaveCount(0);
    release();
    await expect(page.getByRole('alert')).toContainText('Artifact service temporarily unavailable');
    await page.getByRole('button', { name: 'Retry artifacts', exact: true }).click();
    await expect(page.locator('.artifact-list a').first()).toBeVisible();
    await expect(page.getByText('Loading artifacts…', { exact: true })).toHaveCount(0);
  } finally { release(); }
});

test('choosing a run on mobile moves focus and scrolls to its details', async ({ page, request }) => {
  const runs = await (await request.get('/api/experiments')).json();
  const run = runs.find((run: any) => run.origin === 'imported' && run.report);
  test.skip(!run, 'Needs an existing imported evaluation.');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/?run=${run.id}`);
  await page.getByRole('textbox', { name: 'Search experiments' }).fill(run.name);
  await page.locator('.run-card').filter({ has: page.getByRole('heading', { name: run.name, exact: true }) }).click();
  const panel = page.getByRole('region', { name: 'Experiment details' });
  await expect(panel).toBeFocused();
  await expect.poll(() => panel.evaluate(element => Math.round(element.getBoundingClientRect().top))).toBeLessThan(100);
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
});
