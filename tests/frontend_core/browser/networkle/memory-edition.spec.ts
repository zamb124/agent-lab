import { expect, fixture, fixtureCleanup, html, nextFrame } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { qs, shadow } from '../helpers/dom.js';
import { createEditionDraft } from '../../../../apps/networkle/ui/components/networkle-memory-edition.js';

describe('Memory publication review', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ factories: [] });
    });
    afterEach(() => {
        fixtureCleanup();
        resetPlatformState();
    });

    it('requires a source and an explicit confirmation, keeping draft edits out of the original', async () => {
        const initial = createEditionDraft({
            title: 'Staff guide', description: 'Guidelines', publication_id: 'staff',
            revision: 2, publisher_id: 'system',
        });
        const editor = await fixture<HTMLElement>(html`<networkle-memory-edition .initial=${initial}></networkle-memory-edition>`);
        const root = shadow(editor);
        const submitted: unknown[] = [];
        editor.addEventListener('publish-edition', event => {
            if (event instanceof CustomEvent) submitted.push(event.detail);
        });
        const advance = () => qs(root, '[data-advance]');
        const fill = async (index: number, value: string) => {
            const field = root.querySelectorAll<HTMLElement>('article platform-field')[index];
            if (!field) throw new Error('missing article field');
            const widget = qs(shadow(field), 'platform-field-string, platform-field-text');
            const input = qs<HTMLInputElement | HTMLTextAreaElement>(shadow(widget), 'input, textarea');
            input.value = value;
            input.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
            await nextFrame();
        };
        await nextFrame();
        expect(root.textContent).to.include('staff · 3');
        await fill(0, 'Terms');
        await fill(1, 'First article');
        await fill(2, 'invalid');
        expect(advance().hasAttribute('disabled')).to.equal(true);
        await fill(2, 'https://example.org/terms');
        expect(advance().hasAttribute('disabled')).to.equal(false);
        advance().click();
        await nextFrame();
        expect(root.textContent).to.include('First article');
        expect(submitted).to.have.length(0);
        qs(root, '.actions platform-button').click();
        await nextFrame();
        await fill(1, 'Revised article');
        advance().click();
        await nextFrame();
        expect(submitted).to.have.length(0);
        advance().click();
        expect(submitted).to.deep.equal([{
            ...initial, revision: 3, manifest: { articles: [
                { title: 'Terms', text: 'Revised article', source_url: 'https://example.org/terms' },
            ] },
        }]);
        expect(initial.manifest.articles[0]?.text).to.equal('');
    });
});
