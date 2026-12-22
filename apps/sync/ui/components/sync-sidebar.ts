/**
 * SyncSidebar — навигация Sync на каноничной оболочке `platform-service-sidebar`.
 *
 * Контент списка чатов вынесен в `<sync-chat-list>` (используется и в
 * `sync-shell-page` на мобиле) — сайдбар и главная страница идентичны по UX.
 *
 * Namespace switcher отсутствует: список = все membership-каналы компании.
 * STT defaults компании — `sync.namespace_settings` на workspace `default`
 * (кнопка settings в header `sync-chat-list`). Создание registry namespace —
 * в NETWORKLE / frontend console.
 *
 * Слоты `<platform-service-sidebar>`:
 *   - default (nav): <sync-chat-list mode="sidebar"
                    ?compact=${this.collapsed}> (поиск, секция «Чаты», лента).
 *   - footer: <platform-user block>.
 */

import { html } from 'lit';
import type {TemplateResult} from 'lit';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import './sync-chat-list.js';

export class SyncSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'sync';

    override render(): TemplateResult {
        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/sync_logo.svg',
            'Sync',
            html`
                <sync-chat-list
                    mode="sidebar"
                    ?compact=${this.collapsed}
                ></sync-chat-list>
            `,
        );
    }
}

customElements.define('sync-sidebar', SyncSidebar);
