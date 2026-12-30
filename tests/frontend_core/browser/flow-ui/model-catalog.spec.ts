import { expect } from '../helpers/render.js';
import { FlowUIClient } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';
import {
    chatProfileKey, persistLlmSelection, storedLlmSelection,
} from '@platform/lib/components/llm/llm-selection.js';
import { readModelPrices } from '@platform/lib/utils/company-prices.js';
import { chatModelOptions, selectedModelOption, selectedPaymentRoute } from '@platform/lib/components/llm/model-registry.js';

describe('chat model catalog', () => {
    it('uses the connection rather than a model alias and never assigns a price to a stale pin', () => {
        const options = chatModelOptions({ items: [
            { provider: { value: 'linnex_llm', label: 'Linnex' }, models: ['free', 'openai:pin'] },
            { provider: { value: 'openrouter', label: 'OpenRouter' }, models: ['vendor:free'] },
            { provider: { value: 'custom:team', label: 'Team' }, models: ['vendor:free'] },
        ] });
        expect(selectedPaymentRoute(options, null)).to.equal(undefined);
        expect(selectedPaymentRoute(options, 'invalid')).to.equal('unavailable');
        for (const [provider, model, route] of [
            ['linnex_llm', 'free', 'free'], ['linnex_llm', 'openai:pin', 'free'],
            ['openrouter', 'vendor:free', 'managed'], ['custom:team', 'vendor:free', 'byok'],
            ['linnex_llm', 'retired', 'unavailable'], ['custom:team', 'retired', 'unavailable'],
        ] as const) {
            expect(selectedPaymentRoute(options, {provider, model})).to.equal(route);
        }
    });

    it('rejects account mismatches and never interprets missing, conflicting or invalid amounts as zero', () => {
        const input = {key: 'input', state: 'paid', example_quantity: 1000, example_total: '0.012345'};
        const output = {key: 'output', state: 'free', example_quantity: 1000, example_total: '0'};
        const conversion = {rate_date: '2026-01-19', rub_per_usd: '78.80', multiplier: '1.2'};
        const body = {usd_conversion: conversion, company_id: 'a', company_name: 'Alpha', user_id: 'x', currency: 'RUB',
            rates: [input, output, {key: 'usd', state: 'paid', amount: '94.56'}]};
        expect(readModelPrices(body, 'a', 'x')).to.deep.equal({
            company: 'Alpha', input: '0.012345', output: '0', usd: '94.56', conversion,
        });
        for (const usd_conversion of [null, {}, {...conversion, rate_date: '2026-02-31'},
            {...conversion, rub_per_usd: '0'}, {...conversion, multiplier: '-1'}, {...conversion, multiplier: 'NaN'}]) {
            const result = readModelPrices({...body, usd_conversion}, 'a', 'x');
            expect(result.usd).to.equal(null);
            expect(result.conversion).to.equal(null);
            expect(result.input).to.equal(input.example_total);
        }
        for (const [company, user] of [['b','x'], ['a','y'], ['','x'], ['a','']] as const) {
            expect(() => readModelPrices(body, company, user)).to.throw('scope');
        }
        for (const rates of [[], [input, input], [{...input, example_quantity: 1}], [{...input, state: 'unavailable'}],
            [{...input, example_total: 0}], [{...input, example_total: '0'}], [{...input, state: 'free'}],
            [{...input, example_total: 'NaN'}], [{...input, example_total: '-3'}]]) {
            expect(readModelPrices({...body, rates}, 'a', 'x').input).to.equal(null);
        }
    });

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
                const result = await client.modelPrices('a', 'x', new AbortController().signal)
                    .then(() => 'accepted', (err: Error) => err.message);
                expect(result).to.equal('No chat pricing scope');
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
