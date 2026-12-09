import { expect, test } from '@playwright/test';

test('configuration requires an explicit model and submits that model rather than its display name', async ({ page }) => {
  let submitted: Record<string, unknown> | undefined;
  await page.route('**/api/configurations', async route => {
    if (route.request().method() !== 'POST') return route.continue();
    submitted = route.request().postDataJSON();
    await route.fulfill({ status: 422, contentType: 'application/json', body: JSON.stringify({ detail: 'Review fixture: nothing saved' }) });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Configurations', exact: true }).click();
  await page.getByRole('button', { name: 'New configuration', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Configuration name').fill('GPT-5.4 baseline');
  await expect(dialog.getByRole('combobox', { name: 'Model', exact: true })).toHaveValue('');
  await expect(dialog.getByRole('button', { name: 'Save configuration', exact: true })).toBeDisabled();
  await dialog.getByRole('combobox', { name: 'Model', exact: true }).selectOption('tamu-strong');
  await dialog.getByRole('combobox', { name: 'Architecture preset', exact: true }).selectOption('assistive_full');
  await dialog.getByLabel('Model requests per episode').fill('9');
  await dialog.getByLabel('Episode time budget (seconds)').fill('250');
  const summary = dialog.getByRole('region', { name: 'Configuration summary', exact: true });
  await expect(summary.getByText('Actual model: GPT-4.1', { exact: true })).toBeVisible();
  await expect(summary.getByText('250 seconds', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Save configuration', exact: true }).click();
  await expect(dialog.getByRole('alert')).toHaveText('Review fixture: nothing saved');
  expect(submitted).toMatchObject({ name: 'GPT-5.4 baseline', model: 'tamu-strong', max_model_calls: 9, max_output_tokens: 4096, episode_timeout_s: 250 });
});

test('launch requires explicit tasks and shows exact workload and recorded model before submission', async ({ page, request }) => {
  const configurations = await (await request.get('/api/configurations')).json();
  const config = configurations.find((entry: { snapshot: { provenance?: string } }) => entry.snapshot.provenance !== 'historical_recorded');
  test.skip(!config, 'A saved executable configuration is required to inspect launch settings.');
  const catalog = await (await request.get('/api/catalog')).json();
  const actualModel = catalog.models.find((entry: { id: string; name: string }) => entry.id === config.snapshot.model)?.name
    ?? config.snapshot.served_model?.replace(/^protected\./, '') ?? config.snapshot.model;
  let submitted: Record<string, unknown> | undefined;
  let key: string | undefined;
  await page.route('**/api/experiments', async route => {
    if (route.request().method() !== 'POST') return route.continue();
    submitted = route.request().postDataJSON();
    key = route.request().headers()['idempotency-key'];
    await route.fulfill({ status: 422, contentType: 'application/json', body: JSON.stringify({ detail: 'Review fixture: nothing queued' }) });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'New experiment', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Experiment name').fill('Launch summary check');
  await expect(dialog.getByRole('combobox', { name: 'Configuration', exact: true })).toHaveValue('');
  await expect(dialog.getByRole('checkbox', { name: 'Stack', exact: true })).not.toBeChecked();
  await expect(dialog.getByRole('checkbox', { name: 'Lifting', exact: true })).not.toBeChecked();
  await expect(dialog.getByRole('button', { name: 'Queue preflight', exact: true })).toBeDisabled();
  await dialog.getByRole('combobox', { name: 'Configuration', exact: true }).selectOption(config.id);
  const selected = dialog.getByRole('region', { name: 'Selected configuration', exact: true });
  await expect(selected.getByText(`Actual model: ${actualModel}`, { exact: true })).toBeVisible();
  await expect(selected.getByText(`${config.snapshot.episode_timeout_s} seconds`, { exact: true })).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Queue preflight', exact: true })).toBeDisabled();
  await dialog.getByRole('checkbox', { name: 'Lifting', exact: true }).check();
  const launch = dialog.getByRole('region', { name: 'Launch summary', exact: true });
  await expect(launch.getByText('1 task × 1 episode = 1 attempt', { exact: true })).toBeVisible();
  await dialog.getByLabel('Episodes per task').fill('3');
  await dialog.getByRole('checkbox', { name: 'Stack', exact: true }).check();
  await expect(launch.getByText('2 tasks × 3 episodes = 6 attempts', { exact: true })).toBeVisible();
  await expect(launch.getByText('Selected tasks: Lifting, Stack', { exact: true })).toBeVisible();
  for (const checkbox of await dialog.getByRole('checkbox').all()) await checkbox.check();
  await dialog.getByLabel('Episodes per task').fill('5');
  await expect(launch.getByRole('alert')).toHaveText('Reduce tasks or episodes: an experiment can contain at most 20 attempts.');
  await expect(dialog.getByRole('button', { name: 'Queue preflight', exact: true })).toBeDisabled();
  for (const checkbox of await dialog.getByRole('checkbox').all()) await checkbox.uncheck();
  await dialog.getByRole('checkbox', { name: 'Lifting', exact: true }).check();
  await dialog.getByLabel('Episodes per task').fill('2');
  await dialog.getByLabel('Starting episode index').fill('4');
  await expect(dialog.getByRole('radio', { name: /Preflight/ })).toBeChecked();
  await expect(launch.getByText(/No robot attempts or model calls will execute/)).toBeVisible();
  await dialog.getByRole('button', { name: 'Queue preflight', exact: true }).click();
  await expect(dialog.getByRole('alert')).toHaveText('Review fixture: nothing queued');
  expect(submitted).toMatchObject({ name: 'Launch summary check', config_id: config.id, tasks: ['cube_lifting'], episodes: 2, episode_start: 4, mode: 'preflight' });
  expect(key).toBeTruthy();
});
