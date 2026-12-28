// Renders the hero animation to static/video/hero-*.mp4 and its last frame to static/img/scene/hero-still.webp.
// Run after changing the scene or a label: npm run render:hero (needs ffmpeg, and Edge or Chrome).
import { spawn, spawnSync } from 'node:child_process';
import { createReadStream, existsSync, mkdtempSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, normalize, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const FPS = 60;
const SECONDS = 11; // the ease-out is finished by then
const SIZE = 1600; // drawn larger than the files, which smooths edges
const SIZES = [1440, 1080];
const CRF = '18'; // visually lossless

const site = fileURLToPath(new URL('..', import.meta.url));
const root = join(site, '..');
const BROWSER = process.env.BROWSER_PATH || [
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  '/usr/bin/google-chrome',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
].find((p) => existsSync(p));
if (!BROWSER) throw new Error('Set BROWSER_PATH to Edge or Chrome.');
if (spawnSync('ffmpeg', ['-version']).status !== 0) throw new Error('ffmpeg is not on PATH.');

// The scene loads its labels from /static, which Flask serves in the real site.
const statics = {
  name: 'static-files',
  configureServer(server) {
    server.middlewares.use('/static', (req, res, next) => {
      const base = join(root, 'static') + sep;
      const file = normalize(join(base, decodeURIComponent(req.url.split('?')[0])));
      if (!file.startsWith(base) || !existsSync(file) || !statSync(file).isFile()) return next();
      res.setHeader('Content-Type', 'image/webp');
      createReadStream(file).pipe(res);
      return undefined;
    });
  },
};
const server = await createServer({ configFile: false, root: site, logLevel: 'error', plugins: [statics], server: { port: 5188 } });
await server.listen();

const profile = mkdtempSync(join(tmpdir(), 'hero-'));
const browser = spawn(BROWSER, ['--headless=new', '--remote-debugging-port=9334', `--user-data-dir=${profile}`,
  '--ignore-gpu-blocklist', '--enable-gpu', 'about:blank']);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let target;
for (let i = 0; i < 60 && !target; i += 1) {
  await sleep(250);
  try { target = (await (await fetch('http://127.0.0.1:9334/json')).json()).find((t) => t.type === 'page'); } catch { /* not up yet */ }
}
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((r) => { ws.onopen = r; });
let id = 0;
const waiting = new Map();
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  if (d.method === 'Runtime.exceptionThrown') console.error(d.params.exceptionDetails.exception?.description);
  waiting.get(d.id)?.(d.result);
};
const send = (method, params = {}) => new Promise((r) => {
  id += 1;
  waiting.set(id, r);
  ws.send(JSON.stringify({ id, method, params }));
});
const js = async (expression) => {
  const out = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (out.exceptionDetails) throw new Error(out.exceptionDetails.exception?.description || expression);
  return out.result.value;
};

// BT.709 limited range, tagged, so pure black stays pure black against the page.
const tags = ['-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv'];
const encoders = SIZES.map((size) => spawn('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', String(FPS), '-i', '-',
  '-vf', `scale=${size}:${size}:flags=lanczos:out_color_matrix=bt709:out_range=tv,format=yuv420p`,
  '-c:v', 'libx264', '-preset', 'slow', '-crf', CRF, '-g', String(FPS / 2), '-movflags', '+faststart', ...tags,
  join(root, 'static', 'video', `hero-${size}.mp4`)], { stdio: ['pipe', 'inherit', 'inherit'] }));

try {
  await send('Runtime.enable');
  await send('Page.enable');
  await send('Page.navigate', { url: `http://localhost:5188/render/hero.html?size=${SIZE}` });
  for (let i = 0; i < 120 && !(await js('!!window.ready')); i += 1) await sleep(500);
  await js('window.ready');
  const total = SECONDS * FPS;
  let png;
  for (let n = 0; n < total; n += 1) {
    png = Buffer.from(await js(`window.frame(${n / FPS}, ${n === total - 1})`), 'base64');
    for (const e of encoders) if (!e.stdin.write(png)) await new Promise((r) => e.stdin.once('drain', r));
    if (n % FPS === 0) console.log(`frame ${n}/${total}`);
  }
  spawnSync('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-i', '-', '-vf', 'scale=1440:1440:flags=lanczos',
    '-quality', '95', join(root, 'static', 'img', 'scene', 'hero-still.webp')], { input: png, stdio: ['pipe', 'inherit', 'inherit'] });
  await Promise.all(encoders.map((e) => new Promise((r) => { e.on('close', r); e.stdin.end(); })));
} finally {
  ws.close();
  browser.kill();
  await server.close();
  await sleep(1000);
  try { rmSync(profile, { recursive: true, force: true }); } catch { /* the browser may still hold it */ }
}
