/* Детерминированный локальный SVG. В URL нет имени или идентификатора пользователя. */
import { serviceLogoSrc } from './platform-services-catalog.js';
import { indexFromSeed } from './hash-string.js';
import { platformFileImageVariantUrl } from './platform-files-url.js';

export const PLACEHOLDER_FLOW_COLLECTION = 'flow';
export const DEFAULT_PLACEHOLDER_AVATAR_COLLECTION = 'memo';

const collections = new Set(['memo', 'notion', 'vibrent', 'toon', '3d', 'bluey', 'teams', 'upstream']);

/**
 * Плейсхолдер для сущностей вне «личного профиля» (каналы, группы и т.д.):
 * не коллекция memo с мемодзи-людьми.
 */
export const PLACEHOLDER_NON_PERSON_COLLECTION = 'toon';

/** Каналы календарных встреч — более абстрактные ассеты, без «людей». */
export const PLACEHOLDER_MEETING_COLLECTION = 'upstream';

/**
 * Стабильный индекс 0..modulo-1 — обёртка над core `indexFromSeed` (общий хеш с
 * `hueFromString`/sync-аватарами).
 * @param {string} seed
 * @param {number} modulo
 */
export function placeholderAvatarIndexFromSeed(seed: string, modulo: number): number {
    return indexFromSeed(seed, modulo);
}

export function getPlaceholderAvatarUrl(seed: string, options: { collection?: string } = {}): string {
    if (typeof seed !== 'string' || !seed) throw new Error('getPlaceholderAvatarUrl: seed required');
    const { collection = DEFAULT_PLACEHOLDER_AVATAR_COLLECTION } = options;
    if (collection === PLACEHOLDER_FLOW_COLLECTION) return serviceLogoSrc('flows');
    if (!collections.has(collection)) throw new Error('getPlaceholderAvatarUrl: unknown collection');
    const key = `${collection}:${seed}`;
    const hue = indexFromSeed(key, 360);
    const angle = indexFromSeed(key, 25) - 12;
    const isGroup = collection === PLACEHOLDER_NON_PERSON_COLLECTION || collection === 'teams';
    const isObject = collection === PLACEHOLDER_MEETING_COLLECTION || collection === '3d';
    const glyph = isObject
        ? '<path d="M32 7Q33 26 56 32Q33 35 32 57Q29 36 8 32Q29 28 32 7Z"/>'
        : isGroup
            ? '<circle cx="20" cy="26" r="10"/><circle cx="44" cy="26" r="10"/><path d="M2 56Q2 30 24 40L35 58H2Z M62 56Q62 30 40 40L29 58H62Z"/>'
            : `<g transform="rotate(${angle} 32 32)"><circle cx="32" cy="26" r="16"/><path d="M5 69Q7 45 32 45Q57 45 59 69Z"/><path d="M26 29Q32 36 38 29M26 21v2M38 21v2" fill="none" stroke="hsl(${hue},55%,30%)" stroke-width="2.8" stroke-linecap="round"/></g>`;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64"><defs><linearGradient id="g" x2="0.75" y2="1"><stop stop-color="hsl(${hue},78%,68%)"/><stop offset="1" stop-color="hsl(${(hue + 38) % 360},64%,38%)"/></linearGradient></defs><rect width="64" height="64" rx="16" fill="url(#g)"/><g fill="white">${glyph}</g></svg>`;
    return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

/**
 * @param {{ avatarUrl?: string | null, seed: string, collection?: string }} args
 * @returns {{ kind: 'remote' | 'placeholder', src: string }}
 */
export function resolveAvatarImageSrc(args: { avatarUrl?: string | null; seed: string; collection?: string }): { kind: 'remote' | 'placeholder'; src: string } {
    if (!args || typeof args !== 'object') {
        throw new Error('resolveAvatarImageSrc: args object required');
    }
    const { seed, collection } = args;
    const rawUrl = args.avatarUrl;
    const trimmed = typeof rawUrl === 'string' ? rawUrl.trim() : '';
    if (trimmed !== '') {
        // Аватар всегда рендерится мелким — платформенный вариант sm!sq
        // (160px cover WebP) вместо оригинала. Внешние URL проходят как есть.
        return { kind: 'remote', src: platformFileImageVariantUrl(trimmed, 'sm!sq') };
    }
    if (typeof seed !== 'string' || seed === '') {
        throw new Error('resolveAvatarImageSrc: seed must be a non-empty string when avatarUrl is absent');
    }
    return {
        kind: 'placeholder',
        src: getPlaceholderAvatarUrl(seed, collection ? { collection } : {}),
    };
}
