import { test, expect } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { login, watchPageErrors } from './helpers.js';

const demoDatabase = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../backend/data/demo_campus_assets.db');

// The steps share one backend, so they run in order: an empty account first, then the projects it creates.
test.describe.configure({ mode: 'serial' });

test('login page introduces the product and rejects a wrong password', async ({ page }) => {
  const noErrors = watchPageErrors(page);
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '登入工作空間' })).toBeVisible();
  await expect(page.getByText('把分散的資料，')).toBeVisible();
  await page.getByLabel('電子郵件').fill('e2e-admin@example.com');
  await page.getByLabel('密碼').fill('wrong-password-123');
  await page.getByRole('button', { name: '登入', exact: true }).click();
  await expect(page.getByRole('alert')).toBeVisible();
  noErrors();
});

test('empty account offers getting-started steps and a sample project', async ({ page }) => {
  const noErrors = watchPageErrors(page);
  await login(page);
  await expect(page.getByRole('heading', { name: '三個步驟開始使用' })).toBeVisible();
  await page.getByRole('button', { name: '先用範例資料試試' }).click();
  await expect(page).toHaveURL(/\/projects\/[^/]+\/graph$/);
  await expect(page.getByRole('heading', { name: '知識圖譜' })).toBeVisible();
  const assetNode = page.locator('.react-flow__node').filter({ hasText: '設備' }).first();
  await expect(assetNode).toBeVisible({ timeout: 20_000 });
  await assetNode.locator('.graph-node-info').click();
  await expect(page.getByRole('dialog', { name: /對應設定/ })).toBeVisible();
  await expect(page.getByText('對應設定 YAML')).toBeVisible();
  noErrors();
});

test('graph right-click quick edit renames a concept and folders hold concepts', async ({ page }) => {
  const noErrors = watchPageErrors(page);
  await login(page);
  await page.getByRole('link', { name: '校園資產管理（範例）' }).first().click();
  await page.getByRole('link', { name: '知識圖譜', exact: true }).click();
  const nodeTitled = (name) => page.locator('.react-flow__node').filter({ has: page.locator('strong', { hasText: new RegExp(`^${name}$`) }) });
  const assetNode = nodeTitled('設備');
  await expect(assetNode).toBeVisible({ timeout: 20_000 });

  // Right-click a concept: quick edit changes its display name only.
  await assetNode.click({ button: 'right' });
  await page.getByRole('menuitem', { name: '快速編輯名稱與欄位…' }).click();
  const editor = page.getByRole('dialog', { name: '快速編輯概念名稱與欄位' });
  await expect(editor.getByLabel('顯示名稱', { exact: true })).toHaveValue('設備');
  await editor.getByLabel('顯示名稱', { exact: true }).fill('校園設備');
  await editor.getByRole('button', { name: '儲存並套用' }).click();
  await expect(editor).toHaveCount(0);
  const renamed = nodeTitled('校園設備');
  await expect(renamed).toBeVisible();
  await expect(page.getByRole('status').filter({ hasText: '已更新發布中的 v1' }).first()).toBeVisible();

  // Right-click the empty canvas: create a folder, then move the concept into it.
  const pane = page.locator('.react-flow__pane');
  const box = await pane.boundingBox();
  await pane.click({ button: 'right', position: { x: box.width - 60, y: 30 } });
  await page.getByRole('menuitem', { name: '新增資料夾…' }).click();
  await page.getByRole('dialog', { name: '新增資料夾' }).getByLabel('資料夾名稱').fill('設備管理');
  await page.getByRole('button', { name: '建立資料夾' }).click();
  const folder = nodeTitled('設備管理');
  await expect(folder).toContainText('資料夾 · 0 個概念');

  await renamed.click({ button: 'right' });
  await page.getByRole('menuitem', { name: '設備管理' }).click();
  await expect(folder).toContainText('資料夾 · 1 個概念');
  await expect(renamed).toHaveCount(0);
  await folder.click();
  await expect(renamed).toBeVisible();

  // The layout survives a reload because folders are stored on the server.
  await page.reload();
  await expect(page.getByRole('status').filter({ hasText: '在空白處新增資料夾' })).toBeVisible({ timeout: 20_000 });
  await page.getByRole('button', { name: '適合視窗' }).click();
  await expect(folder).toContainText('1 個概念', { timeout: 20_000 });
  noErrors();
});

test('graph search finds a concept that is not loaded and brings it onto the graph', async ({ page }) => {
  const noErrors = watchPageErrors(page);
  await login(page);
  await page.getByRole('link', { name: '校園資產管理（範例）' }).first().click();
  await page.getByRole('link', { name: '知識圖譜', exact: true }).click();
  const nodeTitled = (name) => page.locator('.react-flow__node').filter({ has: page.locator('strong', { hasText: new RegExp(`^${name}$`) }) });
  const ungrouped = nodeTitled('未分組');
  await expect(ungrouped).toBeVisible({ timeout: 20_000 });
  // Collapse the group so its concepts are no longer on the graph.
  await page.getByLabel('選擇圖譜分組').selectOption({ label: '未分組' });
  if (await page.getByRole('button', { name: '收合分組' }).isVisible()) await page.getByRole('button', { name: '收合分組' }).click();
  await expect(nodeTitled('維修紀錄')).toHaveCount(0);

  await page.getByRole('textbox', { name: '搜尋概念或實例' }).fill('維修');
  await page.getByRole('button', { name: '搜尋', exact: true }).click();
  const result = page.getByRole('group', { name: '概念搜尋結果' }).or(page.getByLabel('概念搜尋結果')).getByRole('button', { name: /維修紀錄/ });
  await expect(result).toBeVisible();
  await result.click();
  await expect(nodeTitled('維修紀錄')).toBeVisible();
  await expect(nodeTitled('維修紀錄')).toHaveClass(/graph-search-hit/);
  noErrors();
});

test('sample project lists its source and keyboard users can open the ⋯ menu', async ({ page }) => {
  const noErrors = watchPageErrors(page);
  await login(page);
  await page.getByRole('link', { name: '校園資產管理（範例）' }).first().click();
  await page.getByRole('link', { name: '資料來源', exact: true }).click();
  await expect(page.getByText('校園設備範例資料庫')).toBeVisible();
  const more = page.getByRole('button', { name: /更多操作/ }).first();
  await more.focus();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByRole('menu')).toBeVisible();
  await expect(page.getByRole('menuitem').first()).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menu')).toHaveCount(0);
  await expect(more).toBeFocused();
  noErrors();
});

test('create a project and connect a SQLite source in the wizard', async ({ page }) => {
  const noErrors = watchPageErrors(page);
  await login(page);
  await page.getByRole('button', { name: '＋ 建立專案' }).click();
  await page.getByLabel('專案名稱').fill('E2E 測試專案');
  await page.getByRole('dialog').getByRole('button', { name: '建立並進入專案' }).click();
  await expect(page).toHaveURL(/\/projects\/[^/?]+\?welcome=1$/);
  await expect(page.locator('.next-step-banner')).toBeVisible();
  const projectUrl = page.url().replace(/\?.*$/, '');
  await page.goto(`${projectUrl}/build?tab=configure`);
  await page.getByLabel('SQLite 檔案路徑').fill(demoDatabase);
  await page.getByRole('button', { name: '連線並讀取資料表結構' }).click();
  await expect(page.getByText('1/1 可用')).toBeVisible({ timeout: 20_000 });
  await page.getByRole('button', { name: '下一步' }).click();
  await expect(page.getByText('demo_campus_assets.db / borrow_records')).toBeVisible();
  noErrors();
});

test('appearance toggle switches to dark mode and remembers it', async ({ page }) => {
  await login(page);
  const toggle = page.getByRole('button', { name: /^外觀：/ });
  for (let i = 0; i < 3 && (await page.locator('html').getAttribute('data-theme')) !== 'dark'; i += 1) await toggle.click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
});

test('YAML tab edits a concept and moves a whole model to a new project', async ({ page }) => {
  const noErrors = watchPageErrors(page);
  await login(page);
  await page.getByRole('link', { name: '校園資產管理（範例）' }).first().click();
  await page.getByRole('link', { name: '資料模型', exact: true }).click();

  // The card menu opens one concept; saving checks, shows the difference and publishes.
  await page.locator('.data-model-entity-card').first().getByRole('button', { name: /更多操作/ }).click();
  await page.getByRole('menuitem', { name: '編輯 YAML' }).click();
  await expect(page).toHaveURL(/tab=yaml&entity=/);
  const editor = page.getByRole('textbox', { name: /YAML$/ });
  await expect(editor).toHaveValue(/^# 來源 [\s\S]*entity: /);
  const original = await editor.inputValue();
  await editor.fill(original.replace(/^label: .*$/m, 'label: [未完成'));
  await page.getByRole('button', { name: '儲存並發布' }).click();
  await expect(page.getByText(/第 \d+ 行：YAML 格式錯誤/)).toBeVisible();
  await editor.fill(original.replace(/^label: .*$/m, 'label: 由 YAML 改名'));
  await page.getByRole('button', { name: '儲存並發布' }).click();
  await expect(page.getByRole('cell', { name: '修改顯示名稱' })).toBeVisible();
  await page.getByRole('button', { name: '確認發布' }).click();
  await expect(page.getByText(/已儲存並發布 v\d+/).first()).toBeVisible();
  await expect(page.getByRole('heading', { name: '由 YAML 改名' })).toBeVisible();

  await page.getByRole('link', { name: /^整個專案/ }).click();
  await expect(page.getByRole('heading', { name: '整個專案' })).toBeVisible();
  await expect(editor).toHaveValue(/---/);
  const model = await editor.inputValue();
  const count = model.match(/^entity: /gm).length;

  // The new project only has a connection; its id differs from the one in the text.
  const api = 'http://127.0.0.1:8000';
  const project = await (await page.request.post(`${api}/builder/projects`, { data: { name: '搬遷後的專案' } })).json();
  const projectId = project.id || project.project.id;
  const source = await page.request.post(`${api}/builder/sources`, { data: { project_id: projectId, name: '新主機資料庫', source_type: 'sqlite', config: { path: demoDatabase } } });
  expect(source.ok()).toBeTruthy();
  await page.goto(`/projects/${projectId}/build?tab=yaml`);
  await page.getByRole('button', { name: '貼上匯入' }).first().click();
  await editor.fill(model);
  await page.getByRole('button', { name: '儲存並發布' }).click();
  await expect(page.getByRole('heading', { name: '原本的來源要對應到哪個來源？' })).toBeVisible();
  await expect(page.locator('.yaml-report select')).toHaveValue(/.+/);
  await page.getByRole('button', { name: '繼續檢查' }).click();
  await expect(page.getByRole('heading', { name: `確認 ${count} 個資料類型的變更` })).toBeVisible();
  await page.getByRole('button', { name: '確認發布' }).click();
  await expect(page.getByText(/已儲存並發布 v1/).first()).toBeVisible();
  const graph = await (await page.request.get(`${api}/query/graph/projection?project_id=${projectId}&limit=20`)).json();
  expect(graph.nodes.length).toBeGreaterThan(0);

  // The graph panel links back to the same editor.
  await page.getByRole('link', { name: '知識圖譜', exact: true }).click();
  const node = page.locator('.react-flow__node').filter({ hasText: '由 YAML 改名' }).first();
  await expect(node).toBeVisible({ timeout: 20_000 });
  await node.locator('.graph-node-info').click();
  await page.getByRole('link', { name: '編輯 YAML' }).click();
  await expect(page.getByRole('heading', { name: '由 YAML 改名' })).toBeVisible();
  noErrors();
});
