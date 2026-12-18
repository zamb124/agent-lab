import { expect, fixture, fixtureCleanup, html } from '../../../../frontend_core/browser/helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../../../../frontend_core/browser/helpers/reset.js';
import { qsa, shadow, type TestEl } from '../../../../frontend_core/browser/helpers/dom.js';
import '@platform/lib/components/llm/llm-config-editor.js';

describe('platform-llm-config-editor', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });
    afterEach(() => fixtureCleanup());

    it('registers custom element', () => {
        expect(customElements.get('platform-llm-config-editor')).to.exist;
    });

    it('uses the provider catalog for primary and fallback model selectors, including an empty catalog', async () => {
        const config = {
            provider: 'first', model: 'saved',
            fallback_models: [{ provider: 'second', model: 'second-model' }],
        };
        const catalog = [
            { value: 'first', label: 'First', models: [] },
            { value: 'second', label: 'Second', models: [{ value: 'second-model', label: 'Second model' }] },
        ];
        const el = await fixture<TestEl>(html`
            <platform-llm-config-editor capability="llm_chat" .config=${config} .providerCatalog=${catalog}></platform-llm-config-editor>
        `);
        const fields = qsa(shadow(el), 'platform-field[type="enum"]');
        expect(fields.map(field => field.value)).to.deep.equal(['first', 'saved', 'second', 'second-model']);
        expect(fields[1]?.disabled).to.equal(true);
        expect(fields[3]?.disabled).to.equal(false);
        expect(fields[3]?.config.values).to.deep.equal(catalog[1]?.models);
    });
});
