#!/usr/bin/env node
// Headless browser checks for the Christmas Movie Archive health checker.
// Serves --root on 127.0.0.1 inside the caller's network namespace, drives system
// Chrome (sandbox on), intercepts GoatCounter so no count leaves the machine, and
// prints one JSON document. Synthetic data only; never reads real visitor storage.
"use strict";
const fs = require("fs");
const path = require("path");
const http = require("http");
const crypto = require("crypto");
const puppeteer = require("puppeteer-core");

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : fallback;
}
const ROOT = path.resolve(arg("--root", "."));
const CHROME = process.env.CHROME_PATH || "/usr/bin/google-chrome";
const COUNT_JS = arg("--count-js", process.env.COUNT_JS_PATH || "");
const COUNT_JS_SHA = "792b7abd26c1fb6ae62906833e09a301251e2641816e69e4f95aba518f3fe3f0";
const MARK = "SYNTHMARK123";

const MIME = { ".html": "text/html; charset=utf-8", ".js": "application/javascript", ".json": "application/json",
  ".png": "image/png", ".svg": "image/svg+xml", ".css": "text/css" };

function serve(root) {
  const server = http.createServer((req, res) => {
    let p = decodeURIComponent(new URL(req.url, "http://x").pathname);
    if (p.endsWith("/")) p += "index.html";
    const file = path.join(root, path.normalize(p));
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      res.writeHead(404); res.end("not found"); return;
    }
    res.writeHead(200, { "Content-Type": MIME[path.extname(file)] || "application/octet-stream" });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server)));
}

const stateFn = () => {
  const vis = (el) => !!el && !el.hidden && getComputedStyle(el).display !== "none";
  return {
    debateVisible: vis(document.querySelector("#debateShelf")),
    uncutVisible: vis(document.querySelector("#uncutWrap")),
    shelvesVisible: vis(document.querySelector("#shelvesWrap")),
    countdownVisible: vis(document.querySelector("#countdownWrap")),
    highlighted: [...document.querySelectorAll(".deb-card.is-highlighted")].map((e) => e.id),
    debateCards: document.querySelectorAll(".deb-card").length,
    pressed: [...document.querySelectorAll('#viewSwitch [aria-pressed="true"]')].map((e) => e.dataset.vtab),
    search: location.search,
    title: document.title,
  };
};

(async () => {
  const results = [];
  const add = (status, check, detail) => results.push({ status, check, detail });
  const data = JSON.parse(fs.readFileSync(path.join(ROOT, "data.json"), "utf8"));
  const cardIds = (data.debateCards || []).map((c) => c.id);
  let loader = null;
  if (COUNT_JS) {
    loader = fs.readFileSync(COUNT_JS);
    const sha = crypto.createHash("sha256").update(loader).digest("hex");
    if (sha !== COUNT_JS_SHA) {
      add("FAIL", "analytics", "local count.js digest " + sha + " does not match pinned " + COUNT_JS_SHA);
      loader = null;
    }
  }
  const server = await serve(ROOT);
  const base = "http://cml.test:" + server.address().port;
  const launchArgs = ["--host-resolver-rules=MAP cml.test 127.0.0.1, MAP gc.zgo.at 127.0.0.1, MAP christmasmoviearchive.goatcounter.com 127.0.0.1"];
  if (process.env.CHROME_NO_SANDBOX === "1") launchArgs.push("--no-sandbox");
  const browser = await puppeteer.launch({ executablePath: CHROME, headless: true, args: launchArgs });
  const version = await browser.version();

  async function open(url, opts = {}) {
    const ctx = await browser.createBrowserContext();
    const counts = [], loaderReqs = [], blocked = [];
    const page = await ctx.newPage();
    await page.setRequestInterception(true);
    page.on("request", (req) => {
      const u = req.url();
      const done = (fn) => fn().catch(() => {});
      if (/gc\.zgo\.at\/count\.js/.test(u)) {
        loaderReqs.push({ url: u, referer: req.headers()["referer"] || "" });
        if (loader) return done(() => req.respond({ status: 200, contentType: "application/javascript", body: loader }));
        return done(() => req.abort());
      }
      if (/goatcounter\.com\/count/.test(u)) {
        const x = new URL(u);
        counts.push({ p: x.searchParams.get("p"), q: x.searchParams.get("q"), r: x.searchParams.get("r"), referer: req.headers()["referer"] || "" });
        return done(() => req.respond({ status: 200, body: "" }));
      }
      if (/^https?:\/\/cml\.test[:/]/.test(u) || u.startsWith("data:") || u.startsWith("blob:")) return done(() => req.continue());
      blocked.push(u);
      return done(() => req.abort());
    });
    if (opts.storage) {
      await page.goto(base + "/index.html", { waitUntil: "load", timeout: 30000 }).catch((e) => console.error("goto", e.message));
      await page.evaluate((s) => {
        for (const [k, v] of Object.entries(s)) localStorage.setItem(k, v);
      }, opts.storage);
    }
    await page.goto(base + url, { waitUntil: "networkidle0", timeout: 30000 }).catch(() => {});
    await new Promise((r) => setTimeout(r, opts.wait || 1200));
    return { ctx, page, counts, loaderReqs, blocked };
  }

  try {
    // 1. Rendered routes.
    const routes = [
      ["/", (s) => !s.debateVisible && !s.uncutVisible && !s.shelvesVisible && !s.countdownVisible],
      ["/?view=debate", (s) => s.debateVisible && s.debateCards === cardIds.length],
      ["/?view=uncut", (s) => s.uncutVisible],
      ["/?view=uncut&col=1", (s) => s.uncutVisible],
      ["/?view=shelves", (s) => s.shelvesVisible],
      ["/?view=countdown", (s) => s.countdownVisible],
      ["/?tab=all&beyond=any", (s) => !s.debateVisible && !s.uncutVisible],
      ["/?tab=all&max=30&family=10&santa=1", (s) => !s.debateVisible && !s.uncutVisible],
    ];
    for (const [route, ok] of routes) {
      const t = await open(route);
      const s = await t.page.evaluate(stateFn);
      add(ok(s) ? "PASS" : "FAIL", "browser route", route + ": " + JSON.stringify({ debate: s.debateVisible, uncut: s.uncutVisible, shelves: s.shelvesVisible, countdown: s.countdownVisible, cards: s.debateCards }));
      await t.ctx.close();
    }
    for (const id of cardIds) {
      const t = await open("/?view=debate&card=" + encodeURIComponent(id));
      const s = await t.page.evaluate(stateFn);
      const want = "deb-" + id;
      const good = s.debateVisible && s.highlighted.length === 1 && s.highlighted[0] === want;
      add(good ? "PASS" : "FAIL", "browser card", "card " + id + ": highlighted " + JSON.stringify(s.highlighted));
      await t.ctx.close();
    }
    {
      const t = await open("/elf-bowling/");
      const info = await t.page.evaluate(() => ({ title: document.title, canvas: !!document.querySelector("canvas"), len: document.body ? document.body.innerHTML.length : 0 }));
      add(/elf/i.test(info.title) && info.len > 500 ? "PASS" : "FAIL", "browser route", "/elf-bowling/: " + JSON.stringify(info));
      await t.ctx.close();
    }
    // Wrong-page control: an unknown debate card must not highlight a card.
    {
      const t = await open("/?view=debate&card=" + encodeURIComponent("m:not-a-card:1900"));
      const s = await t.page.evaluate(stateFn);
      add(s.highlighted.length === 0 ? "PASS" : "FAIL", "browser card", "unknown card id highlighted " + JSON.stringify(s.highlighted));
      await t.ctx.close();
    }

    // 2. Query pollution: legacy doubled query should still land on the intended view.
    for (const route of ["/?view=debate?view=debate", "/?view=uncut?utm_source=" + MARK]) {
      const t = await open(route);
      const s = await t.page.evaluate(stateFn);
      const good = route.includes("debate") ? s.debateVisible : s.uncutVisible;
      add(good ? "PASS" : "WARN", "browser query", route.replace(MARK, "<marker>") + ": rendered intended view = " + good + ", search " + s.search.replace(MARK, "<marker>"));
      await t.ctx.close();
    }

    // 3. Synthetic Saved/Watched backup: seed old-format storage, reload, export identity.
    {
      const ids = (data.items || []).slice(0, 3).map((i) => i.id);
      const storage = { ucml_watched_v1: JSON.stringify([ids[0]]), ucml_saved_v1: JSON.stringify([ids[1], ids[2]]) };
      const t = await open("/", { storage });
      const got = await t.page.evaluate(() => ({ w: localStorage.getItem("ucml_watched_v1"), s: localStorage.getItem("ucml_saved_v1") }));
      await t.page.reload({ waitUntil: "networkidle0" }).catch(() => {});
      const again = await t.page.evaluate(() => ({ w: localStorage.getItem("ucml_watched_v1"), s: localStorage.getItem("ucml_saved_v1") }));
      const same = (v, want) => { try { return JSON.stringify(JSON.parse(v).slice().sort()) === JSON.stringify(want.slice().sort()); } catch { return false; } };
      const good = same(got.w, [ids[0]]) && same(got.s, [ids[1], ids[2]]) && same(again.w, [ids[0]]) && same(again.s, [ids[1], ids[2]]);
      add(good ? "PASS" : "FAIL", "browser backup", "synthetic saved/watched survive load and reload with exact ids: " + good);
      await t.ctx.close();
    }

    // 4. Analytics: counted path, query and referrer must not carry synthetic markers or arbitrary queries.
    if (!loader) {
      add("SKIPPED", "browser analytics", "no verified local count.js supplied (COUNT_JS_PATH); analytics not verified");
    } else {
      const cases = [
        ["/", true], ["/?view=debate", true], ["/?view=countdown", true], ["/?view=shelves", true], ["/?view=uncut", true],
        ["/?view=debate&card=" + encodeURIComponent(cardIds[0]), false],
        ["/?utm_source=" + MARK, false], ["/?view=debate&utm_source=" + MARK, false],
        ["/?view=" + MARK, false], ["/elf-bowling/", true], ["/elf-bowling/?utm_source=" + MARK, false],
      ];
      for (const [route, expectCount] of cases) {
        const t = await open(route, { wait: 2000 });
        const leak = JSON.stringify([t.counts, t.loaderReqs]).includes(MARK);
        const queryInPath = t.counts.some((c) => c.p && /utm_source|card=|SYNTH/.test(c.p));
        const refLeak = t.counts.some((c) => (c.r && /[?#]/.test(c.r)) || (c.referer && /[?#]/.test(c.referer))) ||
          t.loaderReqs.some((c) => c.referer && /[?#]/.test(c.referer));
        const n = t.counts.length;
        const label = route.replace(MARK, "<marker>").replace(encodeURIComponent(cardIds[0]), "<card>");
        let status = "PASS", note = "";
        if (leak || queryInPath || refLeak) { status = "FAIL"; note = " marker/query leaked"; }
        else if (expectCount && n !== 1) { status = "WARN"; note = " expected one count"; }
        else if (!expectCount && n !== 0) { status = "FAIL"; note = " expected no count under fail-closed policy, but the page sent analytics"; }
        add(status, "browser analytics", label + ": counts=" + n + " loader=" + t.loaderReqs.length +
          " p=" + JSON.stringify(t.counts.map((c) => c.p)) + note);
        await t.ctx.close();
      }
    }
  } finally {
    await browser.close();
    server.close();
  }
  process.stdout.write(JSON.stringify({ browser: version, sandbox: process.env.CHROME_NO_SANDBOX !== "1", results }, null, 1) + "\n");
  process.exit(results.some((r) => r.status === "FAIL") ? 1 : 0);
})().catch((err) => {
  process.stdout.write(JSON.stringify({ error: String(err && err.stack || err), results: [] }) + "\n");
  process.exit(2);
});
