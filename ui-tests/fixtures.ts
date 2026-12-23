import { test as base, expect, Page } from '@playwright/test';

export type AppFixtures = { app: Page };
export const test = base.extend<AppFixtures>({
  app: async ({ page }, use) => {
    await page.goto('/');
    await use(page);
  }
});
export { expect };

export async function login(page: Page, username = process.env.UI_STANDARD_USER || 'standard_user', password = process.env.UI_PASSWORD || 'secret_sauce') {
  await page.goto('/');
  await page.getByLabel('username').fill(username);
  await page.getByLabel('password').fill(password);
//   await page.locator('[data-test="login-button"]').click();}
  await page.locator('#login-button').click();}


