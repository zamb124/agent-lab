import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import type { Metafile } from 'esbuild';
import { uiAsset, type Manifest } from '../../core/frontend/static/lib/pwa/ui-manifest.ts';

const hash = (data: Buffer | string) => createHash('sha256').update(data).digest('hex');
const reference = /\b(?:src|href)="(\/[^"?#]+)"/gi;

interface ReleasePaths {
    root: string;
    dist: string;
    embedDist: string;
}

/** The same entry graph that esbuild publishes. No list of products or service routes. */
export function writeUiRelease({ root, dist, embedDist }: ReleasePaths, meta: Metafile): Map<string, number> {
    const index = readFileSync(join(dist, 'index.html'), 'utf8');
    const base = index.match(/<script\b[^>]*\bsrc="(\/[^"]+\/)index\.js"/)?.[1] ?? '';
    if (!base || !uiAsset(base + 'index.js')) throw new Error('Missing SPA module in ' + dist);
    const mounts = [
        [base, dist],
        ['/static/core/lib/', embedDist],
        ['/static/core/', join(root, 'core/frontend/static')],
    ] as const;
    const files: Record<string, string> = {};
    const startup = new Set<string>();
    const outputs = new Map(Object.entries(meta.outputs).map(([name, output]) =>
        [relative(dist, resolve(root, name)), output]));
    function include(url: string, required: boolean) {
        if (!uiAsset(url)) return;
        if (required) startup.add(url);
        if (files[url]) return;
        const mount = mounts.find(([prefix]) => url.startsWith(prefix));
        const local = mount && join(mount[1], decodeURI(url.slice(mount[0].length)));
        if (!local || !existsSync(local)) {
            if (required) throw new Error('Missing UI asset ' + url);
            return;
        }
        const bytes = readFileSync(local);
        files[url] = hash(bytes);
        if (url.endsWith('.css')) {
            for (const [, ref] of bytes.toString().matchAll(/url\(\s*['"]?([^'")\s]+)['"]?\s*\)/g)) {
                if (!ref) continue;
                const child = new URL(ref, 'https://ui.invalid' + url);
                if (child.origin === 'https://ui.invalid') include(child.pathname, required);
            }
        }
    }
    // Budget the whole static import graph. Shared chunks count once per entry.
    const sizes = new Map<string, number>();
    const direct = [...index.matchAll(reference)].flatMap(([, url]) => url && uiAsset(url) ? [url] : []);
    for (const [entry, output] of outputs) {
        if (!output.entryPoint || !entry.endsWith('.js') || entry.includes('/')) continue;
        const graph = new Set<string>();
        function visit(file: string): number {
            if (graph.has(file)) return 0;
            graph.add(file);
            const chunk = outputs.get(file);
            if (!chunk) throw new Error('Missing UI module ' + file);
            let bytes = chunk.bytes;
            for (const dep of chunk.imports) {
                if (!dep.external && dep.kind === 'import-statement') bytes += visit(relative(dist, resolve(root, dep.path)));
            }
            return bytes;
        }
        sizes.set(entry, visit(entry));
        // The server selects launch.js for native login and dashboard transit.
        if (entry === 'launch.js') direct.push(base + entry);
        if (direct.includes(base + entry)) for (const file of graph) include(base + file, true);
    }
    for (const url of direct) include(url, true);
    for (const file of outputs.keys()) include(base + file, false);
    // Pick up local assets used by lazy views. Large editorial images and videos stay on demand.
    for (const [dir, prefix] of [[join(dist, 'assets'), base + 'assets/'],
        [join(root, 'core/frontend/static/assets'), '/static/core/assets/']] as const) {
        if (!existsSync(dir)) continue;
        for (const entry of readdirSync(dir, { recursive: true, withFileTypes: true })) {
            if (!entry.isFile() || !/\.(?:woff2|svg|png|webp|jpe?g|avif)$/i.test(entry.name)) continue;
            const file = join(entry.parentPath, entry.name);
            const url = prefix + relative(dir, file).split('/').map(encodeURIComponent).join('/');
            if (!files[url] && statSync(file).size <= 256 * 1024) include(url, false);
        }
    }
    const ordered = Object.fromEntries(Object.entries(files).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0));
    const manifest = JSON.stringify({ files: ordered, direct, startup: [...startup].sort() } satisfies Manifest);
    const revision = hash(manifest);
    writeFileSync(join(dist, 'ui-release.json'), manifest);
    for (const name of readdirSync(dist).filter(file => file.endsWith('.html'))) {
        const file = join(dist, name);
        const html = readFileSync(file, 'utf8');
        if (!html.includes('src="' + base)) continue;
        writeFileSync(file, html.replace(reference, (tag, url: string) =>
            files[url] ? tag.slice(0, -1) + '?lx=' + revision + '"' : tag)
            .replace('</head>', '<meta name="linnex-ui" content="' + base + 'ui-release.json" data-release="' + revision + '">\n</head>'));
    }
    return sizes;
}
