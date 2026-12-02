// Opt-in acceptance: browser requests are forwarded to the isolated API.
const { chromium } = require('@playwright/test');

(async () => {
  const { AUDIT_E2E_API, AUDIT_E2E_OPERATION, AUDIT_E2E_ERROR, AUDIT_E2E_TITLE } = process.env;
  if (!AUDIT_E2E_API || !AUDIT_E2E_OPERATION || !AUDIT_E2E_ERROR || !AUDIT_E2E_TITLE) throw new Error('missing isolated acceptance settings');
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const page = await browser.newPage();
    await page.route('**/api/**', async route => {
      const original = new URL(route.request().url());
      const response = await route.fetch({ url: AUDIT_E2E_API + original.pathname + original.search });
      await route.fulfill({ response });
    });
    await page.goto('http://localhost:3000', { waitUntil: 'domcontentloaded' });
    const conversation = page.getByText(AUDIT_E2E_TITLE, { exact: true }).first();
    await conversation.waitFor({ state: 'visible', timeout: 30000 });
    await conversation.click();
    await page.getByText('操作 ID：' + AUDIT_E2E_OPERATION).waitFor({ state: 'visible', timeout: 30000 });
    await page.getByText('错误 ID：' + AUDIT_E2E_ERROR).waitFor({ state: 'visible' });
    await page.getByText('下一步：启用 Skill').waitFor({ state: 'visible' });
    await page.reload({ waitUntil: 'domcontentloaded' });
    await conversation.waitFor({ state: 'visible', timeout: 30000 });
    await conversation.click();
    await page.getByText('操作 ID：' + AUDIT_E2E_OPERATION).waitFor({ state: 'visible', timeout: 30000 });
    await page.getByText('错误 ID：' + AUDIT_E2E_ERROR).waitFor({ state: 'visible' });
    await page.getByText('指定 Skill 未启用或不可加载').waitFor({ state: 'visible' });
    await page.getByText('下一步：启用 Skill').waitFor({ state: 'visible' });
    process.stdout.write('real history reload verified\n');
  } catch (error) {
    throw new Error(String(error) + '\nPAGE: ' + (await browser.contexts()[0]?.pages()[0]?.locator('body').innerText().catch(() => 'unavailable')));
  } finally {
    await browser.close();
  }
})().catch(error => { process.stderr.write(String(error) + '\n'); process.exitCode = 1; });
