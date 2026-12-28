/**
 * Картинка агента для chrome/drawer: блок ``agent_identity`` документа, затем
 * ``flow_identity.image_url`` ответа interface, иначе логотип бренда.
 */

import { platformAbsoluteUrl } from '../../events/effects/embed-request-helpers.js';
import {
    PLATFORM_FILES_DOWNLOAD_PATH_RE,
    platformFileImageVariantUrl,
} from '../../utils/platform-files-url.js';
import { brandLogoSrc, platformStaticSrc } from '../shell/brand-logo.js';
import { isPlainRecord } from '../../events/payload.js';
import { iterBlocks, type FlowUIStore, type FlowUiRecord } from './flow-ui-store.js';

/** Подписанный screenshot живой browser-сессии flows (``FlowUIBrowserPreview.screenshot_url``). */
const BROWSER_PREVIEW_SCREENSHOT_PATH_RE =
    /^\/flows\/api\/v1\/browser-preview\/sessions\/[^/?#]+\/screenshot(?:[?#]|$)/;

function nonemptyString(value: unknown): string | null {
    if (value === null || value === undefined) return null;
    if (typeof value !== 'string') throw new Error('flow-ui: image_url must be a string');
    const trimmed = value.trim();
    return trimmed === '' ? null : trimmed;
}

/** ``image_url`` первого блока ``agent_identity`` документа (несовпадающие значения — ошибка). */
export function agentIdentityImageUrlFromDocument(document: { pages?: unknown } | null | undefined): string | null {
    if (document === null || document === undefined) return null;
    if (typeof document !== 'object' || !Array.isArray(document.pages)) {
        throw new Error('flow-ui: document.pages must be an array');
    }
    let found = null;
    for (const page of document.pages) {
        for (const block of iterBlocks(page.blocks)) {
            if (block.type !== 'agent_identity') continue;
            const url = nonemptyString(block.image_url);
            if (url === null) continue;
            if (found !== null && found !== url) throw new Error('flow-ui: agent_identity image_url conflict');
            found = url;
        }
    }
    return found;
}

export function flowUIMediaSrc(platformUiOrigin: unknown, raw: unknown): string {
    if (typeof raw !== 'string' || raw.trim() === '') throw new Error('flowUIMediaSrc: raw URL required');
    const value = raw.trim();
    const schemeMatch = value.match(/^([a-zA-Z][a-zA-Z0-9+.-]*):/);
    if (schemeMatch) {
        const scheme = (schemeMatch[1] as string).toLowerCase();
        if (scheme !== 'http' && scheme !== 'https') throw new Error(`flowUIMediaSrc: blocked scheme ${scheme}`);
        return value;
    }
    if (!value.startsWith('/')) {
        throw new Error(`flowUIMediaSrc: expected absolute path or http(s) URL, got ${JSON.stringify(value)}`);
    }
    if (value.startsWith('/static/core/')) return platformStaticSrc(typeof platformUiOrigin === 'string' ? platformUiOrigin : '', value);
    if (!PLATFORM_FILES_DOWNLOAD_PATH_RE.test(value) && !BROWSER_PREVIEW_SCREENSHOT_PATH_RE.test(value)) {
        throw new Error(`flowUIMediaSrc: unsupported path ${JSON.stringify(value)}`);
    }
    return platformAbsoluteUrl(value, typeof platformUiOrigin === 'string' ? platformUiOrigin : undefined);
}

function flowIdentityImageUrl(flowIdentity: Record<string, unknown> | null | undefined): string | null {
    if (flowIdentity == null) return null;
    return nonemptyString(flowIdentity.image_url);
}

export interface AgentIdentityHost {
    store: FlowUIStore;
    interface: FlowUiRecord | null;
    platformUiOrigin: string;
}

export function hostIdentityImageSrc(host: AgentIdentityHost | null): string {
    if (!host) return '';
    const identity = host.interface?.flow_identity;
    return resolveAgentIdentityImageSrc({
        document: host.store.document,
        flowIdentity: isPlainRecord(identity) ? identity : null,
        platformUiOrigin: host.platformUiOrigin,
    });
}

export function resolveAgentIdentityImageSrc({ document = null, flowIdentity = null, imageUrl = null, platformUiOrigin = '' }: {
    document?: { pages?: unknown } | null;
    flowIdentity?: Record<string, unknown> | null | undefined;
    imageUrl?: string | null;
    platformUiOrigin?: string;
} = {}): string {
    const raw = nonemptyString(imageUrl)
        ?? agentIdentityImageUrlFromDocument(document)
        ?? flowIdentityImageUrl(flowIdentity);
    if (raw === null) return brandLogoSrc(platformUiOrigin);
    // Аватар агента — мелкий круг: платформенный вариант sm!sq вместо оригинала.
    return platformFileImageVariantUrl(flowUIMediaSrc(platformUiOrigin, raw), 'sm!sq');
}
