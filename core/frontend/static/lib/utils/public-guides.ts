import {httpRequest} from '../events/http.js';
import {isPlainRecord} from '../events/payload.js';
import {documentationService, getDocumentationBasePath} from './documentation-url.js';
import {getPlatformApexOriginUrl} from './company-url.js';

export interface PublicGuide {
    title: string;
    service: string;
    location: string;
}

function guideService(location: string) {
    const service = /^scenarios\/([a-z0-9_-]+)\/[a-z0-9_-]+\/$/.exec(location)?.[1];
    return service && documentationService(service) === service ? service : null;
}

/** Только опубликованные страницы верхнего уровня. Запрос пользователя остаётся в браузере. */
export function publishedGuides(index: unknown): PublicGuide[] {
    if (!isPlainRecord(index) || !Array.isArray(index.items)) throw new Error('Invalid documentation index');
    const pages = new Map<string, PublicGuide>();
    for (const row of index.items) {
        if (!isPlainRecord(row) || row.level !== 1 || typeof row.location !== 'string'
            || typeof row.title !== 'string' || !row.title.trim()) continue;
        const service = guideService(row.location);
        if (service) pages.set(row.location, {service, title:row.title.trim(), location:row.location});
    }
    if (!pages.size) throw new Error('No published guides');
    return [...pages.values()];
}

function readPublic(url: string, signal: AbortSignal) {
    return httpRequest({url, credentials:'omit', referrerPolicy:'no-referrer', redirect:'error', signal});
}

export async function listPublicGuides(locale: string, signal: AbortSignal) {
    const root = getDocumentationBasePath({locale});
    return publishedGuides(await readPublic(root + 'search.json', signal));
}

/** Проверяем ту же публикацию без авторизации. В ссылке нет адреса компании или чата. */
export async function publicGuideUrl(guide: PublicGuide, locale: string, signal: AbortSignal) {
    if (guideService(guide.location) !== guide.service) throw new Error('Unknown guide');
    const path = getDocumentationBasePath({locale}) + guide.location;
    const html = await readPublic(path, signal);
    const target = path.replace(/^\/frontend\//, '/');
    const canonical = typeof html === 'string' && /<link\s+rel="canonical"\s+href="([^"]+)"/i.exec(html)?.[1];
    if (!canonical || new URL(canonical).pathname !== target) {
        throw new Error('Guide not published');
    }
    return new URL(target, getPlatformApexOriginUrl()).href;
}
