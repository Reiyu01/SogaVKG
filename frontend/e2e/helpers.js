import { expect } from '@playwright/test';
import { admin } from '../playwright.config.js';

export async function login(page) {
  await page.goto('/');
  await page.getByLabel('電子郵件').fill(admin.email);
  await page.getByLabel('密碼').fill(admin.password);
  await page.getByRole('button', { name: '登入', exact: true }).click();
  await expect(page.getByRole('heading', { name: '知識專案' })).toBeVisible();
}

// Fails the test on any uncaught page error.
export function watchPageErrors(page) {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  return () => expect(errors, 'page errors').toEqual([]);
}
