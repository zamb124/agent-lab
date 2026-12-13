/** Per-agent персистентность выбора модели: независимость агентов, каталог-eviction, проверка записей. */

import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { installFakeStorage } from '../../helpers/fake-storage.js';

import {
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

describe('llm-selection per-agent', () => {
    let storage: ReturnType<typeof installFakeStorage>;

    beforeEach(() => {
        storage = installFakeStorage();
    });

    afterEach(() => {
        storage.uninstall();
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
