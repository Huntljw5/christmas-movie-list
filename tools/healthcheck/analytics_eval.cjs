// Exact analytics contract for the browser checks (fix round 3).
// Pure functions, no browser needed, so they can be unit-tested directly.
"use strict";

// Decode one GoatCounter count request. Parameters may travel in the URL query
// (GET image / sendBeacon with the query URL) or in a POST body (sendBeacon,
// fetch). Both are read; the body wins only for keys missing from the query.
function decodeCountRequest(req) {
  const url = new URL(req.url);
  const query = url.searchParams;
  let body = null;
  const raw = req.postData;
  if (typeof raw === "string" && raw.length) {
    const trimmed = raw.trim();
    if (trimmed.startsWith("{")) {
      try {
        const obj = JSON.parse(trimmed);
        body = new URLSearchParams();
        for (const [k, v] of Object.entries(obj)) if (v !== null && v !== undefined) body.set(k, String(v));
      } catch { body = null; }
    }
    if (!body) body = new URLSearchParams(trimmed.replace(/^\?/, ""));
  }
  const pick = (k) => (query.has(k) ? query.get(k) : body && body.has(k) ? body.get(k) : null);
  return {
    method: (req.method || "GET").toUpperCase(),
    p: pick("p"),
    q: pick("q"),
    r: pick("r"),
    referer: (req.headers && req.headers.referer) || "",
    rawUrl: req.url,
    rawBody: typeof raw === "string" ? raw : "",
  };
}

function expectedQuery(route) {
  const i = route.indexOf("?");
  return i < 0 ? "" : route.slice(i);
}

// route: requested path+query. expectCount: whether Option A counts this route.
// expectedP: the exact counted path for a counted route.
function evaluateAnalytics(route, expectCount, expectedP, counts, loaderReqs, mark) {
  const problems = [];
  const decoded = counts.map(decodeCountRequest);
  const all = JSON.stringify([decoded, loaderReqs]);
  if (mark && all.includes(mark)) problems.push("synthetic marker leaked");
  for (const c of decoded) {
    if ((c.r && /[?#]/.test(c.r)) || (c.referer && /[?#]/.test(c.referer))) problems.push("referrer carries a query or fragment");
    if (/utm_source|card=|SYNTH/.test(c.p || "") || /utm_source|card=|SYNTH/.test(c.q || "")) problems.push("query leaked into counted path or q");
  }
  for (const l of loaderReqs) if (l.referer && /[?#]/.test(l.referer)) problems.push("loader referrer carries a query or fragment");
  const n = decoded.length;
  let status = "PASS";
  if (!expectCount) {
    if (n !== 0) problems.push("expected no count under fail-closed policy, but the page sent analytics");
  } else {
    if (n === 0) status = "WARN";
    if (n > 1) problems.push("expected exactly one count, got " + n);
    const wantQ = expectedQuery(route);
    for (const c of decoded) {
      if (c.p !== expectedP) problems.push("counted path " + JSON.stringify(c.p) + " is not the expected " + JSON.stringify(expectedP));
      const q = c.q === null ? "" : c.q;
      if (q !== wantQ) problems.push("payload q " + JSON.stringify(c.q) + " is not the expected " + JSON.stringify(wantQ));
      if (c.r) problems.push("payload r is not empty: " + JSON.stringify(c.r));
    }
  }
  if (problems.length) status = "FAIL";
  return {
    status,
    decoded,
    note: (n === 0 && expectCount && status === "WARN" ? " expected one count" : "") +
      (problems.length ? " " + [...new Set(problems)].join("; ") : ""),
  };
}

module.exports = { decodeCountRequest, evaluateAnalytics, expectedQuery };
