#!/usr/bin/env node
/**
 * ui.ts — сборка UI-бандлов платформы.
 *
 * Каждый сервис с `apps/<svc>/ui/` получает бандл из `ui/index.ts` в
 * `apps/<svc>/ui-dist/`: entry `index.js` (стабильное имя — его грузит
 * index.html), shared/lazy код — в `chunks/[name]-[hash].js`, минификация
 * вне --dev, sourcemap всегда (`linked` вне --dev, `inline` в --dev).
 *
 * Соседние `ui/*.ts` верхнего уровня — дополнительные приложения того же
 * сервиса: `ui/tsd.ts` собирается в `ui-dist/tsd.js` и делит shared-чанки
 * с основным бандлом (stock: консоль + ТСД-терминал).
 *
 * Файлы ui/, не попавшие в граф бандла (ассеты, vendor, html, css), копируются
 * в ui-dist/ как есть — mount продолжает отдавать их по тем же URL.
 *
 * Единый канон зависимостей — npm: `lit`, `marked`, `centrifuge`, CodeMirror,
 * ProseMirror, three, echarts, mermaid, livekit-client, @capacitor/*.
 * Динамические `import('pkg')` становятся lazy-чанками `chunks/` (splitting).
 * URL-импорты (`import('/static/…')`) остаются external — только data-ассеты.
 *
 * Embed-виджеты (внешние сайты, стабильные URL `/static/core/lib/embed-…`)
 * собираются в self-contained бандлы `core/frontend/embed-dist/`: внешний сайт
 * не имеет import-map, поэтому lit и весь граф инлайнятся в один файл. Отдаёт
 * их `core/app/spa.py::mount_core_frontend` по тем же URL.
 *
 * Использование:
 *   node scripts/build/ui.ts [--dev] [--watch] [--apps=flows,networkle]
 */
/// <reference types="node" />
import * as esbuild from 'esbuild';
import { writeUiRelease } from './ui-release.ts';
import { publishBatch, publishUi } from './publish-ui.ts';
import { associations, mobileProducts } from './mobile-links.ts';
import { vendorAssets } from './vendor-assets.ts';
import { flowTheme } from './flow-theme.ts';
import { copyFileSync, cpSync, existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(path.dirname(path.dirname(fileURLToPath(import.meta.url))));
const OUTPUT_ROOT = process.env.LINNEX_UI_BUILD_ROOT ?? ROOT;
const APPS_DIR = path.join(ROOT, 'apps');
const CORE_STATIC = path.join(ROOT, 'core', 'frontend', 'static');

const argv = process.argv.slice(2);
const DEV = argv.includes('--dev');
const WATCH = argv.includes('--watch');
/** Только бандл окна Linnex Agent — для сборки и линта `desktop/` без всего фронтенда. */
const DESKTOP_ONLY = argv.includes('--desktop');
const appsArg = argv.find((a) => a.startsWith('--apps='));
const APPS_FILTER: Set<string> | null = appsArg ? new Set(appsArg.slice('--apps='.length).split(',')) : null;

const SOURCE_EXTS = new Set(['.ts', '.js', '.mjs', '.cjs', '.tsx', '.jsx']);

/**
 * Бюджеты entry-бандлов в байтах (минифицированный прод-выход).
 * Превышение роняет сборку: ТСД работает на слабом железе и плохой сети —
 * каждый килобайт это задержка до первого скана смены.
 */
const ENTRY_BUDGET_BYTES: Readonly<Record<string, number>> = {
    'stock/tsd.js': 160 * 1024,
};

// Все статические импорты до первого экрана, включая общие чанки.
const STARTUP_BUDGET_BYTES: Readonly<Record<string, number>> = {
    'frontend/launch.js': 48 * 1024,
    'frontend/index.js': 3050 * 1024,
    'flows/index.js': 3000 * 1024,
};

/** Embed-точки входа: self-contained бандлы, отдаваемые по стабильным URL. */
const LIB_DIR = path.join(CORE_STATIC, 'lib');
const EMBED_DIST = path.join(OUTPUT_ROOT, 'core', 'frontend', 'embed-dist');
const EMBED_ENTRYPOINTS = [
    'embed-flow-ui/flow-ui-embed-autoload.ts',
    'flow-ui/shell/embed-autoload.ts',
    'embed-chat/linnex-embed-autoload.ts',
    'customer-auth/autoload.ts',
    'map/autoload.ts',
    // Realm-файлы: audio rendering thread, service worker, синхронный brand bootstrap.
    // Исходники .ts, выход — стабильные URL `/static/core/lib/...`.
    'voice/worklets/voice-mic-capture.processor.ts',
    'pwa/sw.ts',
    'assets/brand-sync-bootstrap.ts',
];

/**
 * Модули для HTML-страниц, которые собирает backend (страница embed, shared session, UI Kit preview):
 * загружаются как `/static/core/lib/<путь>.js`. Общий граф (lit, core) выносится в общие чанки.
 */
const PAGE_ENTRYPOINTS = [
    'office/desktop-frame.ts',
    'flow-ui/shell/page-host.ts',
    'flow-ui/components/platform-flow-ui.ts',
    'design-system/preview-bootstrap.ts',
];
const DESIGN_SYSTEM_MANIFESTS_DIR = path.join(ROOT, 'tests', 'ui', 'design-system', 'components');
const DESIGN_SYSTEM_IMPORT_PREFIX = '@platform/lib/';

/** Абсолютные URL (/static/…data-ассеты) — внешние; всё остальное резолвится в npm. */
const urlExternalPlugin: esbuild.Plugin = {
    name: 'platform-url-external',
    setup(build) {
        // Only routing and store identifiers belong in browser bundles. The server
        // supplies the display name with the confirmed listing.
        build.onLoad({ filter: /mobile[\\/]config[\\/]products\.json$/ }, (args) => {
            const profiles = Object.entries(mobileProducts()).map(([key, profile]) => {
                const { android, appStoreId, entry, domains, landing, services, links, icon } = profile;
                return [key, { android, appStoreId, entry, domains, landing, services, links, icon }];
            });
            return { contents: JSON.stringify(Object.fromEntries(profiles)), loader: 'json', watchFiles: [args.path] };
        });
        build.onLoad({ filter: /flow-ui\/shell\/tokens\.css$/ }, () => {
            const { css, watchFiles } = flowTheme(ROOT);
            return { contents: css, loader: 'text', watchFiles };
        });
        build.onResolve({ filter: /^\// }, (args) =>
            args.kind === 'entry-point' ? undefined : { path: args.path, external: true },
        );
    },
};

interface UiApp {
    svc: string;
    uiDir: string;
    entries: string[];
    outDir: string;
}

function discoverApps(): UiApp[] {
    const apps: UiApp[] = [];
    for (const svc of readdirSync(APPS_DIR)) {
        const uiDir = path.join(APPS_DIR, svc, 'ui');
        if (!existsSync(uiDir) || !statSync(uiDir).isDirectory()) continue;
        const indexEntry = path.join(uiDir, 'index.ts');
        if (!existsSync(indexEntry)) {
            const hasSources = readdirSync(uiDir, { recursive: true }).some((f) => /\.tsx?$/.test(String(f)));
            if (!hasSources) continue;
            throw new Error(`[build-ui] ${svc}: нет точки входа ${path.relative(ROOT, indexEntry)}`);
        }
        if (!APPS_FILTER || APPS_FILTER.has(svc)) {
            // Дополнительные приложения сервиса — соседние `ui/*.ts` верхнего
            // уровня (`index.ts` обязателен и всегда первый).
            const entries = [
                indexEntry,
                ...readdirSync(uiDir)
                    .filter((f) => f !== 'index.ts' && f.endsWith('.ts') && statSync(path.join(uiDir, f)).isFile())
                    .sort()
                    .map((f) => path.join(uiDir, f)),
            ];
            apps.push({ svc, uiDir, entries, outDir: path.join(OUTPUT_ROOT, 'apps', svc, 'ui-dist') });
        }
    }
    return apps;
}

/**
 * Копирует в ui-dist файлы ui/, которых нет в графе бандла (ассеты, vendor, html, css).
 * bundledInputs=null (watch-режим): копируются только не-исходники и vendor/.
 */
/** Файлы/каталоги ui/, которые никогда не попадают в ui-dist (мусор dev-окружения). */
const COPY_EXCLUDE_NAMES = new Set(['node_modules', 'package.json', 'package-lock.json', 'tsconfig.json', '.gitkeep']);

function copyUnbundledAssets(uiDir: string, outDir: string, bundledInputs: Set<string> | null): number {
    let copied = 0;
    const walk = (dir: string) => {
        for (const name of readdirSync(dir)) {
            if (COPY_EXCLUDE_NAMES.has(name)) continue;
            const src = path.join(dir, name);
            const stat = statSync(src);
            if (stat.isDirectory()) {
                walk(src);
                continue;
            }
            const ext = path.extname(name);
            if (ext === '.ts' || ext === '.tsx') continue;
            const isSource = SOURCE_EXTS.has(ext);
            if (isSource && bundledInputs === null && !src.includes(`${path.sep}vendor${path.sep}`)) continue;
            if (isSource && bundledInputs !== null && bundledInputs.has(src)) continue;
            const dst = path.join(outDir, path.relative(uiDir, src));
            mkdirSync(path.dirname(dst), { recursive: true });
            copyFileSync(src, dst);
            copied += 1;
        }
    };
    walk(uiDir);
    return copied;
}

function buildOptions({ entries, outDir }: UiApp): esbuild.BuildOptions & { metafile: true } {
    return {
        entryPoints: [...entries],
        bundle: true,
        splitting: true,
        format: 'esm',
        platform: 'browser',
        target: 'es2022',
        // Module scripts are UTF-8. Keep translated labels as text instead of expanding Cyrillic to escape sequences.
        charset: 'utf8',
        outdir: outDir,
        entryNames: '[name]',
        chunkNames: 'chunks/[name]-[hash]',
        assetNames: 'assets/[name]-[hash]',
        minify: !DEV,
        sourcemap: DEV ? 'inline' : 'linked',
        metafile: true,
        logLevel: 'warning',
        alias: {
            '@platform/lib': path.join(CORE_STATIC, 'lib'),
        },
        plugins: [urlExternalPlugin],
    };
}

async function buildApp(app: UiApp): Promise<void> {
    const { svc, uiDir, outDir } = app;
    const result = await esbuild.build(buildOptions(app));
    const bundledInputs = new Set(Object.keys(result.metafile.inputs).map((p) => path.resolve(ROOT, p)));
    const copied = copyUnbundledAssets(uiDir, outDir, bundledInputs);
    const sizes = DEV ? undefined : writeUiRelease({ root: ROOT, dist: outDir, embedDist: EMBED_DIST }, result.metafile);
    const outputs = Object.keys(result.metafile.outputs)
        .map((p) => path.relative(outDir, path.resolve(ROOT, p)))
        .filter((p) => p.endsWith('.js'));
    const bytes = Object.values(result.metafile.outputs).reduce((sum, o) => sum + o.bytes, 0);
    console.log(`[build-ui] ${svc}: ${outputs.length} js files, ${(bytes / 1024).toFixed(0)} KiB, ${copied} assets copied`);
    if (!sizes) return;
    for (const [key, budget] of Object.entries({ ...ENTRY_BUDGET_BYTES, ...STARTUP_BUDGET_BYTES })) {
        if (!key.startsWith(svc + '/')) continue;
        const file = key.slice(svc.length + 1);
        const graph = Object.hasOwn(STARTUP_BUDGET_BYTES, key);
        const size = graph ? sizes.get(file) : result.metafile.outputs[path.relative(ROOT, path.join(outDir, file))]?.bytes;
        if (size === undefined) throw new Error('[build-ui] Missing entry ' + key);
        const summary = `[build-ui] ${key}${graph ? ' + imports' : ''}: ${(size / 1024).toFixed(1)} KiB / ${budget / 1024} KiB`;
        if (size > budget) throw new Error(summary);
        console.log(summary);
    }
}

/**
 * Embed-бандлы: один файл на entrypoint, весь граф (включая lit) инлайнится —
 * внешний сайт грузит их без import-map. Выход зеркалит исходный относительный
 * путь в lib/: granian (`--static-path-route /static/core/lib`) и spa.py отдают
 * embed-dist по стабильным URL `/static/core/lib/...`.
 */
async function buildLibrary(outDir: string, entries: string[], splitting: boolean) {
    await esbuild.build({
        entryPoints: entries,
        outbase: LIB_DIR,
        outdir: outDir,
        bundle: true,
        splitting,
        format: 'esm',
        platform: 'browser',
        target: 'es2022',
        chunkNames: '_chunks/[name]-[hash]',
        minify: !DEV,
        sourcemap: DEV ? 'inline' : 'linked',
        logLevel: 'warning',
        alias: {
            '@platform/lib': LIB_DIR,
        },
        plugins: [urlExternalPlugin],
    });
}

async function buildEmbed(outDir: string) {
    const entries = EMBED_ENTRYPOINTS.map((rel) => {
        const abs = path.join(LIB_DIR, rel);
        if (!existsSync(abs)) {
            throw new Error(`[build-ui] embed: нет точки входа ${path.relative(ROOT, abs)}`);
        }
        return abs;
    });
    await buildLibrary(outDir, entries, false);
    for (const [name, file] of Object.entries(associations())) {
        writeFileSync(path.join(outDir, 'pwa', name), JSON.stringify(file));
    }
    // /static/core/lib целиком отдаётся из embed-dist: туда же ложатся не-TS ассеты lib/ (css, AudioWorklet).
    const assets = copyUnbundledAssets(LIB_DIR, outDir, new Set());
    for (const [name, source] of vendorAssets) {
        const dest = path.join(outDir, name);
        mkdirSync(path.dirname(dest), { recursive: true });
        copyFileSync(source, dest);
    }
    console.log(`[build-ui] embed: ${assets + vendorAssets.size} assets`);
}

/** Модули компонентов UI Kit: путь из `import:` каждого manifest.yaml карточки. */
function designSystemEntries(): string[] {
    const entries: string[] = [];
    for (const name of readdirSync(DESIGN_SYSTEM_MANIFESTS_DIR)) {
        const manifest = path.join(DESIGN_SYSTEM_MANIFESTS_DIR, name, 'manifest.yaml');
        if (!existsSync(manifest)) continue;
        const importPath = /^import:\s*"([^"]+)"\s*$/m.exec(readFileSync(manifest, 'utf8'))?.[1];
        if (typeof importPath !== 'string' || !importPath.startsWith(DESIGN_SYSTEM_IMPORT_PREFIX)) {
            throw new Error(`[build-ui] ${path.relative(ROOT, manifest)}: import должен начинаться с ${DESIGN_SYSTEM_IMPORT_PREFIX}`);
        }
        const rel = importPath.slice(DESIGN_SYSTEM_IMPORT_PREFIX.length).replace(/\.js$/, '.ts');
        const abs = path.join(LIB_DIR, rel);
        if (!existsSync(abs)) {
            throw new Error(`[build-ui] ${path.relative(ROOT, manifest)}: нет модуля ${path.relative(ROOT, abs)}`);
        }
        entries.push(abs);
    }
    if (entries.length === 0) {
        throw new Error('[build-ui] design-system: manifest.yaml компонентов не найдены');
    }
    return entries;
}

async function buildPageModules(outDir: string) {
    const entries = [
        ...PAGE_ENTRYPOINTS.map((rel) => {
            const abs = path.join(LIB_DIR, rel);
            if (!existsSync(abs)) {
                throw new Error(`[build-ui] page: нет точки входа ${path.relative(ROOT, abs)}`);
            }
            return abs;
        }),
        ...designSystemEntries(),
    ];
    await buildLibrary(outDir, entries, true);
    console.log(`[build-ui] page modules: ${entries.length}`);
}

/**
 * Окно Linnex Agent (`frontendDist` Tauri): только companion, его чанки и core-ассеты,
 * на которые он ссылается абсолютными `/static/core/assets/...` (токены, шрифты, иконки, логотип).
 */
const DESKTOP_DIST = path.join(OUTPUT_ROOT, 'desktop', 'ui-dist');
const COMPANION_UI_DIR = path.join(APPS_DIR, 'frontend', 'ui');
const DESKTOP_CORE_ASSET_DIRS = ['css', 'fonts', 'icons', 'service_logos'];

function desktopApp(): UiApp {
    return {
        svc: 'desktop',
        uiDir: COMPANION_UI_DIR,
        entries: [path.join(COMPANION_UI_DIR, 'companion.ts')],
        outDir: DESKTOP_DIST,
    };
}

function copyDesktopAssets(outDir: string) {
    mkdirSync(outDir, { recursive: true });
    copyFileSync(path.join(COMPANION_UI_DIR, 'companion.html'), path.join(outDir, 'companion.html'));
    // assets/css/tokens.css imports the common Flow UI tokens relative to /static/core.
    const flowTokens = 'flow-ui/shell/tokens.css';
    const target = path.join(outDir, 'static', 'core', 'lib', flowTokens);
    mkdirSync(path.dirname(target), { recursive: true });
    copyFileSync(path.join(LIB_DIR, flowTokens), target);
    for (const dir of DESKTOP_CORE_ASSET_DIRS) {
        cpSync(path.join(CORE_STATIC, 'assets', dir), path.join(outDir, 'static', 'core', 'assets', dir), { recursive: true });
    }
}

async function buildDesktop(outDir: string) {
    const result = await esbuild.build(buildOptions({ ...desktopApp(), outDir }));
    copyDesktopAssets(outDir);
    const bytes = Object.values(result.metafile.outputs).reduce((sum, o) => sum + o.bytes, 0);
    console.log(`[build-ui] desktop: ${(bytes / 1024).toFixed(0)} KiB js → ${path.relative(ROOT, DESKTOP_DIST)}`);
}

async function main(): Promise<void> {
    if (DESKTOP_ONLY) {
        await publishUi(ROOT, DESKTOP_DIST, buildDesktop);
        return;
    }
    await publishUi(ROOT, EMBED_DIST, async outDir => {
        await buildEmbed(outDir);
        await buildPageModules(outDir);
    });
    const apps = discoverApps();
    if (!apps.length) {
        console.error('[build-ui] entries not found (apps/*/ui/index.ts)');
        process.exit(1);
    }
    if (WATCH) {
        // ui-dist не удаляется: esbuild перезаписывает файлы на месте, а сервисы make app раздают их без перерыва.
        for (const app of apps) {
            const ctx = await esbuild.context({
                ...buildOptions(app),
                minify: false,
                sourcemap: 'inline',
                metafile: false,
            });
            await ctx.watch();
            console.log(`[build-ui] watching ${app.svc}`);
        }
        // Ассеты в watch-режиме копируем один раз — редко меняются.
        for (const app of apps) {
            copyUnbundledAssets(app.uiDir, app.outDir, null);
        }
        const desktopCtx = await esbuild.context({
            ...buildOptions(desktopApp()),
            minify: false,
            sourcemap: 'inline',
            metafile: false,
        });
        await desktopCtx.watch();
        copyDesktopAssets(DESKTOP_DIST);
        console.log('[build-ui] watching desktop');
        return;
    }
    const slots = Math.min(3, Number(process.env.WORKERS) || 3);
    await publishBatch([
        ...apps.map(app => () => publishUi(ROOT, app.outDir, outDir => buildApp({ ...app, outDir }))),
        () => publishUi(ROOT, DESKTOP_DIST, buildDesktop),
    ], slots);
    console.log(`[build-ui] OK: ${apps.length} apps + desktop`);
}

await main();
