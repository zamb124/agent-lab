import { createRef } from 'lit/directives/ref.js';
import { renderFileInput } from '@platform/lib/components/file-input.js';
import { fixture, html, expect } from '../helpers/render.js';

describe('File input', () => {
    it('reopens for the same file without reactivating the drop target', async () => {
        let activations = 0;
        const picked: string[] = [];
        const root = await fixture(html`<div @click=${() => activations++}>
            ${renderFileInput({
                id: 'upload', dataRole: 'photo', accept: 'image/*', capture: 'environment', multiple: true,
                onChange: (event) => {
                    const target = event.target;
                    if (!(target instanceof HTMLInputElement) || !target.files?.[0]) throw new Error('Expected a file');
                    picked.push(target.files[0].name);
                },
            })}
        </div>`);
        const input = root.querySelector('input');
        if (!input) throw new Error('File input missing');
        expect(input.hidden).to.equal(true);
        expect(input.accept).to.equal('image/*');
        expect(input.getAttribute('capture')).to.equal('environment');
        expect(input.multiple).to.equal(true);
        expect(input.id).to.equal('upload');
        expect(input.dataset.role).to.equal('photo');
        const sample = new File(['A'], 'a.png', { type: 'image/png' });
        for (let pass = 0; pass < 2; pass++) {
            input.dispatchEvent(new MouseEvent('click', { bubbles: true }));
            expect(input.value).to.equal('');
            const transfer = new DataTransfer();
            transfer.items.add(sample);
            input.files = transfer.files;
            input.dispatchEvent(new Event('change', { bubbles: true }));
        }
        expect(picked).to.deep.equal(['a.png', 'a.png']);
        expect(activations).to.equal(0);
    });

    it('preserves the reference, folder picker and disabled state', async () => {
        const inputRef = createRef<HTMLInputElement>();
        await fixture(html`<section>
            ${renderFileInput({ inputRef, directory: true, disabled: true, onChange: () => {
                throw new Error('Disabled folder picker changed');
            } })}
        </section>`);
        const input = inputRef.value;
        if (!input) throw new Error('Folder input missing');
        expect(input.webkitdirectory).to.equal(true);
        expect(input.multiple).to.equal(true);
        expect(input.disabled).to.equal(true);
        expect(input.hasAttribute('capture')).to.equal(false);
    });
});
