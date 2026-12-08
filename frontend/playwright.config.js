import { defineConfig, devices } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// End-to-end tests start a throwaway backend (its own data folder) and the Vite dev server.
const here = path.dirname(fileURLToPath(import.meta.url));
const dataDir = path.join(here, 'e2e', '.data');
const python = process.env.E2E_PYTHON || 'python';
// Start each run from an empty data folder. Workers load this file too, so only the main process clears it.
if (!process.env.TEST_WORKER_INDEX) {
  fs.rmSync(dataDir, { recursive: true, force: true });
  fs.mkdirSync(dataDir, { recursive: true });
}

export const admin = { email: 'e2e-admin@example.com', password: 'E2eAdminPassword123!' };

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: 'http://127.0.0.1:5173',
    trace: 'off',
    screenshot: 'only-on-failure',
    locale: 'zh-TW',
    launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } }, testIgnore: /mobile\.spec\.js/ },
    { name: 'mobile', use: { ...devices['Pixel 7'] }, testMatch: /mobile\.spec\.js/ },
  ],
  webServer: [
    {
      command: `${python} -m uvicorn app.main:app --host 127.0.0.1 --port 8000`,
      cwd: path.join(here, '..', 'backend'),
      url: 'http://127.0.0.1:8000/health',
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        SOGAVKG_ENV: 'development',
        SOGAVKG_DATA_DIR: dataDir,
        PLATFORM_STATE_DB_PATH: path.join(dataDir, 'platform_state.db'),
        SOGAVKG_PROJECT_MAPPING_DIR: path.join(dataDir, 'projects'),
        SOGAVKG_PROJECT_IMPORT_DIR: path.join(dataDir, 'imports'),
        SOGAVKG_ADMIN_EMAIL: admin.email,
        SOGAVKG_ADMIN_PASSWORD: admin.password,
        SOGAVKG_ADMIN_NAME: 'E2E 管理者',
      },
    },
    {
      command: 'npx vite --host 127.0.0.1 --port 5173 --strictPort',
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
