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

test('phone layout: every model tab is visible without sideways scrolling', async ({ page }) => {
  await login(page);
  await page.getByRole('link', { name: '校園資產管理（範例）' }).first().click();
  await page.getByRole('link', { name: '資料模型', exact: true }).click();
  await expect(page.getByRole('link', { name: 'YAML', exact: true })).toBeInViewport({ ratio: 1 });
});
