/**
 * NamespacesPage — список namespaces сервиса RAG.
 *
 * Зона ответственности: показать список (или empty/loading), открыть модалку
 * создания. Доменные данные тянутся через `useResource('rag/namespaces')`,
 * клик по карточке навигирует на `namespace_detail`.
 */

import '@platform/lib/components/platform-button.js';
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { ResourceController } from '@platform/lib/base/use-resource.js';
import { requireNamespaceName } from '@platform/lib/utils/platform-namespace.js';
import { pickerGridStyles } from '@platform/lib/components/platform-picker-card.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-empty-state.js';

export class NamespacesPage extends PlatformPage {
    static i18nNamespace = 'rag';

    private _namespaces: ResourceController;

    static override styles = [
        PlatformPage.styles,
        pickerGridStyles,
        css`
            :host { display: flex; flex-direction: column; height: 100%; }
            platform-empty-state {
                flex-grow: 1;
            }
        `,
    ];

    constructor() {
        super();
        this._namespaces = this.useResource('rag/namespaces', { autoload: true });
    }

    private _openCreate() {
        this.openModal('rag.namespace_create');
    }

    override render() {
        if (this._namespaces.loading) {
            return html`<platform-empty-state loading></platform-empty-state>`;
        }

        const items = this._namespaces.items;

        return html`
            <page-header
                title=${this.t('namespace_list.header_title')}
                subtitle=${this.t('namespace_list.header_subtitle')}
            >
                <platform-button slot="actions" icon="plus"
                    aria-label=${this.t('namespace_list.create_button')}
                    variant="primary" @click=${() => this._openCreate()}></platform-button>
            </page-header>
            ${items.length > 0 ? html`
                <div class="picker-grid picker-grid--rows">
                    ${items.map((ns) => {
                        const name = requireNamespaceName(ns.name);
                        return html`
                            <platform-picker-card row icon="folder" .title=${name}
                                .subtitle=${typeof ns.description === 'string' ? ns.description : ''}
                                @select=${() => this.navigate('namespace_detail', { namespaceId: name })}>
                            </platform-picker-card>
                        `;
                    })}
                </div>
            ` : html`
                <platform-empty-state
                    icon="folder"
                    title=${this.t('namespace_list.empty_title')}
                    hint=${this.t('namespace_list.empty_hint')}
                ></platform-empty-state>
            `}
        `;
    }
}

customElements.define('rag-namespaces-page', NamespacesPage);
