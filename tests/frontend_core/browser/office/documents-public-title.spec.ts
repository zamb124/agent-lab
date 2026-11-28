/**
 * Публичный просмотр документа: тот же заголовок и тот же отступ, что у острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { createAsyncOp } from '@platform/lib/events/index.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/office/ui/pages/office-public-preview-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/documents-public-title.png';
const TITLE = 'Договор';
const TOKEN = 'share-1';

const publicResolveOp = createAsyncOp({
    name: 'office/public_resolve',
    silent: true,
    restMirror: { method: 'GET', path: '/documents/api/v1/public/resolve/:token' },
    request: async () => ({ resource_kind: 'catalog', title: TITLE }),
});

const publicOpenOp = createAsyncOp({
    name: 'office/public_open',
    silent: true,
    restMirror: { method: 'GET', path: '/documents/api/v1/public/open/:token' },
    request: async () => {
        throw new Error('public open is not part of this test');
    },
});

const publicCatalogItemsOp = createAsyncOp({
    name: 'office/public_catalog_items',
    silent: true,
    restMirror: { method: 'GET', path: '/documents/api/v1/public/catalog/:token/items' },
    request: async () => ({
        items: [{ file_id: 'file-1', title: 'Спецификация' }],
    }),
});

const publicCatalogBindingOpenOp = createAsyncOp({
    name: 'office/public_catalog_binding_open',
    silent: true,
    restMirror: { method: 'GET', path: '/documents/api/v1/public/catalog/:token/files/:file_id/open' },
    request: async () => {
        throw new Error('catalog open is not part of this test');
    },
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

function titleEl(selector: string): HTMLElement | null {
    const host = document.querySelector(selector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) return null;
    const title = host.shadowRoot.querySelector('.title');
    return title instanceof HTMLElement ? title : null;
}

function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return { size: style.fontSize, weight: style.fontWeight, tracking: style.letterSpacing };
}

function contentInset(hostSelector: string, innerSelector: string): number {
    const host = document.querySelector(hostSelector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) {
        throw new Error(`${hostSelector} required`);
    }
    const inner = host.shadowRoot.querySelector(innerSelector);
    if (!(inner instanceof HTMLElement)) throw new Error(`${innerSelector} required`);
    return Math.round(inner.getBoundingClientRect().left - host.getBoundingClientRect().left);
}

describe('documents public title', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({
            factories: [publicResolveOp, publicOpenOp, publicCatalogItemsOp, publicCatalogBindingOpenOp],
        });
        await loadTokens();
        await setViewport({ width: 1400, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('общий документ стоит тем же заголовком и с тем же отступом, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="island" style="display:block;width:520px;height:220px;">
                    <page-header id="header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="preview-island" padding="none" style="display:block;width:520px;height:280px;">
                    <office-public-preview-page id="preview" .token=${TOKEN} style="height:100%;"></office-public-preview-page>
                </platform-island>
            </div>
        `);
        await waitUntil(
            () => titleEl('#header')?.textContent === TITLE
                && titleEl('#preview')?.textContent === TITLE
                && (document.querySelector('#preview')?.shadowRoot?.textContent?.includes('Спецификация') ?? false),
            'preview ready',
            { timeout: 4000 },
        );
        const header = titleEl('#header');
        const preview = titleEl('#preview');
        if (header === null || preview === null) throw new Error('titles required');
        const headerMetrics = metrics(header);
        const previewMetrics = metrics(preview);
        expect(previewMetrics.size).to.equal(headerMetrics.size);
        expect(previewMetrics.weight).to.equal(headerMetrics.weight);
        expect(previewMetrics.tracking).to.equal(headerMetrics.tracking);
        const previewInset = contentInset('#preview', '.head platform-icon');
        const headerHost = document.querySelector('#header');
        const island = document.querySelector('#island');
        if (!(headerHost instanceof HTMLElement) || !(island instanceof HTMLElement)) {
            throw new Error('header island required');
        }
        const headerInset = Math.round(header.getBoundingClientRect().left - island.getBoundingClientRect().left);
        expect(previewInset).to.equal(headerInset);
        expect(previewInset).to.be.greaterThan(0);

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
