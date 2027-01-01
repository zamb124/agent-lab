/**
 * platform-picker-card — selectable glass card smoke tests.
 */

import { sendKeys } from '@web/test-runner-commands';
import { fixture, html, expect, oneEvent } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { renderNamespaceTemplates } from '@platform/lib/components/namespace-template-picker.js';
import { pickerGridStyles } from '@platform/lib/components/platform-picker-card.js';
import '@platform/lib/components/platform-button.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

describe('platform-picker-card', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('activates once per keypress and keeps the secondary action independent', async () => {
        const el = await fixture<TestEl>(html`
            <platform-picker-card icon="code" icon-background="var(--accent)" value="script" title="Script">
                <platform-button slot="action">Add</platform-button>
            </platform-picker-card>
        `);
        let selections = 0;
        let additions = 0;
        el.addEventListener('select', () => selections++);
        const action = qs(el, 'platform-button');
        action.addEventListener('click', () => additions++);
        const card = qs(shadow(el), '.picker-card');
        const icon = qs(shadow(el), '.picker-icon');
        expect(icon.offsetWidth).to.equal(icon.offsetHeight);
        card.focus();
        try {
            await sendKeys({down:'Space'});
            expect(selections).to.equal(0);
        } finally {
            await sendKeys({up:'Space'});
        }
        expect(selections).to.equal(1);
        await sendKeys({press:'Enter'});
        expect(selections).to.equal(2);
        expect(qs(shadow(el), 'slot[name="action"]').assignedElements()).to.deep.equal([action]);
        qs(shadow(action), 'button').click();
        expect(additions).to.equal(1);
        expect(selections).to.equal(2);
        el.disabled = true;
        await el.updateComplete;
        expect(shadow(el).querySelector('slot[name="action"]')).to.equal(null);
        expect(card.matches('button:disabled')).to.be.true;
        card.blur();
        card.focus();
        expect(shadow(el).activeElement).not.to.equal(card);
    });

    it('fits namespace templates into a narrow dialog with and without identifiers', async () => {
        await ensureTokensLoaded();
        const id = 'workspace_'.repeat(5);
        for (const showId of [false, true]) {
            const selections: string[] = [];
            const stage = await fixture<TestEl>(html`<div style="width:160px">
                ${renderNamespaceTemplates({
                    items: [{ template_id: id, name: 'Research', icon: ' ' }],
                    loading: false, selected: id, showId,
                    emptyTitle: 'No templates', noDescription: 'Description unavailable',
                    onSelect: value => selections.push(value),
                })}
            </div>`);
            const style = document.createElement('style');
            style.textContent = pickerGridStyles.cssText;
            stage.append(style);
            const picker = qs(stage, 'platform-picker-card');
            const button = qs(shadow(picker), 'button');
            expect(getComputedStyle(button).borderRadius).to.equal('16px');
            expect(button.getAttribute('aria-pressed')).to.equal('true');
            expect(button.textContent).to.include('Description unavailable');
            expect(picker.textContent?.includes(id)).to.equal(showId);
            expect(stage.scrollWidth).to.equal(stage.clientWidth);
            expect(button.scrollWidth).to.equal(button.clientWidth);
            button.click();
            expect(selections).to.deep.equal([id]);
        }
    });

    it('keeps long names inside a narrow panel for all grid densities', async () => {
        const stage = await fixture<TestEl>(html`<div style="width:128px">
            <div class="picker-grid"><platform-picker-card title="OneVeryLongUnbrokenIdentifier"></platform-picker-card></div>
        </div>`);
        const style = document.createElement('style');
        style.textContent = pickerGridStyles.cssText;
        stage.append(style);
        const grid = qs(stage, '.picker-grid');
        for (const variant of ['', 'picker-grid--catalog', 'picker-grid--compact']) {
            grid.className = 'picker-grid ' + variant;
            expect(grid.scrollWidth).to.be.at.most(stage.clientWidth);
        }
    });

    it('renders title, subtitle, and selected state', async () => {
        const el = await fixture<TestEl>(html`
            <platform-picker-card
                selected
                icon="shield"
                title="Any sender"
                subtitle="Accept messages from any source"
                value="any"
            ></platform-picker-card>
        `);
        const card = qs(shadow(el), '.picker-card');
        expect(card).to.exist;
        expect(card.getAttribute('aria-pressed')).to.equal('true');
        expect(shadow(el).textContent).to.include('Any sender');
        expect(shadow(el).textContent).to.include('Accept messages from any source');
    });

    it('emits select with value on click', async () => {
        const el = await fixture<TestEl>(html`
            <platform-picker-card
                title="Preset"
                value="preset-a"
            ></platform-picker-card>
        `);
        const card = qs(shadow(el), '.picker-card');
        setTimeout(() => (card as TestEl).click());
        const ev = await oneEvent(el, 'select');
        expect((ev as CustomEvent).detail.value).to.equal('preset-a');
    });

    it('shows a preview in place of the icon without adding a second focus target', async () => {
        const card = await fixture<TestEl>(html`
            <platform-picker-card value="form" icon="list" title="Form">
                <div slot="preview" inert aria-hidden="true">Aa</div>
            </platform-picker-card>
        `);
        const preview = qs(card, '[slot="preview"]');
        expect(preview.assignedSlot?.name).to.equal('preview');
        expect(qs(shadow(card), '.picker-icon').getClientRects()).to.have.length(0);
        expect(qs(shadow(card), 'button.picker-card').tabIndex).to.equal(0);
    });

    it('does not emit select when disabled', async () => {
        const el = await fixture<TestEl>(html`
            <platform-picker-card
                disabled
                title="Locked"
                value="locked"
            ></platform-picker-card>
        `);
        let fired = false;
        el.addEventListener('select', () => {
            fired = true;
        });
        const card = qs(shadow(el), '.picker-card');
        (card as TestEl).click();
        await new Promise((resolve) => setTimeout(resolve, 0));
        expect(fired).to.equal(false);
    });

    it('keeps the row action outside the hit area and text of a long entry', async () => {
        await ensureTokensLoaded();
        let selections = 0;
        let settings = 0;
        const el = await fixture<TestEl>(html`
            <platform-picker-card row style="width:280px" icon="folder"
                title="long_workspace_name_without_breaks" subtitle="Описание"
                @select=${() => selections++}>
                <platform-button slot="action" icon-only icon="settings" aria-label="Настройки"
                    @click=${() => settings++}></platform-button>
            </platform-picker-card>
        `);
        const root = shadow(el);
        const card = qs(root, '.picker-card');
        const action = qs(el, 'platform-button');
        expect(card.hasAttribute('aria-pressed')).to.be.false;
        expect(el.scrollWidth).to.be.at.most(el.clientWidth);
        expect(qs(root, '.picker-title').getBoundingClientRect().right)
            .to.be.at.most(action.getBoundingClientRect().left);
        qs(shadow(action), 'button').click();
        expect(settings).to.equal(1);
        expect(selections).to.equal(0);
        card.focus();
        await sendKeys({press:'Enter'});
        expect(selections).to.equal(1);
    });
});
