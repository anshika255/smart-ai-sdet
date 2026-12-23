import { defineConfig, devices } from '@playwright/test';
import dotenv from 'dotenv';
import fs from 'node:fs';

dotenv.config();
const env = process.env.TEST_ENV || 'local';
const configs = JSON.parse(fs.readFileSync('config/environments.json', 'utf8'));
const target = configs[env];
if (!target) throw new Error(`Unknown TEST_ENV '${env}'. Available: ${Object.keys(configs).join(', ')}`);

const browserName = (process.env.BROWSER || target.browser) as 'chromium' | 'firefox' | 'webkit';

export default defineConfig({
  testDir: '.',
  testMatch: ['ui-tests/**/*.spec.ts', 'api-tests/**/*.spec.ts'],
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: Number(process.env.RETRIES ?? target.retries),
  workers: Number(process.env.WORKERS ?? target.workers),
  timeout: Number(process.env.TIMEOUT_MS ?? target.timeoutMs),
  expect: { timeout: 7000 },
  reporter: [['list'], ['html', { outputFolder: 'reports/playwright-html', open: 'never' }], ['json', { outputFile: 'reports/results.json' }]],
  outputDir: 'artifacts/test-results',
  use: {
    baseURL: process.env.UI_BASE_URL || target.uiBaseUrl,
    testIdAttribute: 'data-test',
    headless: (process.env.HEADLESS ?? String(target.headless)) !== 'false',
    trace: 'retain-on-failure', screenshot: 'only-on-failure', video: 'retain-on-failure',
    actionTimeout: 10000, navigationTimeout: 15000,
    ...devices['Desktop Chrome']
  },
  projects: [{ name: browserName, use: { browserName } }]
});
