import { expect, test } from '@playwright/test';

for (const viewport of [{ width: 1440, height: 1000 }, { width: 1280, height: 800 }, { width: 390, height: 844 }]) {
  test(`critical text stays readable at ${viewport.width}px`, async ({ page, request }, testInfo) => {
    const runs = await (await request.get('/api/experiments')).json();
    const run = runs.find((item: { report: unknown }) => item.report);
    test.skip(!run, 'A recorded evaluation is required for metric labels.');
    await page.setViewportSize(viewport);
    await page.goto(`/?run=${run.id}`);
    await expect(page.getByText('Physical task success', { exact: true })).toBeVisible();
    const measurements = await page.evaluate(() => {
      const rgb = (value: string) => (value.match(/[\d.]+/g) ?? []).map(Number);
      const luminance = (color: number[]) => color.slice(0, 3).map(channel => {
        const value = channel / 255;
        return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
      }).reduce((total, channel, index) => total + channel * [0.2126, 0.7152, 0.0722][index], 0);
      const selectors = ['.run-model', '.run-meta', '.status', '.stat>span', '.stat>p', '.diagnostics>div>span', '.footnote', '.detail-subtitle', '.page-heading p', '.event-title time'];
      return selectors.flatMap(selector => [...document.querySelectorAll<HTMLElement>(selector)].filter(element => element.offsetWidth && element.offsetHeight).map(element => {
        const style = getComputedStyle(element);
        let parent: HTMLElement | null = element;
        let background = [255, 255, 255];
        while (parent) {
          const color = rgb(getComputedStyle(parent).backgroundColor);
          if (color.length === 3 || color[3] === 1) { background = color; break; }
          parent = parent.parentElement;
        }
        const foreground = luminance(rgb(style.color));
        const behind = luminance(background);
        return { selector, text: element.textContent?.slice(0, 55), fontSize: parseFloat(style.fontSize), contrast: (Math.max(foreground, behind) + 0.05) / (Math.min(foreground, behind) + 0.05) };
      }));
    });
    expect(measurements.length).toBeGreaterThan(0);
    expect(measurements.filter(item => item.fontSize < 14), 'Critical labels should not shrink below14px').toEqual([]);
    expect(measurements.filter(item => item.contrast < 4.5), 'Critical text needs sufficient contrast').toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
    const controls = await page.locator('.page-heading .button').evaluateAll(elements => elements.map(element => ({ text: element.textContent, height: element.getBoundingClientRect().height })));
    expect(controls.every(control => control.height >= 44)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`readability-${viewport.width}.png`), fullPage: true });
    if (viewport.width === 390) {
      await page.getByRole('button', { name: 'New experiment', exact: true }).click();
      const dialog = page.getByRole('dialog');
      await expect(dialog).toBeVisible();
      const sizing = await dialog.locator('.field, .form-help, .task-picker label, .mode-picker small, .summary-grid dt').evaluateAll(elements => elements.map(element => ({
        text: element.textContent?.slice(0, 40), fontSize: parseFloat(getComputedStyle(element).fontSize),
      })));
      expect(sizing.filter(item => item.fontSize < 14)).toEqual([]);
      const targets = await dialog.locator('.task-picker label').evaluateAll(elements => elements.map(element => element.getBoundingClientRect().height));
      expect(targets.every(height => height >= 44)).toBe(true);
      expect(await dialog.evaluate(element => element.scrollWidth > element.clientWidth)).toBe(false);
      await page.screenshot({ path: testInfo.outputPath('readability-mobile-launch.png'), fullPage: true });
      await dialog.getByRole('button', { name: 'Close dialog' }).click();
    }
  });
}
