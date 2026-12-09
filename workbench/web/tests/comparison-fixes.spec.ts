import { expect, test, type Page } from '@playwright/test';

type Run = { id: string; name: string; mode: string; status: string; report: unknown };

async function openComparison(page: Page, runs: Run[]) {
  await page.goto('/');
  await page.getByRole('button', { name: 'Compare runs', exact: true }).click();
  await page.getByRole('combobox', { name: 'Baseline', exact: true }).selectOption(runs[0].id);
  await page.getByRole('combobox', { name: 'Candidate', exact: true }).selectOption(runs[1].id);
}

function result(decision: string) {
  return { decision, reasons: [], checks: [], scope: 'Intercepted UI regression fixture; no model execution.' };
}

async function settleUI(page: Page) {
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
}

test('a late comparison cannot overwrite the result for edited thresholds', async ({ page, request }) => {
  const runs: Run[] = (await (await request.get('/api/experiments')).json())
    .filter((run: Run) => run.mode === 'evaluation' && run.status === 'completed' && run.report);
  test.skip(runs.length < 2, 'Two recorded evaluations are needed for selector fixtures.');
  let releaseFirst!: () => void;
  let firstArrived!: () => void;
  let firstFinished!: () => void;
  const arrived = new Promise<void>(resolve => { firstArrived = resolve; });
  const finished = new Promise<void>(resolve => { firstFinished = resolve; });
  let calls = 0;
  await page.route('**/api/comparisons', async route => {
    calls += 1;
    const body = route.request().postDataJSON();
    if (calls === 1) {
      expect(body.max_token_increase).toBe(0.25);
      firstArrived();
      await new Promise<void>(resolve => { releaseFirst = resolve; });
      try { await route.fulfill({ json: result('pass') }); } finally { firstFinished(); }
    } else {
      expect(body.max_token_increase).toBe(0);
      await route.fulfill({ json: result('fail') });
    }
  });
  await openComparison(page, runs);
  await page.getByRole('button', { name: 'Compare evaluations', exact: true }).click();
  await arrived;
  await page.getByLabel('Allowed token increase (%)', { exact: true }).fill('0');
  await expect(page.getByRole('button', { name: 'Compare evaluations', exact: true })).toBeEnabled();
  await page.getByRole('button', { name: 'Compare evaluations', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Acceptance checks failed', exact: true })).toBeVisible();
  releaseFirst();
  await finished;
  await settleUI(page);
  await expect(page.getByRole('heading', { name: 'Acceptance checks passed', exact: true })).not.toBeVisible();
  await expect(page.getByRole('heading', { name: 'Acceptance checks failed', exact: true })).toBeVisible();
});

test('changing the candidate invalidates a pending comparison and clears an identical selection', async ({ page, request }) => {
  const runs: Run[] = (await (await request.get('/api/experiments')).json())
    .filter((run: Run) => run.mode === 'evaluation' && run.status === 'completed' && run.report);
  test.skip(runs.length < 3, 'Three recorded evaluations are needed for selector fixtures.');
  let release!: () => void;
  let arrived!: () => void;
  let completed!: () => void;
  const started = new Promise<void>(resolve => { arrived = resolve; });
  const finished = new Promise<void>(resolve => { completed = resolve; });
  await page.route('**/api/comparisons', async route => {
    arrived();
    await new Promise<void>(resolve => { release = resolve; });
    try { await route.fulfill({ json: result('pass') }); } finally { completed(); }
  });
  await openComparison(page, runs);
  await page.getByRole('button', { name: 'Compare evaluations', exact: true }).click();
  await started;
  await page.getByRole('combobox', { name: 'Candidate', exact: true }).selectOption(runs[2].id);
  release();
  await finished;
  await settleUI(page);
  await expect(page.getByRole('heading', { name: 'Acceptance checks passed', exact: true })).not.toBeVisible();
  await expect(page.getByRole('button', { name: 'Compare evaluations', exact: true })).toBeEnabled();
  await page.getByRole('combobox', { name: 'Baseline', exact: true }).selectOption(runs[2].id);
  await expect(page.getByRole('combobox', { name: 'Candidate', exact: true })).toHaveValue('');
  await expect(page.getByRole('button', { name: 'Compare evaluations', exact: true })).toBeDisabled();
});

test('navigating away prevents a late comparison failure from leaking into another page', async ({ page, request }) => {
  const runs: Run[] = (await (await request.get('/api/experiments')).json())
    .filter((run: Run) => run.mode === 'evaluation' && run.status === 'completed' && run.report);
  test.skip(runs.length < 2, 'Two recorded evaluations are needed for selector fixtures.');
  let release!: () => void;
  let arrived!: () => void;
  let completed!: () => void;
  const started = new Promise<void>(resolve => { arrived = resolve; });
  const finished = new Promise<void>(resolve => { completed = resolve; });
  await page.route('**/api/comparisons', async route => {
    arrived();
    await new Promise<void>(resolve => { release = resolve; });
    try { await route.fulfill({ status: 500, json: { detail: 'Stale comparison error' } }); } finally { completed(); }
  });
  await openComparison(page, runs);
  await page.getByRole('button', { name: 'Compare evaluations', exact: true }).click();
  await started;
  await page.getByRole('button', { name: 'Configurations', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Configurations', exact: true })).toBeVisible();
  release();
  await finished;
  await settleUI(page);
  await expect(page.getByText('Stale comparison error', { exact: true })).not.toBeVisible();
});
