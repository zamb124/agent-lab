import { build } from 'esbuild';
import { chromium, webkit, type Page } from 'playwright';
import { execFileSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import type { listings } from './aso.ts';
import type { PlatformFlowUI } from '../../core/frontend/static/lib/flow-ui/components/platform-flow-ui.js';
import type { mount } from './aso-chat.ts';

declare const demo: { mount: typeof mount };

type Row = ReturnType<typeof listings>[number];
// Keep the iPad chat history timestamp identical across builds and CI time zones.
const demoTime = new Date('2026-01-15T10:30:00Z');
const devices = [
    { family: 'android', slot: 'phone', width: 432, height: 768, scale: 2.5 },
    { family: 'ios', slot: 'iphone-medium', width: 402, height: 874, scale: 3 },
    { family: 'ios', slot: 'iphone', width: 440, height: 956, scale: 3 },
    { family: 'ios', slot: 'ipad', width: 1032, height: 1376, scale: 2 },
] as const;

async function playArt(page: Page, out: string, { key, name }: Row) {
    const dir = join(out, key, 'play');
    const source = key === 'linnex' ? 'mobile/screens' : join('mobile/config', key);
    copyFileSync(join(source, 'play_icon_512.png'), join(dir, 'icon.png'));
    const logo = readFileSync(join(out, key, 'icon.svg')).toString('base64');
    await page.setContent(`<!doctype html><style>
        body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;gap:34px;
        background:radial-gradient(ellipse at 95% 120%,#694dcf,transparent 63%),
        radial-gradient(ellipse at 5% -30%,#234785,transparent 60%),#101027;color:#fff}
        img{width:194px;height:194px;filter:drop-shadow(0 0 28px #8a7cff48)}
        strong{font:700 80px/1 Arial,sans-serif;letter-spacing:-.05em;white-space:nowrap}
        </style><img src="data:image/svg+xml;base64,${logo}"><strong></strong>`);
    await page.evaluate(async title => {
        const label = document.querySelector('strong')!;
        label.textContent = title;
        await document.images[0]!.decode();
        if (label.offsetWidth > 570) label.style.fontSize = (80 * 570 / label.offsetWidth) + 'px';
    }, name);
    const png = await page.screenshot({ path: join(dir, 'feature.png') });
    if (png.readUInt32BE(16) !== 1024 || png.readUInt32BE(20) !== 500 || png[25] !== 2) {
        throw new Error(key + ' · Google Play требует обложку RGB 1024 × 500');
    }
}

async function capture(page: Page, row: Row, script: string, dest: string, width: number, height: number) {
    const { locale, shots } = row;
    const bundle = Object.fromEntries(['platform', 'flows', 'common'].map(ns =>
        [ns, JSON.parse(readFileSync(`core/i18n/translations/${locale}/${ns}.json`, 'utf8'))]));
    const errors: string[] = [];
    page.on('pageerror', err => errors.push(err.message));
    let question: string;
    let name: string;
    let theme: 'light' | 'dark';
    await page.route('**/*', route => {
        const path = new URL(route.request().url()).pathname;
        if (path === '/') return route.fulfill({ contentType: 'text/html', body: `<!doctype html>
            <html lang="${locale}" data-theme="${theme}" data-platform-theme-lock="${theme}"><meta name="viewport" content="width=device-width">
            <link rel="stylesheet" href="/static/core/assets/css/tokens.css">
            <body style="margin:0;background:var(--bg-primary);font-family:var(--font-sans)"></body></html>` });
        if (path.startsWith('/static/core/')) return route.fulfill({ path: 'core/frontend/static/' + path.slice(13) });
        if (path.endsWith('/i18n/' + locale)) return route.fulfill({ json: bundle });
        if (path.endsWith('/sessions/workspace')) {
            const { context_id, branch_id, flow_id } = route.request().postDataJSON();
            const item = { context_id, branch_id, flow_id, session_id: flow_id + ':' + context_id, user_id: 'demo',
                flow_name: name, first_message: question, last_activity: demoTime.toISOString(),
                project_id: null, match_task_id: null, snippet: null };
            return route.fulfill({ json: { projects: [], active_project_id: null,
                sessions: { items: [item], offset: 0, limit: 30, total: 1 } } });
        }
        if (path.endsWith('/interface')) return route.fulfill({ json: {
            flow_id: 'demo', branch_id: 'default', flow_identity: { title: name, image_url: null },
            viewer: { can_interact: true, can_share: false, auth_mode: 'platform' },
            capabilities: { cancel: true, voice: true, files: true }, look: null,
            document: { start_page_id: 'p', pages: [{ page_id: 'p', title: name, blocks: [
                { type: 'conversation', block_id: 'conversation', settings: {} },
            ] }] },
        } });
        return route.abort();
    });
    mkdirSync(dest, { recursive: true });
    for (const [index, shot] of shots.entries()) {
        name = shot[0]!;
        question = shot[1]!;
        theme = index % 2 ? 'light' : 'dark';
        await page.emulateMedia({ colorScheme: theme });
        await page.goto('https://demo.test/');
        await page.addScriptTag({ content: script });
        await page.evaluate(args => demo.mount(...args),
            [name, locale, bundle] as Parameters<typeof mount>);
        await page.locator('.greeting').waitFor();
        await page.locator('platform-flow-ui').evaluate((element, [question, answer]) => {
            const ui = element as PlatformFlowUI;
            ui.store.applyFrame({ result: { task: {
                id: 'turn', contextId: ui.contextId, status: { state: 'TASK_STATE_COMPLETED' },
                history: [{ role: 'ROLE_USER', taskId: 'turn', parts: [{ text: question }] }],
                artifacts: [{ artifactId: 'response', name: 'response', parts: [{ text: answer }] }],
            } } });
        }, shot.slice(1));
        await page.locator('.bubble').nth(1).waitFor();
        if (width === 2064) await page.locator('.session').first().waitFor();
        await page.evaluate(async () => { await document.fonts.ready; });
        const feed = await page.locator('.task-feed').boundingBox();
        for (const bubble of await page.locator('.bubble').all()) {
            const box = await bubble.boundingBox();
            if (!feed || !box || box.y < feed.y - 1 || box.y + box.height > feed.y + feed.height + 1) {
                throw new Error(dest + ' · диалог ' + (index + 1) + ' не помещается в кадр');
            }
        }
        if (errors.length) throw new Error(errors.join('\n'));
        const png = await page.screenshot({ path: join(dest, `0${index + 1}.png`), animations: 'disabled' });
        if (png.readUInt32BE(16) !== width || png.readUInt32BE(20) !== height) throw new Error(dest + ' · размер PNG');
    }
}

export async function screenshots(out: string, rows: Row[]) {
    const script = (await build({ entryPoints: ['mobile/scripts/aso-chat.ts'], bundle: true, write: false,
        tsconfig: 'tsconfig.json', loader: { '.css': 'text' }, format: 'iife', globalName: 'demo' })).outputFiles[0]!.text;
    for (const { family, slot, width, height, scale } of devices) {
        const selected = rows.filter(row => (row.store === 'apple') === (family === 'ios'));
        if (!selected.length) continue;
        const engine = family === 'ios' ? webkit : chromium;
        if (!existsSync(engine.executablePath())) {
            execFileSync('node_modules/.bin/playwright', ['install', engine.name()], { stdio: 'inherit' });
        }
        const browser = await engine.launch();
        try {
            if (slot === 'phone' && selected.some(r => r.store === 'play')) {
                const art = await browser.newPage({ viewport: { width: 1024, height: 500 } });
                for (const row of selected.filter(r => r.store === 'play' && r.locale === 'ru')) {
                    await playArt(art, out, row);
                }
                await art.close();
            }
            for (const row of new Map(selected.map(r => [r.key + '/' + r.locale, r])).values()) {
                const page = await browser.newPage({ locale: row.locale, timezoneId: 'UTC', isMobile: true, hasTouch: true,
                    deviceScaleFactor: scale, viewport: { width, height }, serviceWorkers: 'block' });
                page.setDefaultTimeout(10000);
                await page.clock.setFixedTime(demoTime);
                const path = join(row.key, 'screens', row.locale, slot);
                console.log(path);
                await capture(page, row, script, join(out, path), width * scale, height * scale);
                await page.close();
            }
        } finally { await browser.close(); }
    }
}
