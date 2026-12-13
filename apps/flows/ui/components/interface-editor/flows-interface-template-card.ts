/**
 * Карточка шаблона документа Flow UI в галерее: живой уменьшенный рендер ``<platform-flow-ui editing>``
 * (монтируется при появлении во viewport), название и описание.
 *
 * Событие: ``template-select {templateId}``.
 */

import { css, html, nothing } from 'lit';
import type { FlowUITemplate } from '@platform/lib/events/wire/flows.gen.js';
import '@platform/lib/components/platform-picker-card.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/flow-ui/components/platform-flow-ui.js';
import '@platform/lib/components/platform-icon.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class FlowsInterfaceTemplateCard extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        template: { attribute: false },
        selected: { type: Boolean, reflect: true },
        _visible: { type: Boolean, state: true },
    };
    declare template: FlowUITemplate | null;
    declare selected: boolean;
    declare _visible: boolean;

    static override styles: CSSResultGroup = [PlatformElement.styles, css`
        :host { display: grid; min-width: 0; }
        .preview {
            display: grid;
            place-items: center;
            aspect-ratio: 8 / 5;
            background: var(--bg-secondary);
            border-radius: var(--radius-md);
            overflow: hidden;
            color: var(--text-tertiary);
            position: relative;
        }
        .preview platform-flow-ui {
            position: absolute;
            inset: 0;
            width: 200%;
            height: 200%;
            transform: scale(0.5);
            transform-origin: top left;
        }
    `];

    private readonly _observer = new IntersectionObserver(entries => {
        if (!entries.some(entry => entry.isIntersecting)) return;
        this._visible = true;
        this._observer.disconnect();
    }, { rootMargin: '120px' });

    constructor() {
        super();
        this.template = null;
        this.selected = false;
        this._visible = false;
    }

    override connectedCallback() {
        super.connectedCallback();
        if (!this._visible) this._observer.observe(this);
    }

    override disconnectedCallback(): void {
        this._observer.disconnect();
        super.disconnectedCallback();
    }

    _select() {
        const template = this.template;
        if (template === null) {
            throw new Error('flows-interface-template-card: template required');
        }
        const templateId = template.template_id;
        if (typeof templateId !== 'string' || templateId.length === 0) {
            throw new Error('flows-interface-template-card: template_id required');
        }
        this.emit('template-select', { templateId });
    }

    override render(): TemplateResult | typeof nothing {
        if (this.template === null) return nothing;
        const template = this.template;
        return html`
            <platform-picker-card .title=${template.title} .subtitle=${template.description}
                value=${template.template_id} ?selected=${this.selected} @select=${this._select}>
                <div class="preview" slot="preview" inert aria-hidden="true">
                    ${this._visible
                        ? html`<platform-flow-ui editing theme="auto" .initialDocument=${template.document}></platform-flow-ui>`
                        : html`<platform-icon name=${template.icon} size="28"></platform-icon>`}
                </div>
            </platform-picker-card>`;
    }
}

customElements.define('flows-interface-template-card', FlowsInterfaceTemplateCard);
