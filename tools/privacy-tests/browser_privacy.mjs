import { createHash } from 'node:crypto';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { dirname, extname, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const puppeteer = require('puppeteer-core');
const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '../..');
const output = resolve(here, 'results/browser_results.json');
const results = { browser: null, count_js_sha256: null, count_js_source: null, cases: [] };
let browser, server;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

function record(name, expected, observed, pass, privacy = true) {
  results.cases.push({ name, expected, observed, pass, privacy });
  console.log(`${pass ? 'PASS' : 'FAIL'} ${name}`);
}

try {
  // COUNT_JS_PATH permits a documented, explicitly selected offline upstream fixture.
  const source = process.env.COUNT_JS_PATH;
  const script = source
    ? await readFile(source)
    : Buffer.from(await (async () => {
        const response = await fetch('https://gc.zgo.at/count.js');
        if (!response.ok) throw new Error(`count.js HTTP ${response.status}`);
        return response.arrayBuffer();
      })());
  results.count_js_source = source || 'https://gc.zgo.at/count.js';
  results.count_js_sha256 = createHash('sha256').update(script).digest('hex');
  server = createServer(async (req, res) => {
    try {
      const url = new URL(req.url, 'http://cml.test');
      if (url.pathname === '/__referrer__') {
        res.writeHead(200, { 'content-type': 'text/html', 'referrer-policy': 'unsafe-url' });
        res.end('<a id="target" href="/">target</a>');
        return;
      }
      let path = resolve(root, '.' + decodeURIComponent(url.pathname));
      if (path !== root && !path.startsWith(root + sep)) throw new Error('invalid path');
      if (url.pathname.endsWith('/')) path = resolve(path, 'index.html');
      const types = { '.html': 'text/html', '.js': 'application/javascript', '.json': 'application/json' };
      const body = await readFile(path);
      res.writeHead(200, { 'content-type': types[extname(path)] || 'application/octet-stream' });
      res.end(body);
    } catch {
      res.writeHead(404);
      res.end();
    }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const port = server.address().port;
  const origin = `http://cml.test:${port}`;
  const other = `http://ref.test:${port}`;
  browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH || '/usr/bin/chromium',
    headless: true,
    args: ['--no-sandbox', '--no-proxy-server',
      '--host-resolver-rules=MAP cml.test 127.0.0.1, MAP ref.test 127.0.0.1, MAP * ~NOTFOUND'],
  });
  results.browser = await browser.version();

  async function setup(transport) {
    const context = await browser.createBrowserContext();
    const page = await context.newPage();
    const counts = [], scripts = [], blocked = [];
    let hold = null;
    await page.setCacheEnabled(false);
    await page.evaluateOnNewDocument(disable => {
      if (disable) Object.defineProperty(navigator, 'sendBeacon', { value: undefined });
      document.addEventListener('DOMContentLoaded', () => {
        const button = document.createElement('button');
        button.id = 'privacy-test-event';
        button.dataset.goatcounterClick = 'SYNTHMARK123';
        document.body.appendChild(button);
      });
    }, transport === 'image');
    page.on('dialog', dialog => dialog.accept().catch(() => {}));
    await page.setRequestInterception(true);
    page.on('request', async req => {
      try {
        const url = new URL(req.url());
        if (url.hostname === 'gc.zgo.at' && url.pathname === '/count.js') {
          scripts.push({ url: req.url(), referer: req.headers().referer || '' });
          if (hold) await hold;
          await req.respond({ status: 200, contentType: 'application/javascript', body: script });
        } else if (url.hostname === 'goatcounter.com' || url.hostname.endsWith('.goatcounter.com')) {
          counts.push({
            method: req.method(), url: req.url(),
            params: Object.fromEntries(['p', 'q', 'r', 'e'].map(k => [k, url.searchParams.get(k)])),
            referer: req.headers().referer || '',
          });
          await req.respond({ status: 204, headers: { 'access-control-allow-origin': '*' } });
        } else if (['cml.test', 'ref.test'].includes(url.hostname) && url.port === String(port)) {
          await req.continue();
        } else {
          blocked.push(req.url());
          await req.abort();
        }
      } catch (error) {
        blocked.push(`interception error: ${error.message}`);
      }
    });
    return { context, page, counts, scripts, blocked,
      holdScript() { let release; hold = new Promise(r => { release = r; }); return () => { hold = null; release(); }; } };
  }

  function validCount(counts, path, search, transport) {
    if (counts.length !== 1) return false;
    const c = counts[0];
    return c.method === (transport === 'beacon' ? 'POST' : 'GET') &&
      c.params.p === path && (!c.params.q || c.params.q === search) &&
      !c.params.r && !c.params.e && !/SYNTHMARK123|REFMARK/.test(JSON.stringify(c));
  }
  async function navigate(env, url) {
    const previous = env.page.url().split('#')[0];
    await env.page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    if (previous === url.split('#')[0]) {
      await env.page.reload({ waitUntil: 'domcontentloaded', timeout: 30000 });
    }
    await sleep(350);
  }
  async function withPage(transport, fn) {
    const env = await setup(transport);
    try { await fn(env); } finally { await env.context.close(); }
  }

  for (const transport of ['beacon', 'image']) {
    const counted = ['/', '/?view=countdown', '/?view=debate', '/?view=shelves',
      '/?view=uncut', '/elf-bowling/'];
    const suppressed = ['/?view=countdown&track=family', '/?q=SYNTHMARK123',
      '/?tab=all&q=elf', '/?foo=bar', '/?view=unknown',
      '/?view=countdown&view=debate', '/?view=COUNTDOWN', '/?view=countdown&',
      '/?%76iew=countdown', '/?view=%63ountdown', '/?view=', '/elf-bowling/?foo=SYNTHMARK123',
      '/elf-bowling/?view=countdown'];
    for (const path of [...counted, ...suppressed]) {
      await withPage(transport, async env => {
        await navigate(env, origin + path);
        const url = new URL(origin + path);
        const expectedCount = counted.includes(path);
        const pass = expectedCount
          ? validCount(env.counts, url.pathname + url.search, url.search, transport)
          : env.counts.length === 0;
        record(`${transport} ${path}`, expectedCount ? 'one canonical count' : 'no count',
          { counts: env.counts, scripts: env.scripts }, pass);
      });
    }

    // A bare "?" carries no query value: browsers expose it as an empty location.search,
    // so Option A counts it as the canonical page. Dot's #145 noted this. Assert the count
    // is the canonical one and carries no query.
    for (const target of ['/', '/elf-bowling/']) {
      await withPage(transport, async env => {
        await navigate(env, origin + target + '?');
        record(`${transport} bare query ${target}?`, 'location.search empty; one canonical count with no query',
          { search: await env.page.evaluate(() => location.search), counts: env.counts },
          (await env.page.evaluate(() => location.search)) === '' &&
            validCount(env.counts, target, '', transport) && !env.counts[0].params.q);
      });
    }

    for (const [label, ref] of [['same-origin', origin], ['cross-origin', other]]) {
      for (const target of ['/', '/elf-bowling/']) {
        await withPage(transport, async env => {
          await navigate(env, ref + '/__referrer__?q=REFMARK');
          await env.page.$eval('#target', (link, href) => { link.href = href; }, origin + target);
          await Promise.all([env.page.waitForNavigation({ waitUntil: 'domcontentloaded' }), env.page.click('#target')]);
          await sleep(350);
          const c = env.counts[0];
          record(`${transport} ${label} referrer ${target}`, 'one count; payload referrer empty',
            { counts: env.counts, scripts: env.scripts }, env.counts.length === 1 &&
              c.method === (transport === 'beacon' ? 'POST' : 'GET') &&
              c.params.p === target && !c.params.r && !c.params.e &&
              ![...env.counts, ...env.scripts].some(x => /REFMARK/.test((x.referer || '') + x.url)));
        });
      }
    }

    for (const target of ['/', '/elf-bowling/']) {
      await withPage(transport, async env => {
        await navigate(env, origin + '/__referrer__');
        await env.page.evaluate(() => localStorage.setItem('skipgc', 't'));
        await navigate(env, origin + target);
        const disabled = env.counts.length;
        await navigate(env, origin + target + '#toggle-goatcounter');
        const enabled = env.counts.slice(disabled);
        record(`${transport} opt out/in ${target}`, 'no count while opted out; toggle enables one',
          { disabled, enabled, skipgc: await env.page.evaluate(() => localStorage.getItem('skipgc')) },
          disabled === 0 && validCount(enabled, target, '', transport));
      });
      await withPage(transport, async env => {
        await navigate(env, origin + target + '#toggle-goatcounter');
        const disabled = env.counts.length;
        await navigate(env, origin + target);
        const stillDisabled = env.counts.length;
        await navigate(env, origin + target + '#toggle-goatcounter');
        record(`${transport} toggle off/on ${target}`, 'toggle disables, then enables counting',
          { disabled, stillDisabled, counts: env.counts },
          disabled === 0 && stillDisabled === 0 && validCount(env.counts, target, '', transport));
      });
    }

    await withPage(transport, async env => {
      await navigate(env, origin + '/');
      await env.page.$eval('#privacy-test-event', button => button.click());
      await sleep(300);
      record(`${transport} events`, 'only the initial page count',
        { counts: env.counts }, validCount(env.counts, '/', '', transport));
    });

    for (const clear of [false, true]) {
      await withPage(transport, async env => {
        const release = env.holdScript();
        await env.page.goto(origin + '/', { waitUntil: 'domcontentloaded' });
        await env.page.waitForSelector('#q');
        await env.page.type('#q', 'SYNTHMARK123');
        await env.page.waitForFunction(() => location.search.includes('SYNTHMARK123'));
        if (clear) {
          await env.page.click('#qClear');
          await env.page.waitForFunction(() => location.search === '');
        }
        release();
        await sleep(500);
        record(`${transport} delayed ${clear ? 'cleared' : 'search'}`,
          clear ? 'record count after clearing search' : 'no count',
          { url: env.page.url(), counts: env.counts }, clear
            ? validCount(env.counts, '/', '', transport) : env.counts.length === 0);
      });
    }

    await withPage(transport, async env => {
      await navigate(env, origin + '/');
      await navigate(env, origin + '/?q=SYNTHMARK123');
      await env.page.goBack({ waitUntil: 'domcontentloaded' });
      await sleep(350);
      const back = env.counts.length;
      await env.page.goForward({ waitUntil: 'domcontentloaded' });
      await sleep(350);
      record(`${transport} back/forward`, 'no count on suppressed history entry',
        { afterBack: back, counts: env.counts }, env.counts.length === back);
    });
  }

  await withPage('image', async env => {
    await navigate(env, origin + '/');
    const observed = {};
    for (const [selector, label] of [['[data-vtab="debate"]', 'debate'],
      ['[data-vtab="uncut"]', 'uncut'], ['[data-vtab="archive"]', 'archive'],
      ['[data-scope="movies"]', 'movies']]) {
      await env.page.$eval(selector, button => button.click());
      await sleep(150);
      observed[label] = new URL(env.page.url()).search;
    }
    await env.page.type('#q', 'SYNTHMARK123');
    await sleep(300);
    observed.search = new URL(env.page.url()).search;
    await navigate(env, origin + '/?view=debate');
    observed.shared = new URL(env.page.url()).search;
    const expected = { debate: '?view=debate', uncut: '?view=uncut', archive: '?tab=all',
      movies: '?tab=movies', search: '?tab=all&q=SYNTHMARK123', shared: '?view=debate' };
    record('navigation parity', expected, observed,
      JSON.stringify(expected) === JSON.stringify(observed), false);
  });
} catch (error) {
  results.error = String(error.stack || error);
  console.error(results.error);
} finally {
  if (browser) await browser.close();
  if (server) await new Promise(resolve => server.close(resolve));
  await mkdir(dirname(output), { recursive: true });
  await writeFile(output, JSON.stringify(results, null, 2) + '\n');
}
if (results.error || results.cases.some(c => !c.pass)) process.exitCode = 1;
