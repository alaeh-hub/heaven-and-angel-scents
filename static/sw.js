/* Service worker: caches static files only; pages and data always hit the network. */
const CACHE_PREFIX = 'ha-static-';
const CACHE = CACHE_PREFIX + 'v20';

self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith(CACHE_PREFIX) && k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function offlinePage() {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#eef3f8">
<title>You are offline</title>
<style>
:root{--bg:#eef3f8;--ink:#14213a;--soft:#52607a;--accent:#2f62e0;--tint:#dbe6fb;--tint2:#c6d7f7;--line:#d3deee;--ok:#1f8a5b;--bad:#d2553f}
@media (prefers-color-scheme:dark){:root{--bg:#0e1626;--ink:#eaf0fb;--soft:#9fb0cc;--accent:#6e9cff;--tint:#16233d;--tint2:#1d2f52;--line:#24365a;--ok:#5fcf9b;--bad:#ff8c76}}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;position:relative;overflow:hidden;display:grid;place-items:center;padding:1.5rem;background:var(--bg);color:var(--ink);
font:16px/1.55 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
.shape{position:absolute;border-radius:50%;pointer-events:none}
.s1{width:34rem;height:34rem;top:-14rem;right:-10rem;background:var(--tint)}
.s2{width:22rem;height:22rem;bottom:-9rem;left:-7rem;background:var(--tint2)}
.s3{width:9rem;height:9rem;bottom:14%;right:12%;border:1.5rem solid var(--tint2);background:transparent}
main{position:relative;width:100%;max-width:27rem;text-align:center;animation:in .45s ease-out}
@keyframes in{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
.art{width:9rem;height:9rem;margin:0 auto 1.5rem}
.brand{margin:0 0 .6rem;font-size:.72rem;font-weight:700;letter-spacing:.16em;text-transform:uppercase;color:var(--accent)}
h1{margin:0 0 .6rem;font-size:1.9rem;line-height:1.15;letter-spacing:-.01em}
.lead{margin:0 auto;max-width:21rem;color:var(--soft)}
ol{margin:1.75rem 0;padding:0;list-style:none;display:grid;gap:.6rem;text-align:left}
li{display:flex;align-items:center;gap:.8rem;padding:.7rem .9rem;border-radius:.75rem;background:color-mix(in srgb,var(--tint) 70%,transparent);font-size:.92rem}
li b{flex:none;display:grid;place-items:center;width:1.6rem;height:1.6rem;border-radius:50%;background:var(--accent);color:var(--bg);font-size:.8rem}
button{width:100%;padding:.85rem 1rem;border:0;border-radius:.75rem;background:var(--accent);color:#fff;font:inherit;font-weight:600;cursor:pointer;transition:transform .12s,filter .12s}
@media (prefers-color-scheme:dark){button{color:#0e1626}}
button:hover{filter:brightness(1.08)}button:active{transform:scale(.985)}
button:focus-visible{outline:3px solid var(--ink);outline-offset:3px}
button[disabled]{opacity:.7;cursor:progress}
.status{display:flex;align-items:center;justify-content:center;gap:.5rem;margin-top:1rem;min-height:1.4rem;font-size:.86rem;color:var(--soft)}
.dot{width:.6rem;height:.6rem;border-radius:50%;background:var(--bad)}
.status.checking .dot{background:var(--accent);animation:pulse 1s ease-in-out infinite}
.status.back .dot{background:var(--ok)}
@keyframes pulse{50%{opacity:.25}}
@media (prefers-reduced-motion:reduce){main,.status .dot{animation:none}}
</style></head><body>
<span class="shape s1"></span><span class="shape s2"></span><span class="shape s3"></span>
<main>
<svg class="art" viewBox="0 0 160 160" role="img" aria-label="No connection">
<circle cx="80" cy="80" r="76" fill="var(--tint2)"/>
<circle cx="80" cy="80" r="56" fill="var(--bg)"/>
<g fill="none" stroke="var(--accent)" stroke-width="7" stroke-linecap="round">
<path d="M46 68a48 48 0 0 1 68 0"/><path d="M58 80a31 31 0 0 1 44 0"/><path d="M70 92a14 14 0 0 1 20 0"/>
</g>
<circle cx="80" cy="106" r="5" fill="var(--accent)"/>
<path d="M44 128L118 36" stroke="var(--bad)" stroke-width="8" stroke-linecap="round"/>
</svg>
<p class="brand">Heaven &amp; Angel Scents</p>
<h1>You are offline</h1>
<p class="lead">We can't reach the server, so your records can't load right now.</p>
<ol>
<li><b>1</b>Check your Wi-Fi or mobile data.</li>
<li><b>2</b>Anything you already saved is safe. A form in progress may need sending again.</li>
<li><b>3</b>This page reloads by itself once you are back online.</li>
</ol>
<button type="button" id="retry">Try again</button>
<div class="status" id="status" role="status" aria-live="polite"><span class="dot"></span><span id="msg">No connection</span></div>
</main>
<script>
(function () {
  var btn = document.getElementById('retry'), box = document.getElementById('status'), msg = document.getElementById('msg');
  var busy = false;
  function show(cls, text) { box.className = 'status ' + cls; msg.textContent = text; }
  function check() {
    if (busy) return;
    busy = true; btn.disabled = true; show('checking', 'Checking the connection...');
    fetch(location.href, { method: 'HEAD', cache: 'no-store' })
      .then(function (r) {
        if (r.status === 503) throw new Error('still offline');
        show('back', 'Back online. Loading...'); location.reload();
      })
      .catch(function () { show('', 'Still offline. We will keep trying.'); busy = false; btn.disabled = false; });
  }
  btn.addEventListener('click', check);
  window.addEventListener('online', check);
  setInterval(function () { if (navigator.onLine !== false) check(); }, 8000);
})();
</script>
</body></html>`;
  return new Response(html, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // Range requests (video/audio, 206) can't be cached; let the browser handle them.
  if (req.headers.has('range')) return;

  if (req.mode === 'navigate') {
    event.respondWith(fetch(req).catch(offlinePage));
    return;
  }

  if (url.pathname.startsWith('/static/') && !url.pathname.startsWith('/static/uploads/')) {
    const cachePromise = caches.open(CACHE);
    const networkPromise = fetch(req);
    const refresh = cachePromise.then((cache) =>
      networkPromise.then((res) => {
        // Only whole, successful responses are cacheable (not 206 partials).
        if (res && res.status === 200) {
          return cache.put(req, res.clone()).then(() => res);
        }
        return res;
      })
    );
    event.waitUntil(refresh.catch((err) => {
      console.warn('[pwa] Static asset cache refresh failed:', err);
    }));
    event.respondWith(
      cachePromise.then((cache) => cache.match(req))
        .then((hit) => hit || networkPromise)
    );
  }
});
