/** Native WebViews only. The HTML selects the release, never a mutable "latest" pointer. */
import { service, shared, uiAsset, type Manifest } from './ui-manifest.js';

interface Release extends Manifest {
    path: string;
    complete: boolean;
}

const INDEX = 'linnex-ui-releases-v1';
const OBJECTS = 'linnex-ui-files-v1';
const digest = /^[a-f0-9]{64}$/;
const key = (path: string, hash: string) => path + '?lx=' + hash;
const entry = (revision: string) => '/__linnex_ui/' + revision;
const clients = new Map<string, string>();
const missing = new Set<string>();
const lookups = new Map<string, Promise<Release | undefined>>();

async function sha256(bytes: ArrayBuffer): Promise<string> {
    const hash = await crypto.subtle.digest('SHA-256', bytes);
    return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('');
}

async function read(index: Cache, url: string): Promise<Release | undefined> {
    const stored = await index.match(url);
    return stored?.json();
}

// A document keeps its own version, including nested module imports and CSS resources.
export function uiResponse(request: Request, clientId: string): Promise<Response> | undefined {
    if (typeof caches === 'undefined' || request.method !== 'GET' || request.mode === 'navigate' || request.cache === 'no-store'
        || request.headers.has('Authorization') || request.headers.has('Range')) return;
    const url = new URL(request.url);
    if (url.origin !== location.origin || !uiAsset(url.pathname)) return;
    const revision = url.search ? url.search.slice(4) : clients.get(clientId);
    if (!revision || !digest.test(revision) || (url.search && url.search !== '?lx=' + revision)) return;
    if (clientId && url.search) {
        if (clients.size >= 64) clients.clear();
        clients.set(clientId, revision);
    }
    let lookup = lookups.get(revision);
    if (!lookup) {
        lookup = caches.open(INDEX).then(index => read(index, entry(revision)));
        if (lookups.size >= 16) lookups.clear();
        lookups.set(revision, lookup);
    }
    return lookup.then(async release => {
        const hash = release?.files[url.pathname];
        if (!hash) return undefined;
        const hit = await caches.match(key(url.pathname, hash), { cacheName: OBJECTS });
        if (!hit && release?.complete) missing.add(revision);
        return hit;
    }).catch(() => undefined).then(hit => hit ?? fetch(request));
}

async function download(url: string, cache: RequestCache): Promise<Response> {
    const response = await fetch(url, { credentials: 'omit', redirect: 'error', cache, signal: AbortSignal.timeout(30000) });
    // A missing file during rollout can leave a negative entry in the WebView HTTP cache.
    if (cache === 'force-cache' && response.status === 404) return download(url, 'reload');
    if (response.status !== 200 || response.redirected || response.headers.has('Content-Range')
        || /text\/html/i.test(response.headers.get('content-type') ?? '')) throw new Error('Invalid UI response');
    return response;
}

async function save(objects: Cache, path: string, hash: string, url: string): Promise<void> {
    // Reuse the WebView's HTTP cache after the first render, but only after verifying the bytes.
    for (const mode of ['force-cache', 'reload'] as const) {
        const response = await download(url, mode);
        // Our HTTP middleware marks immutable JS and fonts private (browser-only).
        if (/no-store/i.test(response.headers.get('cache-control') ?? '')) throw new Error('Uncacheable UI response');
        if (await sha256(await response.clone().arrayBuffer()) === hash) {
            await objects.put(key(path, hash), response);
            return;
        }
    }
    throw new Error('UI checksum mismatch');
}

// Keep the previous release for rollback. Shared core assets live once across all services.
async function prune(index: Cache, objects: Cache, path: string) {
    const live = new Set<string>();
    let generations = 0;
    for (const request of [...await index.keys()].reverse()) {
        const release = await read(index, request.url);
        if (!release) continue;
        if (release.path === path && ++generations > 2) {
            await index.delete(request);
            continue;
        }
        for (const [url, hash] of Object.entries(release.files)) live.add(key(url, hash));
    }
    for (const request of await objects.keys()) {
        const url = new URL(request.url);
        if (!live.has(url.pathname + url.search)) await objects.delete(request);
    }
    lookups.clear();
}

async function warm(path: string, expected: string, prefetch: boolean) {
    const index = await caches.open(INDEX);
    const known = expected && await read(index, entry(expected));
    if (known && known.path === path && (known.complete || !prefetch)
        && !missing.has(expected) && await caches.has(OBJECTS)) return;
    const bytes = await (await download(path, 'no-store')).arrayBuffer();
    const revision = await sha256(bytes);
    if (expected && revision !== expected) return; // HTML and manifest from different deployments.
    const manifest: Manifest = JSON.parse(new TextDecoder().decode(bytes));
    const { files, startup, direct } = manifest;
    const base = path.slice(0, path.lastIndexOf('/') + 1);
    const entries = Object.entries(files);
    if (!startup.includes(base + 'index.js') || !startup.every(url => Object.hasOwn(files, url))
        || !entries.every(([url, hash]) => uiAsset(url) && (url.startsWith(base) || shared.test(url)) && digest.test(hash))) {
        throw new Error('Invalid UI manifest');
    }
    const objects = await caches.open(OBJECTS);
    const existing = new Set((await objects.keys()).map(request => request.url));
    const required = new Set(startup);
    async function fill(critical: boolean) {
        const pending = entries.filter(([url, hash]) => required.has(url) === critical
            && !existing.has(new URL(key(url, hash), location.origin).href));
        const workers = Array.from({ length: Math.min(4, pending.length) }, async () => {
            for (let item = pending.shift(); item; item = pending.shift()) {
                const [url, hash] = item;
                await save(objects, url, hash, direct.includes(url) ? key(url, revision) : url);
            }
        });
        const failed = (await Promise.allSettled(workers)).find(result => result.status === 'rejected');
        if (failed) throw failed.reason;
    }
    async function commit(complete: boolean) {
        await index.put(entry(revision), Response.json({ ...manifest, path, complete }));
        lookups.delete(revision);
        missing.delete(revision);
    }
    try {
        await fill(true);
        await commit(false);
        if (prefetch) {
            await fill(false);
            await commit(true);
        }
    } finally {
        await prune(index, objects, path);
    }
}

// Serialize writers so garbage collection cannot remove another service's staged assets.
let queue = Promise.resolve();
export function warmUi(message: unknown): Promise<void> {
    if (!message || typeof message !== 'object' || !('type' in message) || !('path' in message)
        || !('revision' in message) || !('prefetch' in message)) return queue;
    const { type, path, revision, prefetch } = message;
    if (type !== 'linnex-ui-warm' || typeof path !== 'string' || !service.test(path) || path.replace(service, '') !== 'ui-release.json'
        || typeof revision !== 'string' || (revision && !digest.test(revision))) return queue;
    queue = queue.then(() => warm(path, revision, prefetch === true))
        .catch((error: unknown) => console.warn('[SW] UI cache postponed', error));
    return queue;
}
