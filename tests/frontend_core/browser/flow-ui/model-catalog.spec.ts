import { expect } from '../helpers/render.js';
import { FlowUIClient } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';
import {
    chatProfileKey, persistLlmSelection, resolveLlmCatalogSelection, storedLlmSelection,
} from '@platform/lib/flow-ui/runtime/llm-selection.js';
import { chatModelOptions } from '@platform/lib/flow-ui/runtime/model-registry.js';

describe('chat model catalog', () => {
    it('does not request models without permission, for embeds or shared sessions', async () => {
        for (const [mode, allowed] of [['platform', false], ['share', true], ['embed', true]] as const) {
            const client = new FlowUIClient({ baseUrl: '/flows', flowId: 'chat' });
            try {
                client.store.setInterface({
                    document: { start_page_id: 'main', pages: [{ page_id: 'main', blocks: [] }] },
                    capabilities: { model_selection: allowed },
                    viewer: { auth_mode: mode },
                });
                expect(client.canSelectChatModel).to.equal(false);
                expect(await client.listChatModels()).to.deep.equal([]);
            } finally {
                client.dispose();
            }
        }
    });

    it('preserves provider labels and order, excludes automatic choice and rejects incomplete groups', () => {
        const pool = { provider: { value: 'linnex_llm', label: 'Linnex LLMs' }, models: ['auto'] };
        expect(chatModelOptions({ items: [pool] })).to.deep.equal([]);
        const corp = { provider: { value: 'custom:corp', label: 'Corp' }, models: [{ value: 'beta', label: 'Beta' }] };
        const selection = { provider: 'custom:corp', model: 'beta' };
        expect(chatModelOptions({ items: [corp] })).to.deep.equal([{ label: 'Beta', selection }]);
        expect(chatModelOptions({ items: [pool, corp, { provider: 'other', models: ['beta'] }] })).to.deep.equal([
            { selection, label: 'Corp · Beta' },
            { selection: { provider: 'other', model: 'beta' }, label: 'other · beta' },
        ]);
        for (const body of [{}, { items: ['corp'] }, { items: [corp, { provider: 'other' }] },
            { items: [{ provider: '', models: ['bad'] }] }, { items: [{ provider: 'corp', models: [null] }] }]) {
            expect(() => chatModelOptions(body)).to.throw();
        }
    });

    it('restores a model only for the original company, user and conversation and forgets removed models', () => {
        const key = (company: string, user: string, chat: string) => chatProfileKey('/flows', company, user, 'a', 'main', chat);
        const first = key('co', 'me', 'first');
        const options = chatModelOptions({ items: [{ provider: 'corp', models: ['beta'] }] });
        const selection = { provider: 'corp', model: 'beta' };
        try {
            persistLlmSelection(first, selection);
            for (const other of [key('other', 'me', 'first'), key('co', 'other', 'first'), key('co', 'me', 'second')]) {
                expect(resolveLlmCatalogSelection(other, options)).to.equal(null);
            }
            expect(resolveLlmCatalogSelection(first, options)).to.deep.equal(selection);
            expect(resolveLlmCatalogSelection(first, [])).to.equal(null);
            expect(storedLlmSelection(first)).to.equal(null);
        } finally {
            persistLlmSelection(first, null);
        }
    });
});
