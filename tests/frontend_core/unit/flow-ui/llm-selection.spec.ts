/** Выбор модели диалога, проверка каталога и сохранённых записей. */

import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { installFakeStorage } from '../../helpers/fake-storage.js';

import {
    chatProfileKey,
    persistLlmSelection,
    resolveLlmCatalogSelection,
    storedLlmSelection,
} from '@platform/lib/flow-ui/runtime/llm-selection.js';

const KEY = 'platform:core:flow_ui.llm_selection';
const GPT = { provider: 'openai', model: 'gpt-5.2' };
const CLAUDE = { provider: 'anthropic', model: 'claude-sonnet-4.5' };
const OPTIONS = [
    { selection: GPT, label: 'GPT' },
    { selection: CLAUDE, label: 'Claude' },
];

describe('llm-selection per conversation', () => {
    let storage: ReturnType<typeof installFakeStorage>;

    beforeEach(() => {
        storage = installFakeStorage();
    });

    afterEach(() => {
        storage.uninstall();
    });

    it('изолирует выбор одного агента по серверу, пользователю и компании', () => {
        persistLlmSelection(chatProfileKey('a/', 'co', 'me', 'lara'), GPT);
        expect(resolveLlmCatalogSelection(chatProfileKey('a', 'co', 'me', 'lara'), OPTIONS)).to.deep.equal(GPT);
        for (const key of [
            chatProfileKey('b', 'co', 'me', 'lara'), chatProfileKey('a', 'other', 'me', 'lara'),
            chatProfileKey('a', 'co', 'other', 'lara'), chatProfileKey('a', 'co', '', 'lara'),
        ]) expect(resolveLlmCatalogSelection(key, OPTIONS)).to.equal(null);
        expect(chatProfileKey('a', 'co', '', 'lara')).to.equal('');
    });

    it('не переносит выбор из другого диалога, ветки или старого профиля агента', () => {
        const profile = chatProfileKey('a', 'co', 'me', 'lara');
        const current = chatProfileKey('a', 'co', 'me', 'lara', 'default', 'c1');
        persistLlmSelection(profile, GPT);
        expect(resolveLlmCatalogSelection(current, OPTIONS)).to.equal(null);
        persistLlmSelection(current, CLAUDE);
        for (const key of [
            chatProfileKey('a', 'co', 'me', 'lara', 'default', 'c2'),
            chatProfileKey('a', 'co', 'me', 'lara', 'sales', 'c1'),
        ]) expect(resolveLlmCatalogSelection(key, OPTIONS)).to.equal(null);
        expect(resolveLlmCatalogSelection(current, OPTIONS)).to.deep.equal(CLAUDE);
    });

    it('выбор независим между агентами: смена одного не трогает другого', () => {
        persistLlmSelection('lara', GPT);
        persistLlmSelection('workspace-agent', CLAUDE);
        expect(storedLlmSelection('lara')).to.deep.equal(GPT);
        expect(storedLlmSelection('workspace-agent')).to.deep.equal(CLAUDE);
        persistLlmSelection('lara', null);
        expect(storedLlmSelection('lara')).to.equal(null);
        expect(storedLlmSelection('workspace-agent')).to.deep.equal(CLAUDE);
    });

    it('slug с дефисами живёт внутри JSON-карты, а не в ключе storage', () => {
        persistLlmSelection('workspace-agent', GPT);
        const raw = storage.localStorage.getItem(KEY);
        expect(raw !== null).to.equal(true);
        const parsed = JSON.parse(raw!);
        expect(parsed['workspace-agent']).to.deep.equal(GPT);
    });

    it('выбор вне каталога забывается при резолве', () => {
        persistLlmSelection('lara', { provider: 'x', model: 'y' });
        expect(resolveLlmCatalogSelection('lara', OPTIONS)).to.equal(null);
        expect(storedLlmSelection('lara')).to.equal(null);
    });

    it('пустая карта удаляется, если ни одна запись не содержит выбор модели', () => {
        storage.localStorage.setItem(KEY, JSON.stringify(GPT));
        expect(storedLlmSelection('lara')).to.equal(null);
        expect(storage.localStorage.getItem(KEY)).to.equal(null);
    });

    it('некорректные записи не стирают выбор для других агентов', () => {
        storage.localStorage.setItem(KEY, JSON.stringify({ broken: null, model: GPT, provider: CLAUDE }));
        expect(storedLlmSelection('broken')).to.equal(null);
        expect(storedLlmSelection('model')).to.deep.equal(GPT);
        expect(storedLlmSelection('provider')).to.deep.equal(CLAUDE);
    });

    it('последняя запись карты снимает ключ целиком', () => {
        persistLlmSelection('lara', GPT);
        persistLlmSelection('lara', null);
        expect(storage.localStorage.getItem(KEY)).to.equal(null);
    });
});
