/**
 * dashboard-quick-actions — секция «Быстрые действия» на /dashboard.
 *
 * Container: список действий объявлен локально, рендерим
 * пресентейшнл-карточки и привязываем helpers базы (navigate / openModal)
 * к событию `activate`.
 */

import { responsiveColumns } from '@platform/lib/styles/shared/grid.styles.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { canTopup, topupOptions } from '../../app/billing-access.js';
import './dashboard-quick-action-card.js';
import type {CSSResultGroup, TemplateResult} from 'lit';

const ACTIONS = Object.freeze([
    Object.freeze({ id: 'invite',   icon: 'user',     tone: 'accent',  titleKey: 'console_home.quick_invite_title',   descKey: 'console_home.quick_invite_desc'   }),
    Object.freeze({ id: 'api_key',  icon: 'key',      tone: 'info',    titleKey: 'console_home.quick_api_title',      descKey: 'console_home.quick_api_desc'      }),
    Object.freeze({ id: 'embed',    icon: 'chat',     tone: 'success', titleKey: 'console_home.quick_embed_title',    descKey: 'console_home.quick_embed_desc'    }),
    Object.freeze({ id: 'topup',    icon: 'chart',    tone: 'warning', titleKey: 'console_home.quick_topup_title',    descKey: 'console_home.quick_topup_desc'    }),
    Object.freeze({ id: 'settings', icon: 'settings', tone: 'accent',  titleKey: 'console_home.quick_settings_title', descKey: 'console_home.quick_settings_desc' }),
]);

export class DashboardQuickActions extends PlatformElement {
    static i18nNamespace = 'frontend';

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host { display: block; }
            .header { margin-bottom: var(--space-5); }
            .title {
                font-size: var(--text-2xl);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                margin: 0;
            }
            .grid {
                display: grid;
                ${responsiveColumns('auto-fit', 240)}
                gap: var(--space-4);
            }
        `,
    ];

    private readonly subscription = this.useOp('frontend/billing_subscription');

    _activate(actionId: string) {
        if (actionId === 'invite') {
            this.navigate('team');
            return;
        }
        if (actionId === 'api_key') {
            this.openModal('frontend.api_key_create');
            return;
        }
        if (actionId === 'embed') {
            this.openModal('frontend.embed_create');
            return;
        }
        if (actionId === 'topup') {
            if (canTopup(this.subscription.lastResult)) this.openModal('frontend.billing_topup', topupOptions(this.subscription.lastResult));
            return;
        }
        if (actionId === 'settings') {
            this.navigate('settings');
            return;
        }
        throw new Error(`dashboard-quick-actions: unknown action "${actionId}"`);
    }

    override render(): TemplateResult {
        return html`
            <div class="header">
                <h2 class="title">${this.t('console_home.quick_actions_title')}</h2>
            </div>
            <div class="grid">
                ${ACTIONS.filter(a => a.id !== 'topup' || canTopup(this.subscription.lastResult)).map((a) => html`
                    <dashboard-quick-action-card
                        icon=${a.icon}
                        tone=${a.tone}
                        title=${this.t(a.titleKey)}
                        description=${this.t(a.descKey)}
                        @activate=${() => this._activate(a.id)}
                    ></dashboard-quick-action-card>
                `)}
            </div>
        `;
    }
}

customElements.define('dashboard-quick-actions', DashboardQuickActions);
