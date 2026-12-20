/**
 * Карточка шаблона галереи: живой уменьшенный рендер ``<platform-flow-ui editing>`` появляется
 * при попадании во viewport, выбор — событие ``template-select {templateId}``.
 */

import { sendKeys } from '@web/test-runner-commands';
import { elementUpdated, expect, fixture, fixtureCleanup, html, oneEvent, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { blockElement } from '@platform/lib/flow-ui/editor/selection.js';
import '../../../../apps/flows/ui/components/interface-editor/flows-interface-template-card.js';
import { q, qs, shadow, type TestEl } from '../helpers/dom.js';

const TEMPLATE = {
    template_id: 'lead_form',
    title: 'Форма заявки',
    description: 'Имя, email и кнопка отправки',
    icon: 'file-text',
    document: {
        start_page_id: 'main',
        pages: [{
            page_id: 'main',
            title: 'Заявка',
            blocks: [
                { block_id: 'title', type: 'heading', visible_when: null, text: 'Оставьте заявку', level: 2 },
                { block_id: 'send', type: 'button', visible_when: null, label: 'Отправить', action: { name: 'submit', payload: {} }, variant: 'primary' },
            ],
        }],
    },
};

describe('flows-interface-template-card', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ factories: [] });
    });

    afterEach(() => fixtureCleanup());

    it('mounts the live preview once visible and renders title and description', async () => {
        const element = await fixture<TestEl>(html`<flows-interface-template-card .template=${TEMPLATE} style="display:block;width:320px"></flows-interface-template-card>`);
        await waitUntil(() => q(element.renderRoot, 'platform-flow-ui') !== null, 'preview did not mount', { timeout: 8000 });
        const preview = qs(element.renderRoot, 'platform-flow-ui');
        expect(preview.editing).to.equal(true);
        await waitUntil(() => blockElement(preview, 'title') !== null, 'preview page did not render', { timeout: 8000 });
        expect(blockElement(preview, 'title')?.textContent).to.contain('Оставьте заявку');
        const card = shadow(qs(element.renderRoot, 'platform-picker-card'));
        expect(qs(element.renderRoot, '[slot="preview"]').inert).to.equal(true);
        expect(qs(card, '.picker-title').textContent).to.contain('Форма заявки');
        expect(qs(card, '.picker-subtitle').textContent).to.equal('Имя, email и кнопка отправки');
    });

    it('emits template-select with the template id on click and keyboard', async () => {
        const element = await fixture<TestEl>(html`<flows-interface-template-card .template=${TEMPLATE}></flows-interface-template-card>`);
        const card = qs(shadow(qs(element.renderRoot, 'platform-picker-card')), 'button.picker-card');
        const clicked = oneEvent(element, 'template-select');
        card.click();
        expect((await clicked).detail).to.deep.equal({ templateId: 'lead_form' });

        const pressed = oneEvent(element, 'template-select');
        card.focus();
        await sendKeys({press:'Enter'});
        expect((await pressed).detail).to.deep.equal({ templateId: 'lead_form' });

        element.selected = true;
        await elementUpdated(element);
        expect(element.hasAttribute('selected')).to.equal(true);
    });
});
