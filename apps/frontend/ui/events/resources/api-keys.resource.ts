/**
 * Ресурс api_keys — единственное определение домена API-ключей.
 *
 * Здесь живут события, slice, эффект и селекторы для управления ключами.
 * Никаких ручных reducer-case или httpRequest в effect-файлах: вся логика
 * декларативна.
 *
 * Особенность: при создании ключа BE возвращает одноразовый `secret`. Он не
 * хранится в обычном items[], а кладётся в `lastSecret` через extraReducer,
 * чтобы страница смогла показать баннер до явного `secret_dismissed`.
 *
 * Команды `frontend/api_keys/{list,create,update,remove}_requested`
 * (REST-зеркало `apps/frontend/api/api_keys.py`); скоупы — backend whitelist VALID_SCOPES.
 */

import { createResourceCollection } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { ResourceCollectionSlice, ResourceItem } from '@platform/lib/events/factories/resource-collection.js';
import type { ApiKeyListItem } from '@platform/lib/events/wire/frontend.gen.js';
import { requireUtcInstant } from '@platform/lib/utils/instant.js';

interface ApiKeysSlice extends ResourceCollectionSlice<ApiKeyListItem> {
    lastSecret: { key_id: string; secret: string } | null;
}

function mapApiKeyItem(raw: ResourceItem): ApiKeyListItem {
    const { key_id, name, scopes, key_prefix, created_at, last_used } = raw;
    if (typeof key_id !== 'string' || !key_id || typeof name !== 'string'
        || typeof key_prefix !== 'string' || !key_prefix || !Array.isArray(scopes)
        || !scopes.every((scope: unknown): scope is string => typeof scope === 'string')) {
        throw new TypeError('Invalid API key record');
    }
    return {
        key_id, name, scopes, key_prefix,
        created_at: requireUtcInstant(created_at),
        last_used: last_used === null ? null : requireUtcInstant(last_used),
    };
}

export const apiKeysResource = createResourceCollection<ApiKeyListItem, ApiKeysSlice, { dismissSecret: 'secret_dismissed' }>({
    name: 'frontend/api_keys',
    baseUrl: '/frontend/api/api-keys',
    idField: 'key_id',
    operations: ['list', 'create', 'update', 'remove'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    listQuery: () => ({ limit: 200, offset: 0 }),
    toastKeys: {
        create: 'frontend:api_key_modal.toast_created',
        create_error: 'frontend:api_key_modal.err_create_failed',
        update: 'frontend:api_keys_page.toast_renamed',
        remove: 'frontend:api_keys_page.toast_revoked',
    },
    mapItem: mapApiKeyItem,
    extraInitial: { lastSecret: null },
    actions: { dismissSecret: 'secret_dismissed' },
    extraReducer: (state, event, events) => {
        if (event.type === events.CREATED) {
            const payload = event.payload;
            const item = isPlainRecord(payload) ? payload.item : null;
            if (isPlainRecord(item) && typeof item.key_id === 'string' && typeof item.secret === 'string') {
                return { ...state, lastSecret: { key_id: item.key_id, secret: item.secret } };
            }
            return state;
        }
        if (event.type === events.SECRET_DISMISSED) {
            return { ...state, lastSecret: null };
        }
        return state;
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/api_keys': typeof apiKeysResource;
    }
}
