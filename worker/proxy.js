// HLS proxy for the TV player. Only plays channels listed in channels.json (proxy: true);
// every rewritten child URL is HMAC-signed so the worker is not an open proxy.
const LIST = 'https://samirforwork1-debug.github.io/tv/channels.json';
const UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36';
const CORS = {'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': 'Range', 'Access-Control-Expose-Headers': 'Content-Length, Content-Range'};
let allow = null, allowAt = 0;

async function allowed(u, env, ctx) {
  if (!allow || Date.now() - allowAt > 600e3) {
    try {
      const d = await (await fetch(LIST, {cf: {cacheTtl: 300}})).json();
      allow = new Set(d.channels.map(c => c.url)); allowAt = Date.now();
    } catch (e) { if (!allow) allow = new Set(); }
  }
  return allow.has(u);
}

async function sign(u, key) {
  const k = await crypto.subtle.importKey('raw', new TextEncoder().encode(key), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  const s = await crypto.subtle.sign('HMAC', k, new TextEncoder().encode(u));
  return btoa(String.fromCharCode(...new Uint8Array(s).slice(0, 12))).replace(/[+/=]/g, c => ({'+': '-', '/': '_', '=': ''}[c]));
}

export default {
  async fetch(req, env, ctx) {
    if (req.method === 'OPTIONS') return new Response(null, {headers: CORS});
    const url = new URL(req.url);
    if (url.pathname !== '/p') return new Response('TV proxy', {headers: CORS});
    const u = url.searchParams.get('u') || '', s = url.searchParams.get('s') || '', k = url.searchParams.get('k') || '';
    if (!/^https?:\/\//.test(u)) return new Response('bad url', {status: 400, headers: CORS});
    const ok = (s && s === await sign(u, env.SECRET)) || (k && k === env.CHECK_KEY) || await allowed(u, env, ctx);
    if (!ok) return new Response('forbidden', {status: 403, headers: CORS});

    const h = {'User-Agent': UA, 'Accept': '*/*'};
    if (req.headers.get('Range')) h.Range = req.headers.get('Range');
    let r;
    // Workers cannot fetch bare IPs (error 1003): go through sslip.io, which resolves a.b.c.d.sslip.io to a.b.c.d
    const tu = new URL(u);
    if (/^\d+\.\d+\.\d+\.\d+$/.test(tu.hostname)) tu.hostname += '.sslip.io';
    try { r = await fetch(tu.href, {headers: h, redirect: 'follow'}); }
    catch (e) { return new Response('upstream error', {status: 502, headers: CORS}); }
    const final = (r.url || tu.href).replace(/(\d+\.\d+\.\d+\.\d+)\.sslip\.io/, '$1');
    const ct = r.headers.get('Content-Type') || '';
    const isList = /mpegurl/i.test(ct) || /\.m3u8?(\?|$)/i.test(new URL(final).pathname);
    if (isList && r.ok) {
      const text = await r.text();
      if (text.trimStart().startsWith('#EXTM3U')) {
        const base = url.origin + '/p?u=';
        const wrap = async x => { const abs = new URL(x, final).href; return base + encodeURIComponent(abs) + '&s=' + await sign(abs, env.SECRET); };
        const out = [];
        for (const line of text.split(/\r?\n/)) {
          const t = line.trim();
          if (!t) out.push(line);
          else if (t.startsWith('#')) {
            const m = line.match(/URI="([^"]+)"/);
            out.push(m ? line.replace(m[0], 'URI="' + await wrap(m[1]) + '"') : line);
          } else out.push(await wrap(t));
        }
        return new Response(out.join('\n'), {headers: {...CORS, 'Content-Type': 'application/vnd.apple.mpegurl', 'Cache-Control': 'no-cache'}});
      }
      return new Response(text, {status: r.status, headers: {...CORS, 'Content-Type': ct}});
    }
    const oh = new Headers(CORS);
    for (const n of ['Content-Type', 'Content-Length', 'Content-Range', 'Accept-Ranges']) if (r.headers.get(n)) oh.set(n, r.headers.get(n));
    return new Response(r.body, {status: r.status, headers: oh});
  }
};
