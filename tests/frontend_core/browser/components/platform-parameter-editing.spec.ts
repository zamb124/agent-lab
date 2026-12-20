import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import '@platform/lib/components/schema/platform-schema-editor.js';
import '@platform/lib/components/rag/platform-rag-retrieval-panel.js';
import '@platform/lib/components/schema/platform-schema-parameter-card.js';

describe('platform parameter-editing', function () {
    this.timeout(15000);
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    function change(field: Element, value: unknown): void {
        field.dispatchEvent(new CustomEvent('change', { bubbles: true, composed: true, detail: { value } }));
    }

    it('retains custom retrieval values while defaults are active and emits a single normalized edit', async () => {
        const el = await fixture<TestEl>(html`<platform-rag-retrieval-panel show-platform-defaults-toggle
            .value=${{ usePlatformDefaults: true, retrievalMode: 'semantic', rrfK: '50' }}
        ></platform-rag-retrieval-panel>`);
        const [defaults, mode] = qsa(shadow(el), 'platform-field');
        if (!defaults || !mode) throw new Error('Missing retrieval controls');
        const changes: unknown[] = [];
        el.addEventListener('change', event => {
            el.value = (event as CustomEvent).detail.value;
            changes.push(el.value);
        });
        expect(mode.disabled).to.be.true;
        change(mode, 'lexical');
        expect(changes).to.be.empty;
        change(defaults, false);
        await elementUpdated(el);
        expect(mode.disabled).to.be.false;
        expect(mode.value).to.equal('semantic');
        change(mode, 'lexical');
        expect(changes).to.have.length(2);
        expect(el.value).to.include({ rrfK: '50', retrievalMode: 'lexical', usePlatformDefaults: false });
    });

    it('rejects duplicate parameter names without replacing neighbors and recovers on correction', async () => {
        const el = await fixture<TestEl>(html`<platform-schema-editor .value=${{
            type: 'object', properties: { name: { type: 'string' }, email: { type: 'string' } },
        }}></platform-schema-editor>`);
        const cards = () => qsa(shadow(el), 'platform-schema-parameter-card');
        const [first, second] = cards();
        if (!first || !second) throw new Error('Missing rows');
        const key = qs(shadow(second), 'platform-field');
        const values: boolean[] = [];
        el.addEventListener('schema-change', event => values.push((event as CustomEvent).detail.valid));
        change(key, 'name');
        await elementUpdated(el);
        expect(values.at(-1)).to.be.false;
        expect(cards()[0]).to.equal(first);
        expect(cards()[1]).to.equal(second);
        expect(first.row.key).to.equal('name');
        change(key, 'contact');
        await elementUpdated(el);
        expect(values.at(-1)).to.be.true;
        expect(cards().map(card => card.row.key)).to.deep.equal(['name', 'contact']);
    });
});
