/** Shared by the esbuild publisher and the WebView service worker. */
export interface Manifest {
    files: Record<string, string>;
    startup: string[];
    direct: string[];
}
export const service = /^\/(?!(?:api|auth)\/)(?:static\/frontend|flows\/static|[a-z][a-z0-9_-]*\/ui\/static)\//;
export const shared = /^\/static\/core\/(?:assets|lib|pwa\/icons)\//;
export function uiAsset(path: string): boolean {
    return (service.test(path) || shared.test(path)) && /\.(js|css|svg|woff2|png|webp|jpe?g|avif)$/i.test(path)
        && !path.endsWith('/sw.js') && !/%(?:2f|5c)/i.test(path) && new URL(path, 'https://ui.invalid').pathname === path;
}
