/// <reference types="node" />
import { existsSync, writeFileSync } from 'node:fs';
import { importMapsPlugin } from '@web/dev-server-import-maps';
import { esbuildPlugin } from '@web/dev-server-esbuild';
import { nodeResolvePlugin } from '@web/dev-server';
import type { Middleware } from '@web/dev-server-core';
import { SESSION_STATUS, type Reporter, type TestRunnerPlugin, type TestSession } from '@web/test-runner-core';
import { playwrightLauncher, PlaywrightLauncher } from '@web/test-runner-playwright';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { browserTestDevMiddleware } from './web-test-runner.middleware.ts';

const rootDir = path.dirname(fileURLToPath(import.meta.url));
const pageNavigationTimeoutMs = 120_000;
const litDevModeMessage =
    'Lit is in dev mode. Not recommended for production! See https://lit.dev/msg/dev-mode for more information.';

// Период миграции: спецификатор `./foo.js`, когда на диске только `foo.ts`.
// .js на диске выигрывает — свежий источник не подменяется.
// Отдача .ts-контента под .js URL — единое URL-пространство: иначе resolveImport
// esbuild-плагина внутри .ts переписывает specifier на .ts, и один модуль грузится
// под двум URL (.js и .ts) — двойная регистрация customElements.
const tsSiblingMiddleware: Middleware = async (ctx, next) => {
    const urlPath = decodeURIComponent(ctx.path);
    if (urlPath.endsWith('.js')) {
        const fsPath = path.join(rootDir, urlPath);
        const tsPath = fsPath.slice(0, -'.js'.length) + '.ts';
        if (!existsSync(fsPath) && existsSync(tsPath)) {
            ctx.path = urlPath.slice(0, -'.js'.length) + '.ts';
        }
    }
    return next();
};

// Симметрично middleware: гасим resolveImport плагина, который в .ts-файлах
// переписывает specifier `./x.js` → `./x.ts` — см. tsSiblingMiddleware.
// `delete` на инстансе не срабатывает — метод объявлен на прототипе класса;
// own-property undefined перекрывает вызов хука.
// Явный esnext: 'auto' резолвится в browserslist-дефолты (chrome64/safari11.1),
// а esbuild не даункомпилирует destructuring под них — трансформ .ts падает 500.
// Даункомпиляция не нужна — тесты идут только в свежем Playwright Chromium.
// Под es2022 esbuild срезает `with { type: 'json' }` — браузер тянет .json
// как JS-модуль и весь spec-файл падает на импорте.
const tsEsbuildPlugin = esbuildPlugin({ ts: true, target: 'esnext' });
(tsEsbuildPlugin as { resolveImport?: unknown }).resolveImport = undefined;

const platformLibSpecifier = '@platform/lib/';
const platformLibUrl = '/core/frontend/static/lib/';

// node-resolve с .ts в extensions тоже переписывает specifier `./x.js` → `./x.ts`
// для отсутствующего на диске .js — оборачиваем и возвращаем исходный specifier.
const tsNodeResolvePlugin = nodeResolvePlugin(rootDir, false);
const resolveImportOriginal = tsNodeResolvePlugin.resolveImport;
if (resolveImportOriginal === undefined) {
    throw new Error('web-test-runner: nodeResolvePlugin.resolveImport is required');
}
const resolveImport = resolveImportOriginal;
tsNodeResolvePlugin.resolveImport = async (args) => {
    // `import-map` параметр живёт только на script-src тестовой страницы:
    // spec-файл WTR тянет по `?wtr-session-id` без него, import-maps плагин
    // молчит, а node-resolve не знает префикс — резолвим сами под
    // tsSiblingMiddleware (`.js` URL обслуживает `.ts`-содержимое).
    if (args.source.startsWith(platformLibSpecifier)) {
        return `${platformLibUrl}${args.source.slice(platformLibSpecifier.length)}`;
    }
    // Use the installed engines' browser builds. Serving every source module separately
    // overwhelms the test server before the first canvas or SVG is ready.
    if (args.source === 'echarts' || args.source === 'mermaid') {
        return `/node_modules/${args.source}/dist/${args.source}.esm.min.mjs`;
    }
    const resolved = await resolveImport(args);
    if (
        typeof resolved === 'string'
        && args.source.endsWith('.js')
        && resolved.endsWith('.ts')
    ) {
        return args.source;
    }
    return resolved;
};

const receipt = process.env.WTR_RECEIPT;

async function traceSlowPage({ browser, id, testFile }: TestSession) {
    if (!(browser instanceof PlaywrightLauncher)) return;
    const label = `timing LIVE ${browser.name} ${path.relative(rootDir, testFile)}`;
    process.stdout.write(`${label} waiting for page\n`);
    try {
        const state = await browser.getPage(id).evaluate(() => {
            let completed = 0;
            let next: string | undefined;
            mocha.suite.eachTest(test => {
                if (test.state || test.pending) completed++;
                else next ??= test.fullTitle();
            });
            return { completed, total: mocha.suite.total(), next };
        });
        process.stdout.write(`${label} ${JSON.stringify(state)}\n`);
    } catch (error) {
        process.stdout.write(`${label} ${error instanceof Error ? error.name : 'unavailable'}\n`);
    }
}

const report: Reporter = {
    start({ sessions }) {
        // Пишем фазы сразу в browser.log / touch.log. После таймаута итогового receipt может не быть.
        const start = performance.now();
        const timers = new Map<string, ReturnType<typeof setTimeout>>();
        const trace = (session: TestSession) => {
            const { id, browser, testFile, status } = session;
            clearTimeout(timers.get(id));
            timers.delete(id);
            if (status === SESSION_STATUS.TEST_STARTED) {
                timers.set(id, setTimeout(() => void traceSlowPage(session), 10_000));
            }
            if (status === SESSION_STATUS.SCHEDULED) return;
            const elapsed = ((performance.now() - start) / 1000).toFixed(3);
            process.stdout.write(`timing ${elapsed}s ${browser.name} ${status} ${path.relative(rootDir, testFile)}\n`);
        };
        // Первая группа уже назначена к моменту подключения отчёта.
        for (const session of sessions.all()) trace(session);
        sessions.on('session-status-updated', trace);
    },
    onTestRunFinished({ sessions }) {
        if (!receipt) return;
        // Mocha replaces import exceptions with a generic error. Keep the
        // source location without dumping console arguments or URL parameters.
        for (const session of sessions) {
            if (session.passed || !session.errors.length) continue;
            const sources = new Set<string>();
            for (const entry of [...session.request404s, ...session.logs.flat()]) {
                const text = entry instanceof Error ? entry.stack ?? entry.message : entry;
                if (typeof text !== 'string') continue;
                for (const [source] of text.matchAll(/\b(?:apps|core|tests|node_modules|static)\/[\w./@-]+\.(?:[cm]?[jt]s|json|css)\b(?::\d+)*/g)) {
                    sources.add(source);
                }
            }
            if (sources.size) {
                process.stdout.write(`module trace ${session.browser.name} ${path.relative(rootDir, session.testFile)} ${[...sources].join(' ')}\n`);
            }
        }
        const results = sessions.map(({ testFile, browser, passed, errors, testResults }) => ({
            file: path.relative(rootDir, path.resolve(rootDir, testFile)),
            browser: browser.name.toLowerCase(),
            passed,
            errors,
            results: testResults,
        }));
        writeFileSync(receipt, JSON.stringify(results), { flag: 'wx' });
    },
};

export function launchUiBrowser(product: 'chromium' | 'webkit', touchScale?: number) {
    return playwrightLauncher({
        launchOptions: { headless: true },
        product,
        ...(touchScale ? {
            createBrowserContext: ({browser}) => browser.newContext({hasTouch: true, deviceScaleFactor: touchScale}),
        } : {}),
        createPage: async ({ context }) => {
            const page = await context.newPage();
            page.setDefaultTimeout(pageNavigationTimeoutMs);
            page.setDefaultNavigationTimeout(pageNavigationTimeoutMs);
            return page;
        },
    });
}

export default {
    rootDir,
    files: [
        // Start the longest WebGL suite early, away from the adjacent map suite.
        // Glob discovery deduplicates paths. The run inventory checks each session.
        'tests/frontend_core/browser/components/platform-map-controls.spec.ts',
        'tests/frontend_core/browser/**/*.spec.ts',
        'tests/ui/design-system/components/**/contract.spec.ts',
        'tests/ui/design-system/flows/**/*.spec.ts',
    ],
    ...(receipt ? { reporters: [report] } : {}),
    hostname: '127.0.0.1',
    concurrentBrowsers: 1,
    // Test files run in isolated pages. A single-page queue no longer fits the
    // suite-wide timeout as the browser suite grows, while a small bounded
    // parallelism keeps local/CI resource usage predictable.
    concurrency: 4,
    browserStartTimeout: 120_000,
    testsStartTimeout: 60_000,
    middleware: [tsSiblingMiddleware, browserTestDevMiddleware],
    nodeResolve: false,
    filterBrowserLogs(log: { args: unknown[] }) {
        return !log.args.some((arg) => typeof arg === 'string' && arg.includes(litDevModeMessage));
    },
    plugins: [
        tsEsbuildPlugin,
        importMapsPlugin({
            inject: {
                importMap: {
                    imports: {
                        [platformLibSpecifier]: platformLibUrl,
                    },
                },
            },
        }),
        tsNodeResolvePlugin,
        {
            name: 'review-screenshot',
            executeCommand: async ({ command, payload, session }) => {
                if (command === 'activate-button') {
                    if (!(session.browser instanceof PlaywrightLauncher) || !payload || typeof payload !== 'object'
                        || !('name' in payload) || typeof payload.name !== 'string' || !payload.name.trim()
                        || !('touch' in payload) || typeof payload.touch !== 'boolean') {
                        throw new Error('activate-button requires a button name and input mode');
                    }
                    // Resolve the target in the browser at input time, after layout and hit testing.
                    const button = session.browser.getPage(session.id).getByRole('button', { name: payload.name, exact: true });
                    if (payload.touch) await button.tap({ timeout: 4000 });
                    else await button.click({ timeout: 4000 });
                    return true;
                }
                if (command === 'tap-control') {
                    if (!(session.browser instanceof PlaywrightLauncher) || !payload || typeof payload !== 'object'
                        || !('x' in payload) || typeof payload.x !== 'number'
                        || !('y' in payload) || typeof payload.y !== 'number') {
                        throw new Error('tap-control requires a Playwright page and coordinates');
                    }
                    await session.browser.getPage(session.id).touchscreen.tap(payload.x, payload.y);
                    return true;
                }
                if (command !== 'review-screenshot') return undefined;
                if (typeof payload !== 'object' || payload === null) {
                    throw new Error('review-screenshot: path required');
                }
                if (!('path' in payload) || typeof payload.path !== 'string' || payload.path.length === 0) {
                    throw new Error('review-screenshot: path required');
                }
                if (!(session.browser instanceof PlaywrightLauncher)) {
                    throw new Error('review-screenshot: playwright page required');
                }
                // Shared specs run concurrently in desktop Chromium, touch Chromium and WebKit.
                const output = receipt
                    ? path.join(path.dirname(receipt), 'screenshots', path.basename(receipt, '.json'),
                        session.browser.name, path.basename(session.testFile), path.basename(payload.path))
                    : payload.path;
                const page = session.browser.getPage(session.id);
                // Theme transitions inside nested shadow roots can otherwise leave mixed palettes in a review.
                const options = { path: output, animations: 'disabled' } as const;
                if (
                    'x' in payload && 'y' in payload && 'width' in payload && 'height' in payload
                    && typeof payload.x === 'number'
                    && typeof payload.y === 'number'
                    && typeof payload.width === 'number'
                    && typeof payload.height === 'number'
                ) {
                    await page.screenshot({
                        ...options,
                        clip: { x: payload.x, y: payload.y, width: payload.width, height: payload.height },
                    });
                } else {
                    await page.screenshot(options);
                }
                return output;
            },
        } satisfies TestRunnerPlugin,
    ],
    browsers: [launchUiBrowser('chromium')],
};
