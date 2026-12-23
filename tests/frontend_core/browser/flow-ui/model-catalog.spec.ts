import { expect } from '../helpers/render.js';
import { FlowUIClient } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';
import {
    chatProfileKey, persistLlmSelection, storedLlmSelection,
} from '@platform/lib/components/llm/llm-selection.js';
import { chatModelOptions, selectedModelOption } from '@platform/lib/components/llm/model-registry.js';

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

    it('ignores delayed catalog updates after a newer request or a conversation switch', async () => {
        const client = new FlowUIClient({ baseUrl: '/flows', flowId: 'chat' });
        try {
            client.store.resetContext('first');
            client.store.setInterface({
                document: { start_page_id: 'main', pages: [{ page_id: 'main', blocks: [] }] },
                capabilities: { model_selection: true }, viewer: { auth_mode: 'platform' },
            });
            client.listChatModels = async () => [];
            const applied: string[] = [];
            const initialRequest = client.syncChatCatalog(() => applied.push('old'));
            const current = client.syncChatCatalog(() => applied.push('current'));
            await Promise.all([initialRequest, current]);
            const stale = client.syncChatCatalog(() => applied.push('stale'));
            client.store.resetContext('second');
            await stale;
            expect(applied).to.deep.equal(['current']);
        } finally {
            client.dispose();
        }
    });

    it('preserves provider labels and order, leaves inheritance out of the catalog and rejects incomplete groups', () => {
        const pool = { provider: { value: 'linnex_llm', label: 'Linnex LLMs' }, models: [] };
        expect(chatModelOptions({ items: [pool] })).to.deep.equal([]);
        const corp = { provider: { value: 'custom:corp', label: 'Corp' }, models: [{ value: 'beta', label: 'Beta' }] };
        const selection = { provider: 'custom:corp', model: 'beta' };
        expect(chatModelOptions({ items: [corp] })).to.deep.equal([{ label: 'Beta', providerLabel: 'Corp', selection }]);
        expect(chatModelOptions({ items: [pool, corp, { provider: { value: 'other', label: 'Other' }, models: ['beta'] }] })).to.deep.equal([
            { selection, providerLabel: 'Corp', label: 'Beta' },
            { selection: { provider: 'other', model: 'beta' }, providerLabel: 'Other', label: 'beta' },
        ]);
        for (const body of [{}, { items: ['corp'] },
            { items: [{ provider: 'corp', models: ['beta'] }] },
            { items: [{ provider: { value: 'corp', label: ' ' }, models: ['beta'] }] },
            { items: [{ provider: corp.provider, models: [{ id: 'model' }] }] },
            { items: [{ provider: corp.provider, models: [{ id: 'other', value: 'model' }] }] }, { items: [corp, { provider: 'other' }] },
            { items: [{ provider: '', models: ['bad'] }] }, { items: [{ provider: corp.provider, models: [null] }] }]) {
            expect(() => chatModelOptions(body)).to.throw();
        }
    });

    it('restores a model only for the original company, user and conversation and locks removed models', () => {
        const key = (company: string, user: string, chat: string) => chatProfileKey('/flows', company, user, 'a', 'main', chat);
        const first = key('co', 'me', 'first');
        const options = chatModelOptions({ items: [{ provider: { value: 'corp', label: 'Corp' }, models: ['beta'] }] });
        const selection = { provider: 'corp', model: 'beta' };
        try {
            persistLlmSelection(first, selection);
            for (const other of [key('other', 'me', 'first'), key('co', 'other', 'first'), key('co', 'me', 'second')]) {
                expect(storedLlmSelection(other)).to.equal(null);
            }
            expect(selectedModelOption(options, storedLlmSelection(first))?.selection).to.deep.equal(selection);
            const disconnected = chatModelOptions({ items: [{
                provider: { value: 'corp', label: 'Workspace', unavailable_reason: 'not_connected' }, models: [],
            }] });
            expect(selectedModelOption(disconnected, storedLlmSelection(first))?.unavailableReason).to.equal('not_connected');
            expect(storedLlmSelection(first)).to.deep.equal(selection);
            expect(selectedModelOption([], storedLlmSelection(first))?.unavailableReason).to.equal('unavailable');
            expect(storedLlmSelection(first)).to.deep.equal(selection);
        } finally {
            persistLlmSelection(first, null);
        }
    });
});
