import { test, expect } from '@playwright/test';
import { login, watchPageErrors } from './helpers.js';

test('phone layout: graph search tools fold away and the menu opens', async ({ page }) => {
  const noErrors = watchPageErrors(page);
  await login(page);
  const response = await page.request.post('/builder/sample-projects');
  expect(response.ok()).toBeTruthy();
  const project = await response.json();
  await page.goto(`/projects/${project.id}/graph`);
  await expect(page.getByRole('heading', { name: '知識圖譜' })).toBeVisible();
  const search = page.getByRole('textbox', { name: '搜尋概念或實例' });
  await expect(search).toBeHidden();
  await page.getByRole('button', { name: '搜尋與分組' }).click();
  await expect(search).toBeVisible();
  noErrors();
});
