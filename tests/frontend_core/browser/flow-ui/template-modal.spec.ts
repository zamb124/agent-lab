/**
 * Галерея шаблонов: карточки из ``GET /flow-ui/templates`` (реальная галерея ``templates.json``),
 * фильтр по категории и поиску, детальный просмотр с живым холстом каждого шаблона без ошибок
 * блоков, «Применить» отдаёт документ в ``onApply`` и закрывает модалку.
 */

import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { WsTransportError } from '@platform/lib/events/factories/_transport.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { blockElement, pageRenderRoot } from '@platform/lib/flow-ui/editor/selection.js';
import { iterBlocks } from '@platform/lib/flow-ui/runtime/flow-ui-store.js';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import templatesPage from '../../../fixtures/flow_ui/templates.json' with { type: 'json' };
import { flowUiTemplatesOp } from '../../../../apps/flows/ui/events/resources/flow-ui.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/flows/ui/modals/flows-interface-template-modal.js';
import { qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const TAG = 'flows-interface-template-modal';

async function seedTranslations(bus: ReturnType<typeof bootstrapTestBus>) {
    await waitUntil(
        () => {
            const i18n = bus.getState().i18n;
            if (i18n.loading) {
                return false;
            }
            const bundle = i18n.translations[i18n.locale];
            return Boolean(bundle && typeof bundle === 'object' && bundle.platform);
        },
        'i18n bootstrap settled',
        { timeout: 15_000 },
    );
    const locale = bus.getState().i18n.locale;
    const previous = bus.getState().i18n.translations[locale] || {};
    bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale, bundle: { ...previous, flows: flowsEn } }, { source: 'system' });
    bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'flows' }, { source: 'system' });
}

async function openModal(props: Record<string, unknown>) {
    const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
    getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'flows.interface_template', props });
    await elementUpdated(stack);
    const modal = [...qsa(document!, TAG)].at(-1);
    if (!modal) throw new Error('Expected mounted modal');
    await waitUntil(() => qsa(modal.renderRoot, 'flows-interface-template-card').length === templatesPage.total, 'gallery did not load', { timeout: 8000 });
    return modal;
}

function cards(modal: TestEl) {
    return [...qsa(modal.renderRoot, 'flows-interface-template-card')].map((card) => card.template.template_id);
}

function categoryButton(modal: TestEl, category: 'all' | 'forms') {
    const control = qs(modal.renderRoot, 'platform-segmented-control');
    const label = flowsEn.interface_editor[`template_category_${category}`];
    const button = qsa(shadow(control), 'button').find(node => node.textContent?.trim() === label);
    if (!button) throw new Error(`category missing: ${category}`);
    return button;
}

function button(modal: TestEl, label: string) {
    return [...qsa(modal.renderRoot, 'platform-button')].find((node) => node.textContent.trim() === label);
}

describe('flows-interface-template-modal', function () {
    this.timeout(30_000);

    let originalWsRequest: typeof platformWs.request;

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [flowUiTemplatesOp] });
        await seedTranslations(getPlatformBus());
        originalWsRequest = platformWs.request;
        platformWs.request = async (opts) => {
            if (opts.type === 'flows/flow_ui/templates_requested') {
                return templatesPage;
            }
            return originalWsRequest.call(platformWs, opts);
        };
    });

    afterEach(() => {
        platformWs.request = originalWsRequest;
        fixtureCleanup();
        for (const leftover of qsa(document!, TAG)) leftover.remove();
    });

    it('distinguishes a failed request from empty search and reloads on retry', async () => {
        const load = platformWs.request;
        platformWs.request = async opts => {
            if (opts.type !== 'flows/flow_ui/templates_requested') return load(opts);
            throw new WsTransportError('offline', 'unavailable');
        };
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'flows.interface_template', props: {} });
        await elementUpdated(stack);
        const modal = qs(document, TAG);
        await waitUntil(() => modal._templates.error !== null, 'request failed');
        await elementUpdated(modal);
        const error = qs(shadow(modal), 'platform-empty-state');
        expect(error.title).to.equal(flowsEn.interface_editor.template_failed);
        platformWs.request = load;
        qs(shadow(qs(error, 'platform-button')), 'button').click();
        await waitUntil(() => cards(modal).length === templatesPage.total, 'templates loaded', { timeout: 8000 });
    });

    it('lists the whole gallery and filters by category and search', async () => {
        const modal = await openModal({ onApply: () => {} });
        expect(cards(modal)).to.deep.equal(templatesPage.items.map((template) => template.template_id));
        expect(categoryButton(modal!, 'all').getAttribute('aria-pressed')).to.equal('true');

        categoryButton(modal!, 'forms').click();
        await elementUpdated(modal!);
        expect(cards(modal)).to.deep.equal(templatesPage.items.filter((template) => template.category === 'forms').map((template) => template.template_id));

        categoryButton(modal!, 'all').click();
        await elementUpdated(modal!);
        expect(cards(modal)).to.have.length(templatesPage.total);

        modal._query = '  REQUEST FORM ';
        await elementUpdated(modal!);
        expect(cards(modal)).to.deep.equal(['lead_form']);

        modal._query = 'avatar';
        await elementUpdated(modal!);
        expect(cards(modal)).to.deep.equal(templatesPage.items.filter((template) => template.description.toLowerCase().includes('avatar')).map((template) => template.template_id));

        modal._query = 'nothing like this';
        await elementUpdated(modal!);
        expect(cards(modal)).to.deep.equal([]);
        expect(qs(modal.renderRoot, 'platform-empty-state').getAttribute('title')).to.contain(flowsEn.interface_editor.template_empty);
    });

    it('renders every gallery template on the detail canvas without block errors', async () => {
        const modal = await openModal({ onApply: () => {} });
        for (const template of templatesPage.items) {
            modal._detailId = template.template_id;
            await elementUpdated(modal!);
            const canvas = qs(modal.renderRoot, '.detail-preview platform-flow-ui');
            expect(canvas, template.template_id).to.exist;
            const expected = [...iterBlocks(template!.document!.pages[0]!.blocks)].map((block) => block.block_id);
            await waitUntil(
                () => pageRenderRoot(canvas) !== null && expected.every((id) => blockElement(canvas, id) !== null),
                `${template.template_id}: blocks did not render`,
                { timeout: 8000 },
            );
            expect(qsa(pageRenderRoot(canvas)!, '[data-render-error]'), template.template_id).to.have.length(0);
            expect(qs(modal.renderRoot, '.detail-title').textContent).to.equal(template.title);
            expect(qs(modal.renderRoot, '.detail-side .category').textContent).to.equal((flowsEn.interface_editor as Record<string, string>)[`template_category_${template.category}`]);
            modal._detailId = '';
            await elementUpdated(modal!);
        }
    });

    it('opens the detail from a card, goes back, and applies the document once', async () => {
        const applied: unknown[] = [];
        const modal = await openModal({ onApply: (document: Record<string, unknown>) => applied.push(document) });
        const card = qs(modal.renderRoot, 'flows-interface-template-card');
        card.dispatchEvent(new CustomEvent('template-select', { detail: { templateId: 'dashboard' }, bubbles: true, composed: true }));
        await elementUpdated(modal!);
        expect(modal._detailId).to.equal('dashboard');
        expect(qs(modal.renderRoot, '.hint').textContent).to.equal(flowsEn.interface_editor.template_replace_hint);

        button(modal, flowsEn.interface_editor.template_back)!.click();
        await elementUpdated(modal!);
        expect(modal._detailId).to.equal('');
        expect(cards(modal)).to.have.length(templatesPage.total);

        modal._detailId = 'dashboard';
        await elementUpdated(modal!);
        button(modal, flowsEn.interface_editor.template_apply)!.click();
        await elementUpdated(modal!);
        const dashboard = templatesPage.items.find((template) => template.template_id === 'dashboard');
        expect(applied).to.deep.equal([dashboard!.document]);
        await waitUntil(() => getPlatformBus().getState().modals.stack.length === 0, 'modal did not close', { timeout: 4000 });
    });

    it('refuses to apply without an onApply callback', async () => {
        const modal = await openModal({});
        expect(() => modal._apply(templatesPage.items[0])).to.throw(/onApply callback is required/);
    });
});
