/**
 * Полоса редактора документа собрана из токенов отступа, веса и трекинга.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, createAsyncOp, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import documentsEn from '../../../../core/i18n/translations/en/documents.json' with { type: 'json' };
import '../../../../apps/office/ui/pages/document-editor-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/document-editor-stage.png';
const TITLE = 'Untitled';

const documentEditorConfigOp = createAsyncOp({
    name: 'office/document_editor_config',
    silent: true,
    restMirror: { method: 'GET', path: '/documents/api/v1/documents/:file_id/editor-config' },
    request: () => new Promise(() => {}),
});

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function seedDocuments() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, documents: documentsEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'documents' },
        { source: 'system' },
    );
}

function editorRoot(): HTMLElement {
    const host = document.querySelector('office-document-editor-page');
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) {
        throw new Error('editor required');
    }
    return host;
}

function part(selector: string): HTMLElement {
    const node = editorRoot().shadowRoot?.querySelector(selector);
    if (!(node instanceof HTMLElement)) throw new Error(`${selector} required`);
    return node;
}

describe('document editor stage', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('documents');
        bootstrapTestBus({ factories: [documentEditorConfigOp] });
        seedDocuments();
        await loadTokens();
        await setViewport({ width: 1200, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('полоса редактора стоит на токенах отступа, веса и трекинга', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-base);letter-spacing:var(--tracking-tight);font-weight:var(--font-medium);padding:var(--space-2) var(--space-3);width:var(--space-8);"></span>
                <platform-island padding="none" style="display:block;width:760px;height:220px;">
                    <office-document-editor-page .fileId=${'file-1'} style="display:block;height:100%;"></office-document-editor-page>
                </platform-island>
            </div>
        `);
        seedDocuments();
        await waitUntil(
            () => part('.stage-title').textContent === TITLE
                && (editorRoot().shadowRoot?.textContent?.includes('Saved') ?? false)
                && editorRoot().shadowRoot?.querySelector('.skeleton-page') instanceof HTMLElement,
            'stage ready',
            { timeout: 4000 },
        );
        const probe = document.querySelector('#probe');
        if (!(probe instanceof HTMLElement)) throw new Error('probe required');
        const probeStyle = getComputedStyle(probe);
        const title = getComputedStyle(part('.stage-title'));
        const bar = getComputedStyle(part('.stage-bar'));
        const back = getComputedStyle(part('.stage-back'));
        expect(title.fontWeight).to.equal(probeStyle.fontWeight);
        expect(title.letterSpacing).to.equal(probeStyle.letterSpacing);
        expect(bar.paddingTop).to.equal(probeStyle.paddingTop);
        expect(bar.paddingLeft).to.equal(probeStyle.paddingRight);
        expect(back.width).to.equal(probeStyle.width);
        expect(back.height).to.equal(probeStyle.width);

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
