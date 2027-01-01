import { render } from 'lit';
import { renderManualScan } from '../../../../apps/stock/ui/pages/tsd/scan/manual-scan.js';
import { ensureTokensLoaded, qs } from '../helpers/dom.js';
import { publicSearchStyles, renderPublicSearchForm } from '../../../../apps/frontend/ui/components/public-search-form.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { expect, fixture, html } from '../helpers/render.js';

describe('Shared input templates', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('accepts one scan per Enter or click and keeps uncommitted IME text', async () => {
        const codes: string[] = [];
        const row = await fixture(renderManualScan({
            label: 'Код', cameraLabel: 'Камера', submitLabel: 'Отправить', onCamera: undefined,
            onSubmit: (code) => codes.push(code),
        }));
        const input = row.querySelector('input');
        const send = row.querySelector('button');
        if (!input || !send) throw new Error('Missing scanner controls');
        expect(input.getAttribute('aria-label')).to.equal('Код');
        expect(send.getAttribute('aria-label')).to.equal('Отправить');
        input.value = ' 0123 ';
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true }));
        expect(input.value).to.equal(' 0123 ');
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
        expect(input.value).to.equal('');
        input.value = '456';
        send.click();
        expect(codes).to.deep.equal(['0123', '456']);
    });

    it('keeps the query and mode independent from attaching or removing files', async () => {
        let query = '';
        let mode = '';

        await ensureTokensLoaded();
        const sample = new File(['data'], 'условия_долгосрочного_сотрудничества_и_дополнения.txt');
        let files = [sample];
        const host = await fixture<HTMLElement>(html`<section style="width: 240px"></section>`);
        const root = host.attachShadow({ mode: 'open' });
        root.adoptedStyleSheets = [publicSearchStyles.styleSheet!];
        const refresh = () => render(renderPublicSearchForm({
            query, mode: 'quick', placeholder: 'Поиск', files, t: (key) => key,
            onFiles: (items) => { files = items; refresh(); },
            onFileError: (message) => { throw new Error(message); },
            onMode: (key) => { mode = key; },
            onInput: (value) => { query = value; },
            onSubmit: (event) => event.preventDefault(),
        }), root);
        refresh();
        const field = root.querySelector<HTMLInputElement>('input[type="search"]');
        const picker = root.querySelector<HTMLInputElement>('input[type="file"]');
        const remove = root.querySelector<HTMLButtonElement>('.file-remove');
        const deep = root.querySelectorAll<HTMLButtonElement>('.mode-chip')[1];
        if (!field || !picker || !remove || !deep) throw new Error('Missing search controls');
        const chip = qs(root, '.file-chip');
        const name = qs(root, '.file-name');
        const size = qs(root, '.file-size');
        expect(name.scrollWidth).to.be.greaterThan(name.clientWidth);
        expect(name.title).to.equal(sample.name);
        expect(chip.scrollWidth).to.equal(chip.clientWidth);
        expect(size.getBoundingClientRect().right).to.be.below(remove.getBoundingClientRect().left);
        expect(remove.getBoundingClientRect().right).to.be.at.most(host.getBoundingClientRect().right);
        field.value = 'Документы';
        field.dispatchEvent(new Event('input'));
        deep.click();
        const transfer = new DataTransfer();
        transfer.items.add(new File(['text'], 'договор.txt'));
        picker.files = transfer.files;
        picker.dispatchEvent(new Event('change'));
        expect(files.map((file) => file.name)).to.deep.equal([sample.name, 'договор.txt']);
        expect(picker.value).to.equal('');
        expect(remove.getAttribute('aria-label')).to.contain(sample.name);
        remove.click();
        expect(files.map((file) => file.name)).to.deep.equal(['договор.txt']);
        expect(root.querySelectorAll('.file-chip')).to.have.length(1);
        expect(query).to.equal('Документы');
        expect(mode).to.equal('deep');
    });
});
