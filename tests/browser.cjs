const { chromium } = require('playwright');
const { createServer } = require('node:http');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');

const root = path.resolve(__dirname, '..');
const types = {'.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.wasm': 'application/wasm', '.png': 'image/png'};
const server = createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost');
    const file = path.join(root, url.pathname.endsWith('/') ? `${url.pathname}index.html` : url.pathname);
    const data = await readFile(file);
    response.writeHead(200, {'Content-Type': types[path.extname(file)] || 'application/octet-stream'});
    response.end(data);
  } catch {
    response.writeHead(404);
    response.end();
  }
});

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const launchOptions = {headless: true};
  if (process.env.BLOODDB_CHROME_CHANNEL) launchOptions.channel = process.env.BLOODDB_CHROME_CHANNEL;
  const browser = await chromium.launch(launchOptions);
  try {
    const page = await browser.newPage({ viewport: {width:1280, height:900} });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`http://127.0.0.1:${server.address().port}/web/`);
    await page.getByText('WASM engine ready').waitFor();
    await page.getByRole('button', {name:'Insert row'}).click();
    assert.equal(await page.locator('#rows').textContent(), '1');
    await page.getByRole('button', {name:'Find row'}).click();
    assert.equal(JSON.parse(await page.locator('#result').textContent()).amount, '250');
    await page.getByRole('button', {name:'Sum amounts'}).click();
    assert.equal(JSON.parse(await page.locator('#result').textContent()).sum, '250');
    await page.getByRole('button', {name:'Insert 10,000 sample rows'}).click();
    assert.equal((await page.locator('#rows').textContent()).replace(/\D/g,''), '10000');
    await page.getByRole('button', {name:'Reset database'}).click();
    assert.equal(await page.locator('#rows').textContent(), '0');
    assert.deepEqual(errors, []);
    const recoveryPage = await browser.newPage();
    await recoveryPage.addInitScript(() => {
      const instantiate = WebAssembly.instantiate;
      WebAssembly.instantiate = async (...args) => {
        const result = await instantiate(...args);
        const original = result.instance.exports;
        let calls = 0;
        const exports = {...original, blooddb_create: () => ++calls === 2 ? 0n : original.blooddb_create()};
        return {...result, instance: {exports}};
      };
    });
    await recoveryPage.goto(`http://127.0.0.1:${server.address().port}/web/`);
    await recoveryPage.getByText('WASM engine ready').waitFor();
    await recoveryPage.getByRole('button', {name:'Reset database'}).click();
    await recoveryPage.getByText('Engine unavailable').waitFor();
    assert.equal(await recoveryPage.getByRole('button', {name:'Insert row'}).isDisabled(), true);
    await recoveryPage.getByRole('button', {name:'Restart engine'}).click();
    await recoveryPage.getByText('WASM engine ready').waitFor();
    assert.equal(await recoveryPage.getByRole('button', {name:'Insert row'}).isEnabled(), true);
    await recoveryPage.getByRole('button', {name:'Insert row'}).click();
    assert.equal(await recoveryPage.locator('#rows').textContent(), '1');
    await recoveryPage.close();
    console.log('Browser playground operations and injected reset allocation failure recovery passed.');
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); server.close(); process.exitCode=1; });
