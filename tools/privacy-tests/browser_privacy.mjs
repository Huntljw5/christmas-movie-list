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
const EXPECTED_ENDPOINT = 'https://christmasmoviearchive.goatcounter.com/count';
const results = { sandbox: process.env.CHROME_NO_SANDBOX === '1' ? 'disabled by CHROME_NO_SANDBOX=1' : 'enabled', browser: null, count_js_sha256: null, count_js_source: null, cases: [] };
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
    // Chrome's sandbox stays on unless CHROME_NO_SANDBOX=1 is set (for runners that cannot sandbox).
  args: [...(process.env.CHROME_NO_SANDBOX === '1' ? ['--no-sandbox'] : []), '--no-proxy-server',
      '--host-resolver-rules=MAP cml.test 127.0.0.1, MAP ref.test 127.0.0.1, MAP * ~NOTFOUND'],
  });
  results.browser = await browser.version();

  async function setup(transport) {
    const context = await browser.createBrowserContext();
    const page = await context.newPage();
    const counts = [], scripts = [], blocked = [], consoleLines = [];
    let hold = null;
    await page.setCacheEnabled(false);
    await page.evaluateOnNewDocument(disable => {
      if (disable) Object.defineProperty(navigator, 'sendBeacon', { value: undefined });
      // Insert the synthetic event button as soon as <body> exists and before DOMContentLoaded,
      // so the loader (which binds click handlers present at init) can see it.
      const addButton = () => {
        if (!document.body || document.getElementById('privacy-test-event')) return Boolean(document.body);
        const button = document.createElement('button');
        button.id = 'privacy-test-event';
        button.dataset.goatcounterClick = 'SYNTHMARK123';
        document.body.appendChild(button);
        return true;
      };
      if (!addButton()) {
        const observer = new MutationObserver(() => { if (addButton()) observer.disconnect(); });
        observer.observe(document, { childList: true, subtree: true });
      }
    }, transport === 'image');
    page.on('dialog', dialog => dialog.accept().catch(() => {}));
    page.on('console', msg => consoleLines.push(msg.text()));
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
            endpoint: url.origin + url.pathname,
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
    return { context, page, counts, scripts, blocked, consoleLines,
      holdScript() { let release; hold = new Promise(r => { release = r; }); return () => { hold = null; release(); }; } };
  }

  function validCount(counts, path, search, transport) {
    if (counts.length !== 1) return false;
    const c = counts[0];
    return c.endpoint === EXPECTED_ENDPOINT &&
      c.method === (transport === 'beacon' ? 'POST' : 'GET') &&
      c.params.p === path && (!c.params.q || c.params.q === search) &&
      !c.params.r && !c.params.e && !/SYNTHMARK123|REFMARK/.test(JSON.stringify(c));
  }
  // A zero-count result only means something if the loader ran and decided not to count.
  async function settled(env) {
    const deadline = Date.now() + 5000;
    while (Date.now() < deadline) {
      if (env.counts.length > 0) return 'counted';
      const line = env.consoleLines.find(l => /not counting because/.test(l));
      if (line) return line;
      await sleep(50);
    }
    return 'not settled';
  }
  function referersClean(env) {
    return [...env.counts, ...env.scripts].every(x => {
      const ref = x.referer || '';
      return !/[?#]/.test(ref) && !/SYNTHMARK123|REFMARK/.test(ref + x.url) &&
        (x.endpoint === undefined || x.endpoint === EXPECTED_ENDPOINT);
    });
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
        const decision = await settled(env);
        const expectedCount = counted.includes(path);
        const pass = (expectedCount
          ? validCount(env.counts, url.pathname + url.search, url.search, transport)
          : env.counts.length === 0 && /path callback returned null/.test(decision)) && referersClean(env);
        record(`${transport} ${path}`, expectedCount ? 'one canonical count' : 'no count, loader ran and path callback returned null',
          { decision, counts: env.counts, scripts: env.scripts }, pass);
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
          const docRef = await env.page.evaluate(() => document.referrer);
          const c = env.counts[0];
          record(`${transport} ${label} referrer ${target}`, 'marker reaches document.referrer; one count; payload referrer empty; no marker in requests or Referer headers',
            { documentReferrer: docRef, counts: env.counts, scripts: env.scripts }, docRef.includes('REFMARK') && referersClean(env) && env.counts.length === 1 &&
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
      const present = await env.page.evaluate(() => Boolean(document.getElementById('privacy-test-event')));
      record(`${transport} events`, 'button present; only the initial page count',
        { present, counts: env.counts }, present && validCount(env.counts, '/', '', transport));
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
        const decision = await settled(env);
        record(`${transport} delayed ${clear ? 'cleared' : 'search'}`,
          clear ? 'record count after clearing search' : 'no count, loader ran and path callback returned null',
          { decision, url: env.page.url(), counts: env.counts }, (clear
            ? validCount(env.counts, '/', '', transport)
            : env.counts.length === 0 && /path callback returned null/.test(decision)) && referersClean(env));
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

  for (const transport of ['beacon', 'image']) {
    // Positive control: serve the same page with no_events removed. The click must then send an
    // event count, proving the event probe above can detect event tracking if it were enabled.
    await withPage(transport, async env => {
      env.page.removeAllListeners('request');
      await env.page.setRequestInterception(true);
      env.page.on('request', async req => {
        const url = new URL(req.url());
        if (url.hostname === 'cml.test' && url.pathname === '/') {
          const html = (await readFile(resolve(root, 'index.html'), 'utf8')).replace('no_events: true, ', '');
          return req.respond({ status: 200, contentType: 'text/html', body: html });
        }
        if (url.hostname === 'gc.zgo.at' && url.pathname === '/count.js') {
          env.scripts.push({ url: req.url(), referer: req.headers().referer || '' });
          return req.respond({ status: 200, contentType: 'application/javascript', body: script });
        }
        if (url.hostname.endsWith('goatcounter.com')) {
          env.counts.push({ method: req.method(), url: req.url(), endpoint: url.origin + url.pathname,
            params: Object.fromEntries(['p', 'q', 'r', 'e'].map(k => [k, url.searchParams.get(k)])),
            referer: req.headers().referer || '' });
          return req.respond({ status: 204, headers: { 'access-control-allow-origin': '*' } });
        }
        if (['cml.test', 'ref.test'].includes(url.hostname) && url.port === String(port)) return req.continue();
        env.blocked.push(req.url());
        return req.abort();
      });
      await navigate(env, origin + '/');
      await env.page.$eval('#privacy-test-event', button => button.click());
      await sleep(500);
      const events = env.counts.filter(c => c.params.e);
      record(`${transport} events positive control (no_events removed)`, 'click sends an event count',
        { counts: env.counts }, events.length === 1, false);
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
