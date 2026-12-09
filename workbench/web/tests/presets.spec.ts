import { expect, test } from '@playwright/test';

test('architecture selection explains real restrictions and submits the selected preset', async ({ page }, testInfo) => {
  let submitted: Record<string, unknown> | undefined;
  await page.route('**/api/configurations', route => {
    if (route.request().method() !== 'POST') return route.continue();
    submitted = route.request().postDataJSON();
    return route.fulfill({ status: 422, json: { detail: 'Preset review fixture: no configuration saved' } });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Configurations', exact: true }).click();
  await page.getByRole('button', { name: 'New configuration', exact: true }).click();
  const form = page.getByRole('dialog');
  await form.getByLabel('Configuration name').fill('Cube lifting · no perception');
  await form.getByRole('combobox', { name: 'Model', exact: true }).selectOption('tamu-strong');
  await expect(form.getByRole('button', { name: 'Save configuration' })).toBeDisabled();
  const preset = form.getByRole('combobox', { name: 'Architecture preset' });
  await expect(preset.locator('option')).toHaveCount(4);
  await preset.selectOption('basic_no_perception');
  await expect(form.locator('.architecture-description')).toContainText('block scene-model/object-editing routes');
  await expect(form.locator('.architecture-description')).toContainText('This is not RGB-only mode');
  await expect(form.getByRole('region', { name: 'Configuration summary', exact: true })).toContainText('Basic control without perception tools');
  await page.screenshot({ path: testInfo.outputPath('architecture-preset.png'), fullPage: true });
  await form.getByRole('button', { name: 'Save configuration' }).click();
  await expect(form.getByRole('alert')).toContainText('Preset review fixture');
  expect(submitted?.preset_id).toBe('basic_no_perception');
});

test('saved presets are visible on configuration cards and launch summaries', async ({ page, request }) => {
  const configs = await (await request.get('/api/configurations')).json();
  const config = configs.find((item: any) => item.snapshot.preset_id === 'basic_no_perception');
  test.skip(!config, 'Run the zero-model-call preset smoke to create a saved preset.');
  await page.goto('/');
  await page.getByRole('button', { name: 'Configurations', exact: true }).click();
  const card = page.locator('.configuration-card').filter({ has: page.getByRole('heading', { name: config.name, exact: true }) });
  await expect(card).toContainText('Basic control without perception tools');
  await page.getByRole('button', { name: /Experiments/ }).first().click();
  await page.getByRole('button', { name: 'New experiment', exact: true }).click();
  const form = page.getByRole('dialog');
  await form.getByRole('combobox', { name: 'Configuration', exact: true }).selectOption(config.id);
  await expect(form.getByRole('region', { name: 'Selected configuration', exact: true })).toContainText('amp1_basic_noperc');
  await expect(form.getByRole('region', { name: 'Launch summary', exact: true })).toContainText('Basic control without perception tools');
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await form.evaluate(element => element.scrollWidth > element.clientWidth + 1)).toBe(false);
});
