import { html, css } from 'lit';
import type { PlatformElement } from '../platform-element/index.js';
import type { ControllerFor } from '../base/use-resource.js';
import type { AuthState } from '../events/reducers/auth.js';
import '../events/resources/sync-support.resource.js';
import { profileUserId } from '../utils/account-profile.js';
import { serviceObjectUrl } from '../utils/linked-objects.js';
import { openUrlSameWindowOrTab } from '../utils/native-app-shell.js';
import { buildScenarioDocumentationUrl } from '../utils/documentation-url.js';
import { renderMenuIcon } from './platform-icon.js';
import './platform-segmented-control.js';
import './platform-calendar-modal.js';
import './platform-mail-modal.js';

const LANGUAGES = [
    {value: 'en', label: 'EN', title: 'English'},
    {value: 'ru', label: 'RU', title: 'Русский'},
];

export const accountMenuStyles = css`
    .lang-row {
        display: flex;
        align-items: center;
        gap: var(--space-3);
        padding: var(--space-2) var(--space-3);
        font-size: var(--text-base);
        color: var(--text-primary);
    }
    .menu-item-label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
`;

/** The sidebar and mobile sheet choose the layout. Commands, icons and labels stay together. */
export class AccountMenu {
    private readonly support: ControllerFor<'sync/support_resolve'>;

    constructor(private readonly host: PlatformElement, private readonly close: () => void) {
        this.support = host.useOp('sync/support_resolve');
    }

    private async openSupport(): Promise<void> {
        if (this.support.busy) return;
        const result = await this.support.run({});
        const id = result?.channel_id;
        if (typeof id !== 'string' || !id.trim()) {
            this.host.toast('menu.support_failed', { type: 'error' });
            return;
        }
        openUrlSameWindowOrTab(serviceObjectUrl({ kind: 'sync_channel', id }));
    }

    render(auth: AuthState, locale: string, buttonClass: string, documentationTag?: string | null) {
        const host = this.host;
        const command = (key: string, icon: string, activate: () => void) => html`
            <button type="button" class=${buttonClass} data-menu-action=${key}
                @click=${() => { this.close(); activate(); }}>
                ${renderMenuIcon(icon)}
                <span class="menu-item-label">${host.t('menu.' + key, null, 'platform')}</span>
            </button>
        `;
        return {
            profile: command('profile', 'user', () => {
                const id = profileUserId(auth);
                if (id) host.openLinkedObject({ kind: 'user', id });
            }),
            calendar: command('calendar', 'calendar', () => host.openModal('platform.calendar', {})),
            mail: command('mail', 'mail', () => host.openModal('platform.mail', {})),
            support: command('support', 'help', () => this.openSupport()),
            documentation: command('documentation', 'book-open', () => openUrlSameWindowOrTab(
                buildScenarioDocumentationUrl({ tag: documentationTag?.trim() || null, locale }),
            )),
            language: html`
                <div class="lang-row" data-menu-action="language">
                    ${renderMenuIcon('globe')}
                    <span class="menu-item-label">${host.t('menu.language')}</span>
                    <platform-segmented-control density="compact"
                        aria-label=${host.t('menu.language')}
                        .items=${LANGUAGES} .value=${locale}
                        @change=${(event: CustomEvent<{ value: string }>) => {
                            event.stopPropagation();
                            host.setLocale(event.detail.value);
                        }}
                    ></platform-segmented-control>
                </div>
            `,
        };
    }
}
