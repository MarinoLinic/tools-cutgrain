'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const net = require('node:net');
const {spawn} = require('node:child_process');
const {setTimeout: delay} = require('node:timers/promises');
const {chromium} = require(process.env.VT_PLAYWRIGHT ||
  'playwright');

async function availablePort() {
  const reserve = net.createServer();
  await new Promise((resolve, reject) => {
    reserve.once('error', reject);
    reserve.listen(0, '127.0.0.1', resolve);
  });
  const {port} = reserve.address();
  await new Promise((resolve, reject) => reserve.close(error => error ? reject(error) : resolve()));
  return port;
}

async function startNative(exe, scratch, initialProject, baseline = false) {
  const port = await availablePort();
  await fs.mkdir(scratch, {recursive: true});
  const args = [baseline ? '--review-baseline' : '--review-full', scratch, String(port)];
  if (initialProject) args.push(initialProject);
  const app = spawn(exe, args, {stdio:['ignore', 'ignore', 'pipe']});
  let errorText = '';
  app.stderr.on('data', chunk => { errorText = (errorText + String(chunk)).slice(-3000); });
  const ended = new Promise(resolve => {
    app.once('exit', (code, signal) => resolve({code, signal}));
    app.once('error', error => resolve({error:error.message}));
  });
  const endpoint = 'http://127.0.0.1:' + port;
  let browser;
  for (let retries = 0; retries < 120; retries++) {
    if (app.exitCode !== null || app.signalCode !== null) {
      throw new Error('Native app closed before exposing its review endpoint (' + app.exitCode + '). ' + errorText.replace(/#[A-Za-z0-9_-]+/g, '#[session]'));
    }
    try {
      const probe = await fetch(endpoint + '/json/version', {signal: AbortSignal.timeout(600)});
      if (probe.ok) {
        browser = await chromium.connectOverCDP(endpoint, {timeout: 3000});
        break;
      }
    } catch { }
    await delay(120);
  }
  if (!browser) {
    app.kill();
    await Promise.race([ended, delay(2500)]);
    throw new Error('Native WebView2 review target never appeared. ' + errorText.replace(/#[A-Za-z0-9_-]+/g, '#[session]'));
  }
  const context = browser.contexts()[0];
  const page = context.pages()[0] || await context.waitForEvent('page', {timeout: 10000});
  return {app, ended, browser, context, page};
}

async function quitNative(review) {
  review.page.on('dialog', dialog => dialog.accept().catch(() => {}));
  await review.page.locator('#quit').click({timeout: 4000}).catch(() => {});
  const exit = await Promise.race([review.ended, delay(6000).then(() => null)]);
  if (!exit) {
    review.app.kill();
    await Promise.race([review.ended, delay(2500)]);
  }
  assert.equal(exit?.code, 0, 'The native app should shut down cleanly through Quit');
}

module.exports = {startNative, quitNative};
