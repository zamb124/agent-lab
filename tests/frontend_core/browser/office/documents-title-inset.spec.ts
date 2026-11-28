/**
 * Проводник документов: заголовок корня того же кегля, что page-header,
 * а отступ тулбара равен краю острова.
 */

import { LitElement, html as litHtml } from 'lit';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import documentsEn from '../../../../core/i18n/translations/en/documents.json' with { type: 'json' };
import { documentsExplorerStyles } from '../../../../apps/office/ui/styles/documents-explorer.styles.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/office/ui/components/office-file-toolbar.js';
import { qs, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/documents-title-inset.png';

class DocsInsetProbe extends LitElement {
    static override styles = [documentsExplorerStyles];

    override render() {
        return litHtml`<div class="main-toolbar"><slot></slot></div>`;
    }
}

if (customElements.get('docs-inset-probe') === undefined) {
    customElements.define('docs-inset-probe', DocsInsetProbe);
}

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

function titleOf(selector: string): HTMLElement {
    const host = document.querySelector(selector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) {
        throw new Error(`${selector} required`);
    }
    const title = host.shadowRoot.querySelector('.title');
    if (!(title instanceof HTMLElement)) throw new Error(`${selector} title required`);
    return title;
}

function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return { size: style.fontSize, weight: style.fontWeight, tracking: style.letterSpacing };
}

function islandInset(island: HTMLElement, title: HTMLElement): number {
    return title.getBoundingClientRect().left - island.getBoundingClientRect().left;
}

describe('documents explorer title', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('documents');
        bootstrapTestBus();
        seedDocuments();
        await loadTokens();
        await setViewport({ width: 1800, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('заголовок документов стоит на том же крае и тем же кеглем, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="tasks-island" style="display:block;width:480px;height:280px;">
                    <page-header id="tasks" title="Задачи" subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="docs-island" padding="none" style="display:block;width:1100px;height:280px;">
                    <docs-inset-probe>
                        <office-file-toolbar id="docs" page-title="Документы"></office-file-toolbar>
                    </docs-inset-probe>
                </platform-island>
            </div>
        `);
        await waitUntil(
            () => titleOf('#tasks').textContent === 'Задачи' && titleOf('#docs').textContent === 'Документы',
            'titles ready',
            { timeout: 4000 },
        );
        seedDocuments();

        const tasksIsland = document.querySelector('#tasks-island');
        const docsIsland = document.querySelector('#docs-island');
        const probe = document.querySelector('docs-inset-probe');
        if (!(tasksIsland instanceof HTMLElement) || !(docsIsland instanceof HTMLElement) || !(probe instanceof HTMLElement) || probe.shadowRoot === null) {
            throw new Error('comparison islands required');
        }
        const islandPad = getComputedStyle(qs(shadow(tasksIsland as TestEl), '.island-content')).paddingLeft;
        const toolbarPad = getComputedStyle(qs(shadow(probe as TestEl), '.main-toolbar')).paddingLeft;
        expect(toolbarPad).to.equal(islandPad);
        expect(islandPad).to.not.equal('0px');

        const tasks = metrics(titleOf('#tasks'));
        const docs = metrics(titleOf('#docs'));
        expect(docs.size).to.equal(tasks.size);
        expect(docs.weight).to.equal(tasks.weight);
        expect(docs.tracking).to.equal(tasks.tracking);
        expect(Math.abs(islandInset(tasksIsland, titleOf('#tasks')) - islandInset(docsIsland, titleOf('#docs')))).to.be.below(0.5);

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
