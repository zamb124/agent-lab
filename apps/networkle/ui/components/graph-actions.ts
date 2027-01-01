import { css, html, type CSSResultGroup, type TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { PageHeaderActions } from '@platform/lib/components/layout/page-header-actions.js';
import { deepFindFocusable } from '@platform/lib/components/fields/platform-field-shell.js';
import '@platform/lib/components/platform-popover.js';
import type { PlatformPopover } from '@platform/lib/components/platform-popover.js';
import '@platform/lib/components/platform-icon.js';
import { graphControls, graphSurface } from '../styles/graph-controls.styles.js';

/** Измеряется только остаток строки между поиском и сводкой. Фильтры меняют слот целиком. */
class NetworkleGraphActions extends PlatformElement {
    private readonly actions = new PageHeaderActions(this);

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        graphControls,
        css`
            :host { flex: 1; min-width: 0; }
            .actions {
                --action-share: 1;
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .btn.graph-action.more {
                ${graphSurface}
                width: var(--graph-bar-height);
                min-height: var(--graph-bar-height);
            }
            .more platform-icon { transform: rotate(90deg); }
            .overflow {
                display: grid;
                gap: var(--space-4);
                width: 18rem;
                max-width: 90vw;
                padding: var(--space-4);
            }
        `,
    ];

    override connectedCallback(): void {
        super.connectedCallback();
        void this.updateComplete.then(() => {
            if (!this.isConnected) return;
            const group = this.renderRoot.querySelector<HTMLElement>('.actions');
            const more = this.renderRoot.querySelector<HTMLButtonElement>('.more');
            if (group && more) this.actions.connect(this, group, more);
        });
    }

    override disconnectedCallback(): void {
        this.actions.disconnect();
        super.disconnectedCallback();
    }

    private toggle(event: MouseEvent): void {
        if (event.currentTarget instanceof HTMLButtonElement) {
            this.renderRoot.querySelector<PlatformPopover>('platform-popover')?.toggle(event.currentTarget);
        }
    }

    private setExpanded(open: boolean): void {
        this.renderRoot.querySelector('.more')?.setAttribute('aria-expanded', String(open));
        if (!open) return;
        const slot = this.renderRoot.querySelector<HTMLSlotElement>('slot[name="overflow"]');
        const first = slot?.assignedElements()[0];
        if (first) deepFindFocusable(first)?.focus({ preventScroll: true });
    }

    override render(): TemplateResult {
        const label = this.t('menu.more_actions', {}, 'platform');
        return html`
            <div class="actions">
                <slot name="actions"></slot>
                <button type="button" class="btn ghost graph-action more" hidden aria-expanded="false"
                    aria-label=${label} title=${label} aria-controls="graph-filters" @click=${this.toggle}>
                    <platform-icon name="more-vertical" size="20"></platform-icon>
                </button>
                <platform-popover id="graph-filters" trigger="manual" placement="bottom-start"
                    @popover-open=${() => this.setExpanded(true)}
                    @popover-close=${() => this.setExpanded(false)}
                    @popover-dismiss=${(event: CustomEvent<{ reason: string }>) => {
                        if (event.detail.reason === 'escape') this.renderRoot.querySelector<HTMLButtonElement>('.more')?.focus();
                    }}>
                    <div class="overflow" role="group" aria-label=${label}>
                        <slot name="overflow"></slot>
                    </div>
                </platform-popover>
            </div>
        `;
    }
}

customElements.define('networkle-graph-actions', NetworkleGraphActions);
