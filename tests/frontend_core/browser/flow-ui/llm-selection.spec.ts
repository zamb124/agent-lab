/** Выбор модели диалога, проверка каталога и сохранённых записей. */

import { expect } from '../helpers/render.js';
import { storageGet, storageRemove, storageSet } from '@platform/lib/utils/platform-storage.js';

import {
    chatProfileKey,
    persistLlmSelection,
    storedLlmSelection,
} from '@platform/lib/components/llm/llm-selection.js';

import { modelChoice } from '@platform/lib/components/llm/model-choice.js';
import { selectedModelOption } from '@platform/lib/components/llm/model-registry.js';

const KEY = 'platform:core:flow_ui.llm_selection';
const GPT = { provider: 'openai', model: 'gpt-5.2' };
const CLAUDE = { provider: 'anthropic', model: 'claude-sonnet-4.5' };
const OPTIONS = [
    { selection: GPT, label: 'GPT' },
    { selection: CLAUDE, label: 'Claude' },
];

describe('llm-selection per conversation', () => {
    beforeEach(() => storageRemove(KEY));
    afterEach(() => storageRemove(KEY));

    it('отличает наследование от неполной пары и закреплённой модели', () => {
        expect(modelChoice({})).to.equal('inherit');
        expect(modelChoice({ provider: '', model: '' })).to.equal('incomplete');
        expect(modelChoice({ provider: 'linnex_llm', model: ' free' })).to.equal('incomplete');
        expect(modelChoice({ provider: 'linnex_llm', model: 'auto' })).to.equal('fixed');
        expect(modelChoice({ provider: 'linnex_llm' })).to.equal('incomplete');
        expect(modelChoice({ model: 'auto' })).to.equal('incomplete');
        expect(modelChoice({ provider: 'openai', model: 'auto' })).to.equal('fixed');
    });

    it('восстанавливает Free и не заменяет неполное закрепление настройками агента', () => {
        const free = { provider: 'linnex_llm', model: 'free' };
        storageSet(KEY, JSON.stringify({
            previous: { provider: 'linnex_llm', model: 'auto' },
            chat: free, partial: { provider: 'openai' }, custom: { provider: 'openai', model: 'free' },
        }));
        expect(selectedModelOption(OPTIONS, storedLlmSelection('previous'))?.unavailableReason).to.equal('unavailable');
        expect(modelChoice(free)).to.equal('free');
        expect(storedLlmSelection('custom')).to.deep.equal({ provider: 'openai', model: 'free' });
        expect(selectedModelOption(OPTIONS, storedLlmSelection('partial'))?.unavailableReason).to.equal('incomplete');
        persistLlmSelection('previous', GPT);
        expect(storedLlmSelection('chat')).to.deep.equal(free);
        expect(selectedModelOption(OPTIONS, storedLlmSelection('partial'))?.unavailableReason).to.equal('incomplete');
    });

    it('сохраняет известную отключённую модель до решения пользователя', () => {
        persistLlmSelection('chat', GPT);
        expect(selectedModelOption([
            ...OPTIONS.slice(1), { selection: GPT, label: 'GPT', unavailableReason: 'disabled' },
        ], storedLlmSelection('chat'))?.unavailableReason).to.equal('disabled');
        expect(storedLlmSelection('chat')).to.deep.equal(GPT);
    });

    it('изолирует выбор одного агента по серверу, пользователю и компании', () => {
        persistLlmSelection(chatProfileKey('a/', 'co', 'me', 'lara'), GPT);
        expect(storedLlmSelection(chatProfileKey('a', 'co', 'me', 'lara'))).to.deep.equal(GPT);
        for (const key of [
            chatProfileKey('b', 'co', 'me', 'lara'), chatProfileKey('a', 'other', 'me', 'lara'),
            chatProfileKey('a', 'co', 'other', 'lara'), chatProfileKey('a', 'co', '', 'lara'),
        ]) expect(storedLlmSelection(key)).to.equal(null);
        expect(chatProfileKey('a', 'co', '', 'lara')).to.equal('');
    });

    it('не переносит выбор из другого диалога, ветки или старого профиля агента', () => {
        const profile = chatProfileKey('a', 'co', 'me', 'lara');
        const current = chatProfileKey('a', 'co', 'me', 'lara', 'default', 'c1');
        persistLlmSelection(profile, GPT);
        expect(storedLlmSelection(current)).to.equal(null);
        persistLlmSelection(current, CLAUDE);
        for (const key of [
            chatProfileKey('a', 'co', 'me', 'lara', 'default', 'c2'),
            chatProfileKey('a', 'co', 'me', 'lara', 'sales', 'c1'),
        ]) expect(storedLlmSelection(key)).to.equal(null);
        expect(storedLlmSelection(current)).to.deep.equal(CLAUDE);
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
        const raw = storageGet(KEY);
        expect(raw !== null).to.equal(true);
        const parsed = JSON.parse(raw!);
        expect(parsed['workspace-agent']).to.deep.equal(GPT);
    });

    it('исчезнувшая модель блокируется без переключения на Авто', () => {
        persistLlmSelection('lara', { provider: 'x', model: 'y' });
        expect(selectedModelOption(OPTIONS, storedLlmSelection('lara'))?.unavailableReason).to.equal('unavailable');
        expect(storedLlmSelection('lara')).to.deep.equal({ provider: 'x', model: 'y' });
    });

    it('чтение чужой структуры не меняет сохранённые данные', () => {
        storageSet(KEY, JSON.stringify(GPT));
        expect(storedLlmSelection('lara')).to.equal(null);
        expect(storageGet(KEY)).to.equal(JSON.stringify(GPT));
    });

    it('некорректные записи не стирают выбор для других агентов', () => {
        storageSet(KEY, JSON.stringify({
            broken: null, model: GPT, provider: CLAUDE, alias: { ...GPT, model_id: GPT.model },
            padded: { provider: 'linnex_llm', model: 'free ' },
        }));
        expect(storedLlmSelection('alias')).to.equal('invalid');
        expect(storedLlmSelection('padded')).to.equal('invalid');
        expect(storedLlmSelection('broken')).to.equal('invalid');
        expect(storedLlmSelection('model')).to.deep.equal(GPT);
        expect(storedLlmSelection('provider')).to.deep.equal(CLAUDE);
    });

    it('последняя запись карты снимает ключ целиком', () => {
        persistLlmSelection('lara', GPT);
        persistLlmSelection('lara', null);
        expect(storageGet(KEY)).to.equal(null);
    });
});
