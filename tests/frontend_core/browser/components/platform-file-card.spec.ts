/**
 * platform-file-card — itemKind=catalog: folder file-icon, sizeLabel, drop-target.
 */

import { fixture, html, expect } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/platform-file-card.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

describe('platform-file-card', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('renders folder file-icon and sizeLabel for itemKind=catalog', async () => {
        const el = await fixture<TestEl>(html`
            <platform-file-card
                item-kind="catalog"
                item-key="catalog:inbox"
                file-name="Inbox"
                size-label="3 files"
                type-label="Catalog"
            ></platform-file-card>
        `);
        const icon = qs(shadow(el), 'platform-icon[file-icon]');
        expect(icon).to.exist;
        expect(icon.name).to.equal('folder');
        expect(icon.getAttribute('size')).to.equal('32');
        expect(qs(shadow(el), '.title').textContent).to.equal('Inbox');
        expect(qs(shadow(el), '.meta').textContent).to.equal('3 files · Catalog');
    });

    it('keeps a static preview distinct from a pressable card and accepts index metadata', async function () {
        this.timeout(15_000);
        await ensureTokensLoaded();
        const host = await fixture<TestEl>(html`<div>
            <platform-file-card action="preview" file-name="Plan.pdf">
                <span slot="metadata">Indexed</span>
            </platform-file-card>
            <platform-file-card action="open" file-name="Plan.pdf"></platform-file-card>
        </div>`);
        const preview = qs(host, '[action="preview"]');
        const active = qs(host, '[action="open"]');
        const slot = qs<HTMLSlotElement>(shadow(preview), 'slot[name="metadata"]');
        expect(slot.assignedElements()).to.deep.equal([qs(preview, '[slot="metadata"]')]);
        const face = getComputedStyle(qs(shadow(preview), '.card'));
        expect(face.cursor).to.equal('default');
        expect(face.boxShadow).not.to.include('inset');
        expect(getComputedStyle(qs(shadow(active), '.card')).boxShadow).to.include('inset');
    });

    it('keeps preview status and removal independent of the file name', async () => {
        const card = await fixture<TestEl>(html`
            <platform-file-card action="preview" selectable file-name="Plan.pdf" file-size="12">
                <button slot="actions" type="button">Remove</button>
                <span slot="status">Uploading</span>
            </platform-file-card>
        `);
        const root = shadow(card);
        expect(qs(root, '.meta').textContent).to.equal('12 B');
        expect(root.querySelector('button, input')).to.equal(null);
        expect(qs(root, 'slot[name="status"]').assignedElements()).to.deep.equal([qs(card, '[slot="status"]')]);
        const events: string[] = [];
        for (const name of ['open', 'activate', 'select-toggle']) card.addEventListener(name, () => events.push(name));
        const remove = qs(card, 'button');
        remove.addEventListener('click', () => events.push('remove'));
        qs(root, '.title').click();
        remove.click();
        expect(events).to.deep.equal(['remove']);
    });

    it('throws when catalog has no sizeLabel', async () => {
        const el = await fixture<TestEl>(html`
            <platform-file-card item-kind="file" file-name="a.txt"></platform-file-card>
        `);
        el.itemKind = 'catalog';
        el.sizeLabel = '';
        const failure = el.updateComplete.then(
            () => {
                throw new Error('platform-file-card: expected throw for missing sizeLabel');
            },
            (error: any) => error,
        );
        const error = await failure;
        expect(String(error.message)).to.match(/sizeLabel required for itemKind=catalog/);
    });

    it('reflects drop-target on catalog card', async () => {
        const el = await fixture<TestEl>(html`
            <platform-file-card
                item-kind="catalog"
                file-name="Inbox"
                size-label="0 files"
                type-label="Catalog"
            ></platform-file-card>
        `);
        el.dropTarget = true;
        await el.updateComplete;
        expect(el.hasAttribute('drop-target')).to.equal(true);
    });
});
