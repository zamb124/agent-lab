/**
 * Мини-выбор при дропе code-ноды: пустая или каталог шаблонов.
 */

import { html, css } from 'lit';
import { PlatformModal } from '@platform/lib/components/glass-modal.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { pickerGridStyles } from '@platform/lib/components/platform-picker-card.js';
import type {CSSResultGroup, PropertyDeclarations} from 'lit';

export class FlowsCodeNodeDropModal extends PlatformModal {
    static modalKind = 'flows.code_node_drop';
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        onNew: { attribute: false },
        onChooseTemplates: { attribute: false },
    };
    declare onNew: (() => void) | null;
    declare onChooseTemplates: (() => void) | null;

    static override styles: CSSResultGroup = [
        ...(PlatformModal.styles ? [PlatformModal.styles] : []),
        pickerGridStyles,
        css`
            .body {
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
            }
            .hint {
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
        `,
    ];

    constructor() {
        super();
        this.size = 'md';
        this.onNew = null;
        this.onChooseTemplates = null;
    }

    _emitAfterClose(fn: (() => void) | null) {
        this.close();
        if (typeof fn === 'function') {
            queueMicrotask(() => {
                fn();
            });
        }
    }

    _onNew() {
        this._emitAfterClose(this.onNew);
    }

    _onTemplates() {
        this._emitAfterClose(this.onChooseTemplates);
    }

    override renderHeader() {
        return this.t('code_node_drop_modal.title');
    }

    override renderBody() {
        return html`
            <div class="body">
                <p class="hint">${this.t('code_node_drop_modal.hint')}</p>
                <div class="picker-grid">
                    <platform-picker-card
                        value="blank"
                        title=${this.t('code_node_drop_modal.action_blank')}
                        icon="code" icon-background="var(--flows-preset-code-gradient)"
                        @select=${this._onNew}
                    >
                    </platform-picker-card>
                    <platform-picker-card
                        value="templates"
                        title=${this.t('code_node_drop_modal.action_templates')}
                        icon="layers" icon-background="var(--flows-preset-multi-gradient)"
                        @select=${this._onTemplates}
                    >
                    </platform-picker-card>
                </div>
            </div>
        `;
    }
}

customElements.define('flows-code-node-drop-modal', FlowsCodeNodeDropModal);
registerModalKind(FlowsCodeNodeDropModal.modalKind, 'flows-code-node-drop-modal');
