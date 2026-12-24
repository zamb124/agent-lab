/** Real service worker, CacheStorage and module loader. No production traffic. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { build, buildSync } from 'esbuild';
import { chromium, webkit } from 'playwright';
import { writeUiRelease } from '../../scripts/build/ui-release.ts';

const worker = await build({ entryPoints: ['core/frontend/static/lib/pwa/sw.ts'], bundle: true, write: false });
const base = '/flows/static/';
const path = base + 'ui-release.json';

function release(version: number) {
    const dir = mkdtempSync(join(tmpdir(), 'linnex-release-'));
    try {
        const resources = {
            'index.js': `import { value } from './common.js'; window.rendered = value + ${version};
                window.lazy = () => import('./lazy.js');`,
            'common.js': 'export const value = 10;',
            'lazy.js': "export { value } from './common.js';",
            'theme.css': 'body { color: green }',
        };
        for (const [file, body] of Object.entries(resources)) writeFileSync(join(dir, file), body);
        writeFileSync(join(dir, 'index.html'), `<!doctype html><head><link rel="stylesheet" href="${base}theme.css"></head>
            <body><script type="module" src="${base}index.js"></script></body>`);
        const { metafile } = buildSync({
            absWorkingDir: dir, entryPoints: ['index.js'], outdir: dir, allowOverwrite: true,
            chunkNames: '[name]', format: 'esm', bundle: true, splitting: true, metafile: true,
        });
        writeUiRelease({ root: dir, dist: dir, embedDist: dir }, metafile);
        const json = readFileSync(join(dir, 'ui-release.json'), 'utf8');
        const id = createHash('sha256').update(json).digest('hex');
        const html = readFileSync(join(dir, 'index.html'), 'utf8');
        assert.ok(html.includes('data-release="' + id + '"'));
        const manifest = JSON.parse(json);
        assert.deepEqual(manifest.startup, ['chunk.js', 'index.js', 'theme.css'].map(file => base + file));
        const files: Record<string, string> = { 'ui-release.json': json };
        for (const url of Object.keys(manifest.files)) {
            const file = url.slice(base.length);
            files[file] = readFileSync(join(dir, file), 'utf8');
        }
        return { id, html, resources: files };
    } finally {
        rmSync(dir, { recursive: true, force: true });
    }
}

for (const engine of [chromium, webkit]) {
    test(engine.name() + ' — cold start, cache hit, failed release, delta update and rollback', async t => {
        const requests: string[] = [];
        const first = release(1);
        let live = first;
        let corrupt = false;
        let missing = false;
        const server = createServer((req, res) => {
            const url = new URL(req.url!, 'http://localhost').pathname;
            requests.push(url);
            const file = url.slice(base.length);
            if (missing && file === 'lazy.js') {
                res.writeHead(404, { 'cache-control': 'public, max-age=3600' }).end();
                return;
            }
            const body = url === '/' ? live.html : url === '/sw.js' ? worker.outputFiles[0].text
                : url === '/api/private' ? 'secret' : url.startsWith(base) ? live.resources[file] : null;
            res.writeHead(body ? 200 : 404, {
                'content-type': url.endsWith('.js') ? 'text/javascript' : url.endsWith('.css') ? 'text/css'
                    : url.endsWith('.json') ? 'application/json' : 'text/html',
                'cache-control': file === 'chunk.js' ? 'private, max-age=60, must-revalidate'
                    : url.startsWith(base) ? 'no-cache' : 'no-store',
            });
            res.end(corrupt && file === 'index.js' ? 'throw new Error("broken")' : body);
        });
        await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
        t.after(() => server.close());
        const browser = await engine.launch();
        t.after(() => browser.close());
        const page = await browser.newPage();
        const address = server.address();
        assert.ok(address && typeof address === 'object');
        const origin = 'http://127.0.0.1:' + address.port;
        const warm = (revision: string, prefetch = true) => page.evaluate(async data => {
            const registration = await navigator.serviceWorker.ready;
            const { port1, port2 } = new MessageChannel();
            return new Promise<void>((resolve, reject) => {
                const timer = setTimeout(() => reject(new Error('Worker did not respond')), 15000);
                port1.onmessage = () => { clearTimeout(timer); port1.close(); resolve(); };
                registration.active!.postMessage(data, [port2]);
            });
        }, { type: 'linnex-ui-warm', path, revision, prefetch });
        const ready = async (id: string, complete = true) => {
            assert.equal(await page.evaluate(async id => {
                const stored = await (await caches.open('linnex-ui-releases-v1')).match('/__linnex_ui/' + id);
                return stored && (await stored.json()).complete;
            }, id), complete);
        };
        const load = async (expected: number) => {
            requests.length = 0;
            await page.goto(origin);
            assert.equal(await page.evaluate(() => Reflect.get(window, 'rendered')), expected);
            assert.equal(await page.evaluate(async () => (await Reflect.get(window, 'lazy')()).value), 10);
            assert.deepEqual(requests.filter(url => url.startsWith(base)), []);
        };
        await page.goto(origin);
        assert.equal(await page.evaluate(() => Reflect.get(window, 'rendered')), 11);
        await page.evaluate(async () => { await navigator.serviceWorker.register('/sw.js?native=1'); });
        await warm(first.id, false);
        await ready(first.id, false);
        assert.ok(!requests.includes(base + 'lazy.js'));
        // A failed rollout must not poison future warmups until the HTTP cache expires.
        missing = true;
        await warm(first.id);
        await ready(first.id, false);
        missing = false;
        await warm(first.id);
        await ready(first.id);
        await load(11);
        await page.evaluate(async () => {
            await fetch('/api/private');
            await fetch('/flows/static/index.js?user=1');
            await fetch('/flows/static/index.js', { headers: { Authorization: 'Bearer test' } });
        });
        assert.equal(requests.filter(url => url === base + 'index.js').length, 2);
        assert.ok(requests.includes('/api/private'));
        assert.equal(await page.evaluate(async () => Boolean(await caches.match('/api/private'))), false);

        live = release(2);
        corrupt = true;
        requests.length = 0;
        await warm('');
        assert.ok(requests.includes(base + 'index.js'));
        assert.equal(await page.evaluate(async id => Boolean(await caches.match('/__linnex_ui/' + id)), live.id), false);
        assert.equal(await page.evaluate(async () => (await fetch('/flows/static/index.js')).text()), first.resources['index.js']);
        corrupt = false;
        requests.length = 0;
        await warm('');
        await ready(live.id);
        assert.deepEqual([...new Set(requests.filter(url => url.startsWith(base)))].sort(), [base + 'index.js', path]);
        assert.equal(await page.evaluate(() => Reflect.get(window, 'rendered')), 11);
        await load(12);
        const second = live;
        live = first;
        await load(11);
        live = release(3);
        await warm('');
        await ready(live.id);
        await ready(second.id);
        assert.equal(await page.evaluate(async id => Boolean(await caches.match('/__linnex_ui/' + id)), first.id), false);
        await load(13);
        // When storage has been evicted, normal HTTPS loading must still work and refill the cache.
        await page.evaluate(() => caches.delete('linnex-ui-files-v1'));
        requests.length = 0;
        await page.goto(origin);
        assert.equal(await page.evaluate(() => Reflect.get(window, 'rendered')), 13);
        assert.ok(requests.includes(base + 'index.js'));
        await warm(live.id);
        await load(13);
    });
}

test('release hashes the shared module from its own build', t => {
    const root = mkdtempSync(join(tmpdir(), 'linnex-isolated-'));
    t.after(() => rmSync(root, { recursive: true, force: true }));
    const embedDist = mkdtempSync(join(root, 'embed-'));
    const url = '/static/core/lib/shared.js';
    const code = 'export const value = 42;';
    writeFileSync(join(embedDist, 'shared.js'), code);
    writeFileSync(join(root, 'index.js'), '');
    writeFileSync(join(root, 'index.html'), `<head></head><script src="${base}index.js"></script><script src="${url}"></script>`);
    writeUiRelease({ root, dist: root, embedDist }, { inputs: {}, outputs: {} });
    const manifest = JSON.parse(readFileSync(join(root, 'ui-release.json'), 'utf8'));
    assert.ok(manifest.startup.includes(url));
    assert.equal(manifest.files[url], createHash('sha256').update(code).digest('hex'));
});

test('startup budget counts imports once per entry and excludes lazy views', t => {
    const dir = mkdtempSync(join(tmpdir(), 'linnex-startup-'));
    t.after(() => rmSync(dir, { recursive: true, force: true }));
    writeFileSync(join(dir, 'index.html'), `<head></head><script src="${base}index.js"></script>`);
    const modules = {
        'index.js': "import './app.js'; import './shared.js'; import('./editor.js');",
        'app.js': "import './shared.js'; console.log('app');",
        'launch.js': "import './shared.js'; console.log('launch');",
        'shared.js': "console.log('shared');",
        'editor.js': "console.log('editor');",
    };
    for (const [name, code] of Object.entries(modules)) writeFileSync(join(dir, name), code);
    const { metafile } = buildSync({
        absWorkingDir: dir, entryPoints: ['index.js', 'launch.js'], outdir: dir, allowOverwrite: true,
        chunkNames: '[name]', format: 'esm', bundle: true, splitting: true, metafile: true,
    });
    const sizes = writeUiRelease({ root: dir, dist: dir, embedDist: dir }, metafile);
    const bytes = (name: string) => readFileSync(join(dir, name)).length;
    for (const entry of ['index.js', 'launch.js']) assert.equal(sizes.get(entry), bytes(entry) + bytes('chunk.js'));
    const manifest = JSON.parse(readFileSync(join(dir, 'ui-release.json'), 'utf8'));
    assert.deepEqual(manifest.startup, ['chunk.js', 'index.js', 'launch.js'].map(name => base + name));
    assert.ok(manifest.direct.includes(base + 'launch.js'));
});

for (const [engine, aurora] of [[chromium, false], [webkit, false], [chromium, true]] as const) {
    const name = engine.name() + (aurora ? ' (Aurora UA, no Capacitor)' : '');
    test(name + ' — native launcher, session handoff and explicit links', async t => {
        const dir = mkdtempSync(join(tmpdir(), 'linnex-launch-'));
        t.after(() => rmSync(dir, { recursive: true, force: true }));
        const result = await build({
            entryPoints: {
                launch: 'apps/frontend/ui/launch.ts',
                index: 'core/frontend/static/lib/events/effects/auth-session.ts',
                auth: 'core/frontend/static/lib/events/effects/auth.effect.ts',
            },
            bundle: true, format: 'esm', splitting: true, write: false, outdir: dir,
            alias: { '@platform/lib': join(process.cwd(), 'core/frontend/static/lib') },
        });
        const files = new Map(result.outputFiles.map(file => [file.path.slice(dir.length), file.text]));
        const browser = await engine.launch();
        t.after(() => browser.close());
        const page = await browser.newPage(aurora ? {
            userAgent: 'Mozilla/5.0 Linnex/1 LinnexProduct/agents LinnexAurora/1',
        } : {});
        const host = aurora ? 'linnex.io' : 'lvh.me:19483';
        const apex = 'https://' + host;
        const tenant = 'https://team.' + host;
        const login = apex + '/login#linnex-resume';
        const dashboard = tenant + '/dashboard#linnex-resume';
        const agents = apex + '/login?redirect_uri=' + encodeURIComponent(apex + '/flows/') + '#linnex-resume';
        const demo = 'https://demo.' + host;
        const demoLogin = '/frontend/api/auth/login/demo';
        let status = 200;
        let company: string | null = 'team';
        const calls: string[] = [];
        const errors: string[] = [];
        page.on('pageerror', error => errors.push(error.message));
        await page.route('**/*', async route => {
            const url = new URL(route.request().url());
            const file = files.get(url.pathname);
            if (file) {
                if (url.pathname === '/index.js') calls.push(url.pathname + url.search);
                return route.fulfill({ contentType: 'text/javascript', body: file + (url.pathname === '/index.js' ? `
                    const state = await loadSession('/frontend', error => { throw error; }).catch(error => error.status);
                    document.title = String(state.user?.user_id ?? state);
                ` : '') });
            }
            if (url.pathname === demoLogin) {
                calls.push(route.request().method() + ' ' + demoLogin);
                return route.fulfill({ json: { success: true, redirect_url: demo + '/dashboard' } });
            }
            if (url.pathname === '/frontend/api/auth/me') {
                calls.push(url.pathname + url.search);
                return route.fulfill({ status, json: { user_id: 'alice', company_id: company, subdomain: company, can_admin: true } });
            }
            if (url.origin === demo || url.pathname === '/flows/' || url.pathname === '/select-company') {
                return route.fulfill({ contentType: 'text/html', body: '<title>arrived</title>' });
            }
            return route.fulfill({ contentType: 'text/html', body: `
                <script>
                    if (${aurora}) window.__PLATFORM_BRAND__ = {
                        baseDomain: '${host}', supportedDomains: ['${host}'], apexOrigin: '${apex}',
                        isProduction: true, portSuffix: '', protocol: 'https',
                    };
                    else window.Capacitor = { PluginHeaders: [{ name: 'LinnexShell', methods: [] }] };
                    localStorage.setItem('platform:core:flow_ui.mobile_chat', JSON.stringify({
                        userId: 'alice', companyId: 'team', flowId: 'f', branchId: 'b', contextId: 'c'
                    }));
                </script><script type="module" src="/launch.js?lx=sample"></script>` });
        });
        const run = async (url: string, title: string, expected: string[]) => {
            calls.length = 0;
            if (page.url() === url) await page.reload({ waitUntil: 'commit' });
            else await page.goto(url, { waitUntil: 'commit' });
            await page.waitForFunction(title => document.title === title, title, { timeout: 5000 }).catch(async error => {
                throw new Error(JSON.stringify({ url: page.url(), title: await page.title(), errors, calls }), { cause: error });
            });
            assert.deepEqual(errors, []);
            assert.deepEqual(calls, expected);
        };
        const me = '/frontend/api/auth/me';
        const launch = me + '?view=launch';
        const app = '/index.js?lx=sample';
        await run(login, 'arrived', [launch, me]);
        assert.equal(page.url(), tenant + '/flows/#linnex-resume');
        await run(agents, 'arrived', [launch]);
        assert.equal(page.url(), tenant + '/flows/#linnex-resume');
        company = 'another';
        await run(dashboard, 'alice', [me, app]);
        await run(tenant + '/dashboard?explicit=1', 'alice', [app, me]);
        company = null;
        await run(login, 'arrived', [launch]);
        assert.equal(page.url(), apex + '/select-company');
        status = 401;
        for (const [entry, target] of [[login, '/dashboard'], [agents, '/flows/#linnex-resume']] as const) {
            await run(entry, '401', [launch, app]);
            await page.evaluate(async () => {
                const modulePath = '/auth.js';
                const { createAuthEffect, CoreAuthEvents } = await import(modulePath);
                const effect = createAuthEffect({ baseUrl: '/frontend' });
                await effect({
                    id: 'test', type: CoreAuthEvents.DEMO_LOGIN_REQUESTED,
                    payload: { email: 'demo@example.test', password: 'fixture' },
                }, { dispatch() {} });
            });
            await page.waitForURL(demo + target, { timeout: 8000 });
            assert.deepEqual(calls, [launch, app, 'POST ' + demoLogin]);
        }
        status = 503;
        await run(login, '503', [launch, app]);
    });
}
