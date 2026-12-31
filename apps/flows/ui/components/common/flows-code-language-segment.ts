/**
 * Сегмент выбора языка isolated code runners.
 * Логотипы сохраняют фирменные цвета через platform-icon в platform-segmented-control.
 */

import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-segmented-control.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';
import {
    flowCodeLanguageSegmentItems,
    normalizeFlowCodeLanguage,
} from '../../_helpers/flows-code-languages.js';
import { isPlainObject } from '../../_helpers/flows-resolvers.js';

const languageItems = flowCodeLanguageSegmentItems({ iconOnly: true });

export class FlowsCodeLanguageSegment extends PlatformElement {
    static override properties: PropertyDeclarations = {
        value: { type: String },
        density: { type: String },
        fullWidth: { type: Boolean, attribute: 'full-width', reflect: true },
        ariaLabel: { type: String, attribute: 'aria-label' },
    }
    declare value: string;
    declare density: string;
    declare fullWidth: boolean;
    declare ariaLabel: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: inline-flex;
                max-width: 100%;
                min-width: 0;
            }
            :host([full-width]) {
                display: flex;
                width: 100%;
            }
            :host([slot="toolbar-start"]) platform-segmented-control::part(group) {
                border: 0;
                border-radius: var(--radius-full);
                padding: 0;
                background: transparent;
            }
        `,
    ];

    constructor() {
        super();
        this.value = 'python';
        this.density = 'compact';
        this.fullWidth = false;
        this.ariaLabel = '';
    }

    _onChange(e: CustomEvent) {
        e.stopPropagation();
        const detail = e.detail;
        if (!isPlainObject(detail)) {
            throw new Error('flows-code-language-segment: change detail required');
        }
        const next = normalizeFlowCodeLanguage(detail.value);
        this.value = next;
        this.emit('change', { value: next });
    }

    override render(): TemplateResult {
        const current = normalizeFlowCodeLanguage(this.value);
        return html`
            <platform-segmented-control
                toolbar
                icon-only
                density=${this.density}
                ?full-width=${this.fullWidth}
                .value=${current}
                .items=${languageItems}
                aria-label=${this.ariaLabel}
                @change=${this._onChange}
            ></platform-segmented-control>
        `;
    }
}

customElements.define('flows-code-language-segment', FlowsCodeLanguageSegment);
