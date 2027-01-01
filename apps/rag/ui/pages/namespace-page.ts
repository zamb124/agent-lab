/** The namespace page and Flows share one listing per open knowledge base. */
import { renderIndexingUpload } from '@platform/lib/components/layout/indexing-upload.js';
import { priceActionStyles } from '@platform/lib/styles/shared/price-action.styles.js';
import { html, css } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { RagDocuments, ragDocumentStyles } from '@platform/lib/components/rag/rag-documents.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-empty-state.js';

const ACCEPT_TYPES = '.pdf,.docx,.doc,.txt,.md,.html,.csv,.xlsx,.pptx';

export class NamespacePage extends PlatformPage {
    static i18nNamespace = 'rag';

    declare namespaceId: string;
    private readonly namespaces = this.useResource('rag/namespaces', { autoload: true });
    private readonly documents = new RagDocuments(this, () => this.namespaceId);

    static override properties = {
        namespaceId: { type: String },
    };

    static override styles = [
        PlatformPage.styles,
        ragDocumentStyles,
        priceActionStyles,
        css`
            :host { display: flex; flex-direction: column; height: 100%; }
            platform-empty-state { flex: 1; margin-top: var(--space-6); }
            .file-drop-target { margin-top: var(--space-4); }
        `,
    ];

    constructor() {
        super();
        this.namespaceId = '';
    }

    override render() {
        const { uploading, files, count } = this.documents;
        if (!this.namespaces.loading && !this.namespaces.items.some(ns => ns.name === this.namespaceId)) {
            return html`<platform-empty-state icon="folder" title=${this.t('namespace_detail.not_found')}></platform-empty-state>`;
        }
        return html`
            <page-header breadcrumb-label=${this.namespaceId} .title=${this.namespaceId}
                .subtitle=${count === null ? '' : this.t('namespace_detail.documents_count', { count })}>
                <platform-button slot="leading" variant="ghost" density="compact" icon-only icon="arrow-left"
                    aria-label=${this.t('namespace_detail.back')} @click=${() => this.navigate('namespaces')}></platform-button>
                ${renderIndexingUpload(
                    uploading ? this.t('namespace_detail.uploading_short') : this.t('namespace_detail.upload_button'),
                    files.open,
                    { loading: uploading },
                )}
            </page-header>
            ${files.renderInput(uploading, { accept: ACCEPT_TYPES })}
            ${this.documents.render({
                label: uploading ? this.t('namespace_detail.uploading_document') : this.t('namespace_detail.drop_here'),
                hint: uploading ? undefined : this.t('namespace_detail.drop_or_choose'),
            })}
        `;
    }
}

customElements.define('rag-namespace-page', NamespacePage);
