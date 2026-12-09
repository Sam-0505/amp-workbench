import { expect, test } from '@playwright/test';

test('inspect an imported evaluation, its observations, and its agent trace', async ({ page, request }) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  const runs = await (await request.get('/api/experiments')).json();
  const imported = runs.find((run: { origin: string; report: unknown }) => run.origin === 'imported' && run.report);
  test.skip(!imported, 'Import an existing AMP evaluation before running this browser test.');
  await page.goto(`/?run=${imported.id}`);
  await expect(page.getByRole('heading', { name: 'Experiments', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: imported.name, exact: true }).last()).toBeVisible();
  await expect(page.getByText('Physical task success', { exact: true })).toBeVisible();
  await expect(page.getByText('Reported tokens', { exact: true })).toBeVisible();
  await page.screenshot({ path: 'test-results/workbench-desktop.png', fullPage: true });
  await page.getByRole('tab', { name: /Episodes/ }).click();
  await expect(page.getByRole('heading', { name: 'Robot observations', exact: true })).toBeVisible();
  const observations = page.getByRole('img');
  if (await observations.count()) {
    await expect(observations.first()).toBeVisible();
    await expect.poll(() => observations.first().evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  }
  await page.getByRole('button', { name: 'Load first 40 events' }).click();
  await expect(page.locator('.trace-list details').first()).toBeVisible();
  await page.locator('.trace-list details').first().locator('summary').click();
  await expect(page.locator('.trace-list pre').first()).toBeVisible();
  await page.getByRole('tab', { name: 'Artifacts', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Run artifacts' })).toBeVisible();
  await expect(page.locator('.artifact-list a').first()).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('tab', { name: 'Overview', exact: true }).click();
  await page.screenshot({ path: 'test-results/workbench-mobile.png', fullPage: true });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(overflow).toBe(false);
  expect(errors).toEqual([]);
});

test('save a configuration and complete a preflight without model calls', async ({ page }) => {
  test.setTimeout(240_000);
  const label = `UI preflight ${Date.now()}`;
  await page.goto('/');
  await page.getByRole('button', { name: 'Configurations', exact: true }).click();
  await page.getByRole('button', { name: 'New configuration', exact: true }).click();
  const configuration = page.getByRole('dialog');
  await configuration.getByLabel('Configuration name').fill(label);
  await configuration.getByRole('combobox', { name: 'Model', exact: true }).selectOption('tamu-strong');
  await configuration.getByRole('combobox', { name: 'Architecture preset', exact: true }).selectOption('assistive_full');
  const saved = page.waitForResponse(response => response.url().endsWith('/api/configurations') && response.request().method() === 'POST', { timeout: 60_000 });
  await configuration.getByRole('button', { name: 'Save configuration' }).click();
  expect((await saved).status()).toBe(201);
  await expect(configuration).not.toBeVisible();
  await page.getByRole('button', { name: 'Experiments', exact: false }).first().click();
  await page.getByRole('button', { name: 'New experiment', exact: true }).click();
  const experiment = page.getByRole('dialog');
  await experiment.getByLabel('Experiment name').fill(label);
  const options = await experiment.getByRole('combobox', { name: 'Configuration', exact: true }).locator('option').allTextContents();
  const matching = options.find(option => option.includes(label));
  expect(matching).toBeTruthy();
  await experiment.getByRole('combobox', { name: 'Configuration', exact: true }).selectOption({ label: matching! });
  await experiment.getByRole('checkbox', { name: 'Stack', exact: true }).check();
  await expect(experiment.getByRole('radio', { name: /Preflight/ })).toBeChecked();
  await experiment.getByRole('button', { name: 'Queue preflight' }).click();
  await expect(experiment).not.toBeVisible();
  await expect(page.getByRole('heading', { name: label, exact: true }).last()).toBeVisible();
  await expect(page.getByText('Preflight passed. No simulator or model was executed.', { exact: true }).first()).toBeVisible({ timeout: 180_000 });
  await expect(page.getByRole('heading', { name: 'Configuration validation only' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'View execution', exact: true })).toBeVisible();
  await expect(page.getByText('Physical task success', { exact: true })).not.toBeVisible();
});

test('compare two recorded evaluations using the acceptance form', async ({ page, request }) => {
  const runs = await (await request.get('/api/experiments')).json();
  const evaluations = runs.filter((run: { mode: string; status: string; report: unknown }) => run.mode === 'evaluation' && run.status === 'completed' && run.report);
  test.skip(evaluations.length < 2, 'Two completed evaluations are required.');
  const baseline = evaluations[0];
  const candidate = evaluations.find((run: { id: string; report: { episodes: { task: string; episode: number }[] } }) => run.id !== baseline.id && JSON.stringify(run.report.episodes.map(e => [e.task, e.episode])) === JSON.stringify(baseline.report.episodes.map((e: { task: string; episode: number }) => [e.task, e.episode]))) ?? evaluations[1];
  await page.goto('/');
  await page.getByRole('button', { name: 'Compare runs', exact: true }).click();
  await page.getByRole('combobox', { name: 'Baseline', exact: true }).selectOption(baseline.id);
  await page.getByRole('combobox', { name: 'Candidate', exact: true }).selectOption(candidate.id);
  await page.getByRole('button', { name: 'Compare evaluations', exact: true }).click();
  await expect(page.getByText('COMPARISON RESULT', { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: /Acceptance checks (passed|failed)|Comparison blocked/ })).toBeVisible();
  const coverageMatches = JSON.stringify(baseline.report.episodes.map((e: { task: string; episode: number }) => [e.task, e.episode])) === JSON.stringify(candidate.report.episodes.map((e: { task: string; episode: number }) => [e.task, e.episode]));
  if (coverageMatches) {
    await expect(page.getByRole('heading', { name: 'Detailed metrics', exact: true })).toBeVisible();
    const metrics = page.getByRole('table', { name: 'Detailed metrics comparison' });
    await expect(metrics.getByText('Agent execution time', { exact: true })).toBeVisible();
    await expect(metrics.getByText('Tool errors', { exact: true })).toBeVisible();
    const requests = metrics.getByRole('row').filter({ hasText: 'Model requests' });
    await expect(requests.getByRole('cell').nth(1)).toHaveText(String(baseline.report.summary.model_requests));
    await expect(requests.getByRole('cell').nth(2)).toHaveText(String(candidate.report.summary.model_requests));
    await expect(page.getByText(/Recorded model:/)).toHaveCount(2);
  }
  await page.screenshot({ path: 'test-results/workbench-comparison.png', fullPage: true });
});
