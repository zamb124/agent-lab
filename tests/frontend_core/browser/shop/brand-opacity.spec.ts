/**
 * Марка витрины: кнопки AI гаснут общей непрозрачностью без названия и на время загрузки.
 * Обложка и логотип при загрузке файла тоже не принимают клик.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import shopRu from '../../../../core/i18n/translations/ru/shop.json' with { type: 'json' };
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import {
    shopUpdateOp,
    shopAiGenerateCoverOp,
    shopAiGenerateLogoOp,
} from '../../../../apps/shop/ui/events/resources/shop.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/shop/ui/components/shop-brand-editor.js';

const READY_SHOT = '/tmp/shop-brand-ready.png';
const DISABLED_SHOT = '/tmp/shop-brand-disabled.png';
const UPLOAD_SHOT = '/tmp/shop-brand-upload.png';
const realRequest = platformWs.request;

type BrandEditor = HTMLElement & {
    shopName: string;
    description: string;
    coverFileId: string;
    logoFileId: string;
    updateComplete: Promise<boolean>;
};

function isBrand(el: Element): el is BrandEditor {
    return el instanceof HTMLElement
        && 'shopName' in el
        && typeof el.shopName === 'string'
        && 'description' in el
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function editor(): BrandEditor {
    const el = document.querySelector('shop-brand-editor');
    if (el === null || !isBrand(el)) throw new Error('brand editor required');
    return el;
}

function fab(root: BrandEditor, kind: 'cover-ai' | 'logo-ai'): HTMLButtonElement {
    const button = shadow(root).querySelector(`button.fab.${kind}`);
    if (!(button instanceof HTMLButtonElement)) throw new Error(`brand ${kind} required`);
    return button;
}

function cover(root: BrandEditor): HTMLButtonElement {
    const button = shadow(root).querySelector('button.cover');
    if (!(button instanceof HTMLButtonElement)) throw new Error('brand cover required');
    return button;
}

function seedShop(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, shop: shopRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'shop' },
        { source: 'system' },
    );
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    if (box.width < 320 || box.height < 160 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`brand clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('shop brand opacity', function () {
    this.timeout(20_000);
    let restoreFetch = (): void => {};

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('shop');
        platformWs.request = () => Promise.resolve({ call_id: 'call-1' });
        const realFetch = window.fetch.bind(window);
        window.fetch = () => new Promise(() => {});
        restoreFetch = () => {
            window.fetch = realFetch;
        };
        bootstrapTestBus({
            factories: [platformFileCreateOp, shopUpdateOp, shopAiGenerateCoverOp, shopAiGenerateLogoOp],
        });
        seedShop();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 860 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        restoreFetch();
        fixtureCleanup();
    });

    it('кнопки марки без названия гаснут общей непрозрачностью', async () => {
        let aiCalls = 0;
        platformWs.request = (opts) => {
            aiCalls += 1;
            if (opts.type !== 'shop/ai/generate_cover_requested' && opts.type !== 'shop/ai/generate_logo_requested') {
                throw new Error(`unexpected brand command ${opts.type}`);
            }
            return Promise.resolve({ call_id: `call-${aiCalls}` });
        };
        await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <div style="padding:24px;">
                <platform-island data-shot="brand" style="display:block;width:720px;">
                    <shop-brand-editor shop-id="shop-yard" shop-name="Северная верфь" description="Корпус и палуба"></shop-brand-editor>
                </platform-island>
            </div>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('brand opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        const root = editor();
        await elementUpdated(root);
        seedShop();
        await waitUntil(() => fab(root, 'cover-ai').textContent !== null && fab(root, 'cover-ai').textContent.includes('Сгенерировать обложку'), 'cover label', { timeout: 3000 });

        const island = document.querySelector('platform-island[data-shot="brand"]');
        if (!(island instanceof HTMLElement) || island.shadowRoot === null) throw new Error('brand island required');
        const content = island.shadowRoot.querySelector('.island-content');
        if (!(content instanceof HTMLElement)) throw new Error('island content required');
        expect(getComputedStyle(content).paddingTop).to.equal('24px');
        expect(getComputedStyle(content).paddingLeft).to.equal('24px');

        const hint = shadow(root).querySelector('.hint');
        if (!(hint instanceof HTMLElement) || hint.textContent === null) throw new Error('brand hint required');
        expect(hint.textContent.trim()).to.equal('Логотип и обложка — первое, что видит гость на витрине');
        expect(fab(root, 'cover-ai').disabled).to.equal(false);
        expect(fab(root, 'logo-ai').disabled).to.equal(false);
        expect(getComputedStyle(fab(root, 'cover-ai')).opacity).to.equal('1');
        expect(getComputedStyle(fab(root, 'logo-ai')).opacity).to.equal('1');
        expect(cover(root).disabled).to.equal(false);
        expect(cover(root).getAttribute('title')).to.equal('Обложка витрины');
        await shoot(island, READY_SHOT);

        root.shopName = '   ';
        await elementUpdated(root);
        expect(fab(root, 'cover-ai').disabled).to.equal(true);
        expect(fab(root, 'logo-ai').disabled).to.equal(true);
        expect(getComputedStyle(fab(root, 'cover-ai')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(fab(root, 'logo-ai')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(fab(root, 'cover-ai')).cursor).to.equal('default');
        expect(cover(root).disabled).to.equal(false);
        fab(root, 'cover-ai').click();
        fab(root, 'logo-ai').click();
        expect(aiCalls).to.equal(0);
        await shoot(island, DISABLED_SHOT);

        root.shopName = 'Северная верфь';
        await elementUpdated(root);
        expect(fab(root, 'cover-ai').disabled).to.equal(false);
        expect(getComputedStyle(fab(root, 'cover-ai')).opacity).to.equal('1');

        const logoFile = new File([new Uint8Array([137, 80, 78, 71])], 'logo.png', { type: 'image/png' });
        getPlatformBus().dispatch('platform/file_create/requested', { file: logoFile, spec: '{}' }, { source: 'local' });
        await waitUntil(() => fab(root, 'cover-ai').disabled === true, 'brand upload', { timeout: 3000 });
        expect(fab(root, 'logo-ai').disabled).to.equal(true);
        expect(cover(root).disabled).to.equal(true);
        expect(getComputedStyle(fab(root, 'cover-ai')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(fab(root, 'logo-ai')).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(cover(root)).opacity).to.equal('1');
        const logo = shadow(root).querySelector('button.logo');
        if (!(logo instanceof HTMLButtonElement)) throw new Error('brand logo required');
        expect(logo.disabled).to.equal(true);
        expect(getComputedStyle(logo).opacity).to.equal('1');
        fab(root, 'cover-ai').click();
        expect(aiCalls).to.equal(0);
        await shoot(island, UPLOAD_SHOT);

        getPlatformBus().dispatch('platform/file_create/succeeded', {
            result: { file_id: 'file-logo' },
        }, { source: 'local' });
        await waitUntil(() => fab(root, 'cover-ai').disabled === false, 'brand idle', { timeout: 3000 });
        fab(root, 'cover-ai').click();
        await waitUntil(() => aiCalls === 1, 'cover generate', { timeout: 3000 });
        expect(fab(root, 'cover-ai').disabled).to.equal(false);
        const spinner = shadow(root).querySelector('button.fab.cover-ai platform-spinner');
        if (!(spinner instanceof HTMLElement)) throw new Error('cover spinner required');
        getPlatformBus().dispatch('shop/ai_call/finished', {
            call_id: 'call-1',
            status: 'failed',
            error: 'Не удалось собрать обложку',
        }, { source: 'local' });
        await waitUntil(() => shadow(root).querySelector('button.fab.cover-ai platform-spinner') === null, 'cover settled', { timeout: 3000 });
        expect(fab(root, 'cover-ai').disabled).to.equal(false);
        const reason = shadow(root).textContent;
        if (reason === null || reason.includes('Не удалось собрать обложку')) {
            throw new Error('brand editor must not paint the ai error');
        }
    });
});
