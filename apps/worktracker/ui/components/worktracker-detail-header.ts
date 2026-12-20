/**
 * WorktrackerDetailHeader — task detail toolbar (id chip + actions).
 */

import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { buttonStyles } from '@platform/lib/styles/shared/button.styles.js';
import { TERMINAL_STATES, queueUnclaimed } from '../_helpers/work-item-detail-shared.js';
import type { WorkItemLike } from '../_helpers/work-item-detail-shared.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';

export class WorktrackerDetailHeader extends PlatformElement {
    static i18nNamespace = 'worktracker';
    declare item: WorkItemLike | null;
    declare showBack: boolean;
    declare showProperties: boolean;
    declare showLifecycleActions: boolean;
    declare showComplete: boolean;


    static override properties = {
        item: { attribute: false },
        showBack: { type: Boolean, attribute: 'show-back' },
        showProperties: { type: Boolean, attribute: 'show-properties' },
        showLifecycleActions: { type: Boolean, attribute: 'show-lifecycle-actions' },
        showComplete: { type: Boolean, attribute: 'show-complete' },
    };

    static override styles = [
        PlatformElement.styles,
        buttonStyles,
        css`
            :host {
                display: flex;
                align-items: center;
                gap: var(--space-3);
                min-height: 40px;
                flex-shrink: 0;
            }
            .spacer {
                flex: 1;
                min-width: 0;
            }
            .actions {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                justify-content: flex-end;
                gap: var(--space-2);
            }
            .back-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 36px;
                height: 36px;
                border: var(--worktracker-divider);
                border-radius: var(--radius-md);
                background: transparent;
                color: var(--text-secondary);
                cursor: pointer;
                flex-shrink: 0;
            }
            .back-btn:hover {
                color: var(--text-primary);
                background: var(--glass-tint-subtle);
            }
        `,
    ];

    constructor() {
        super();
        this.item = null;
        this.showBack = false;
        this.showProperties = false;
        this.showLifecycleActions = true;
        this.showComplete = true;
    }

    override render() {
        const item = this.item;
        const isTerminal = item !== null && typeof item.state === 'string' && TERMINAL_STATES.has(item.state);
        const showClaim = item !== null && queueUnclaimed(item);

        return html`
            ${this.showBack ? html`
                <button
                    type="button"
                    class="back-btn"
                    aria-label=${this.t('detail_page.back')}
                    @click=${() => this.emit('wt-back', null)}
                >
                    <platform-icon name="arrow-left" size="18"></platform-icon>
                </button>
            ` : nothing}
            <div class="spacer"></div>
            <div class="actions">
                ${this.showProperties ? html`
                    <platform-button icon-only density="compact" variant="ghost"
                        icon="settings"
                        aria-label=${this.t('detail_page.open_properties')}
                        @click=${() => this.emit('wt-open-properties', null)}
                    ></platform-button>
                ` : nothing}
                ${showClaim ? html`
                    <platform-button icon-only density="compact" variant="ghost"
                        icon="user-plus"
                        aria-label=${this.t('detail_panel.claim')}
                        @click=${() => this.emit('wt-claim', null)}
                    ></platform-button>
                ` : nothing}
                ${this.showLifecycleActions && item && !isTerminal ? html`
                    ${this.showComplete ? html`
                    <platform-button icon-only density="compact" variant="ghost"
                        icon="check"
                        aria-label=${this.t('detail_panel.complete')}
                        @click=${() => this.emit('wt-complete', null)}
                    ></platform-button>
                    ` : nothing}
                    <platform-button icon-only density="compact" variant="ghost"
                        icon="close"
                        aria-label=${this.t('detail_panel.cancel')}
                        @click=${() => this.emit('wt-cancel', null)}
                    ></platform-button>
                ` : nothing}
                <slot name="actions"></slot>
            </div>
        `;
    }
}

customElements.define('worktracker-detail-header', WorktrackerDetailHeader);
