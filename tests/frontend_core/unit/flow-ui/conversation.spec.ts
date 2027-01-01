/**
 * Проекция Tasks в ленту диалога и тосты хода: сообщение пользователя из history,
 * активность инструментов/скиллов/ошибок нод по настройкам, карточки агента, реплики HITL,
 * текст ответа с приоритетами, файлы сессии, тосты для страниц без ``conversation``.
 */

import { describe, expect, it } from 'vitest';
import type { FlowUIConversationSettings } from '@platform/lib/events/wire/flows.gen.js';

import {
    conversationLog,
    conversationTurn,
    sessionFiles,
    taskActivity,
    taskCards,
    taskDialogue,
    taskErrorText,
    taskText,
    userMessageOfTask,
} from '@platform/lib/flow-ui/runtime/conversation.js';
import { FlowUIStore } from '@platform/lib/flow-ui/runtime/flow-ui-store.js';
import type { FlowUiTask } from '@platform/lib/flow-ui/runtime/conversation.js';
import { deriveTurnToasts } from '@platform/lib/flow-ui/runtime/turn-activity.js';

const UI_MEDIA_TYPE = 'application/vnd.platform.ui+json';
const ACTION_MEDIA_TYPE = 'application/vnd.platform.ui-action+json';
const DEFAULT_SETTINGS: FlowUIConversationSettings = { show_activity: true, tool_calls: 'compact', errors: 'generic', show_reasoning: false, show_skill_loads: true };

function storedTurns(store: FlowUIStore, locale = 'en') {
    return store.orderedTasks().map(task => conversationTurn(task, DEFAULT_SETTINGS, locale, store.resumingTaskId));
}

function textArtifact(name: string, text: string, { artifactId = `${name}-1`, metadata = undefined }: { artifactId?: string; metadata?: unknown } = {}) {
    const artifact: Record<string, unknown> = { artifactId, name, parts: [{ text }] };
    if (metadata !== undefined) artifact['metadata'] = metadata;
    return artifact;
}

function dataArtifact(name: string, payload: unknown, artifactId = name) {
    return { artifactId, name, parts: [{ data: payload }] };
}

function task(overrides: Record<string, unknown> = {}): FlowUiTask {
    return { id: 't1', contextId: 'c1', status: { state: 'TASK_STATE_COMPLETED' }, artifacts: [], history: [], ...overrides };
}

describe('userMessageOfTask', () => {
    it('takes the first ROLE_USER message of this task with text, files and action', () => {
        const history = [
            { role: 'ROLE_AGENT', parts: [{ text: 'agent' }] },
            { role: 'ROLE_USER', taskId: 'other', parts: [{ text: 'foreign task' }] },
            { role: 'ROLE_USER', taskId: 't1', parts: [
                { text: 'hello ' }, { text: 'world' },
                { url: 'https://f/api/v1/files/download/abc/report.pdf', mediaType: 'application/pdf', filename: 'report.pdf' },
                { url: 'https://f/x/photo.png' },
                { data: { action: 'submit', source: 'btn', fields: { a: 1 }, payload: {} }, mediaType: ACTION_MEDIA_TYPE },
            ] },
            { role: 'ROLE_USER', parts: [{ text: 'second' }] },
        ];
        expect(userMessageOfTask(task({ history }))).toEqual({
            text: 'hello world',
            files: [
                { file_id: 'abc', url: 'https://f/api/v1/files/download/abc/report.pdf', original_name: 'report.pdf', content_type: 'application/pdf', file_size: null },
                { file_id: null, url: 'https://f/x/photo.png', original_name: 'photo.png', content_type: 'application/octet-stream', file_size: null },
            ],
            action: { action: 'submit', source: 'btn', fields: { a: 1 }, payload: {} },
        });
        expect(userMessageOfTask(task({ history: [{ role: 'ROLE_USER', parts: [{ text: 'no task id' }] }] }))).toMatchObject({ text: 'no task id', action: null, files: [] });
        expect(userMessageOfTask(task({ history: undefined }))).toBeNull();
        expect(userMessageOfTask(task({ history: [{ role: 'ROLE_AGENT', parts: [] }] }))).toBeNull();
    });
});

describe('taskActivity', () => {
    const toolCall = { tool: 'web_search', tool_call_id: 'call-1', args: { q: 'weather' } };
    const toolResult = { tool: 'web_search', tool_call_id: 'call-1', outcome: 'ok', result: 'x'.repeat(200) };

    it('shows a single context update without the digest, including after replay', () => {
        const update = (running: boolean) => dataArtifact('context_compaction', {
            running, summarized_messages: 12, retained_messages: 5, changed_tool_results: 8, digest: 'secret',
        });
        expect(taskActivity(task({ artifacts: [update(true)] }), DEFAULT_SETTINGS, 'ru')).toEqual([]);
        expect(taskActivity(task({ status: { state: 'TASK_STATE_WORKING' }, artifacts: [update(true)] }),
            DEFAULT_SETTINGS, 'ru')[0]?.status).toBe('running');
        const replay = task({ artifacts: [update(false), update(false)] });
        const items = taskActivity(replay, DEFAULT_SETTINGS, 'en');
        expect(items).toHaveLength(1);
        expect(items[0]).toMatchObject({ kind: 'context', status: 'done' });
        expect(items[0]?.detail).toContain('12');
        expect(items[0]?.detail).toContain('5');
        expect(items[0]?.detail).toContain('8');
        expect(items[0]?.detail).not.toContain('secret');
        expect(taskActivity(replay, { ...DEFAULT_SETTINGS, tool_calls: 'hidden' }, 'en')[0]?.detail).not.toContain('8');
        expect(taskActivity(replay, { ...DEFAULT_SETTINGS, show_activity: false }, 'en')).toEqual([]);
    });

    it('reports validated progress only while the dialogue is being summarized', () => {
        const activity = (percent: unknown, state = 'TASK_STATE_WORKING') => taskActivity(task({
            status: { state }, artifacts: [dataArtifact('context_compaction', { running: true, percent })],
        }), DEFAULT_SETTINGS, 'en');
        for (const invalid of [-1, 0, '42', 1.5, 100, Infinity]) expect(activity(invalid)[0]).not.toHaveProperty('percent');
        expect(activity(99)[0]).toMatchObject({ label: 'Summarizing conversation', percent: 99 });
        for (const state of ['TASK_STATE_CANCELED', 'TASK_STATE_FAILED', 'TASK_STATE_INPUT_REQUIRED']) {
            expect(activity(52, state)).toEqual([]);
        }
    });

    it('tracks a tool call from running to done and hides detail unless detailed', () => {
        const running = task({ status: { state: 'TASK_STATE_WORKING' }, artifacts: [dataArtifact('tool_call', toolCall)] });
        expect(taskActivity(running, DEFAULT_SETTINGS, 'en')).toEqual([{ id: 'call-1', kind: 'tool', label: 'Searching the web', detail: '', status: 'running' }]);
        const finished = task({ status: { state: 'TASK_STATE_WORKING' }, artifacts: [dataArtifact('tool_call', toolCall), dataArtifact('tool_result', toolResult, 'r')] });
        expect(taskActivity(finished, DEFAULT_SETTINGS, 'en')[0]?.status).toBe('done');
        const detailed = taskActivity(finished, { ...DEFAULT_SETTINGS, tool_calls: 'detailed' }, 'en')[0];
        expect(detailed?.detail).toBe('x'.repeat(160));
        const detailedRunning = taskActivity(running, { ...DEFAULT_SETTINGS, tool_calls: 'detailed' }, 'en')[0];
        expect(detailedRunning?.detail).toBe('{"q":"weather"}');
        expect(taskActivity(task({ artifacts: [dataArtifact('tool_call', toolCall)] }), DEFAULT_SETTINGS, 'en')[0]?.status).toBe('unconfirmed');
    });

    it('groups repeated recall summaries in one turn, keeping other results, banks and every write', () => {
        const recall = (id: string, namespace: string, name: string) =>
            dataArtifact('memory:recall:' + id, { namespace, hit_count: 1, top: [{ name }] }, id);
        const items = taskActivity(task({ artifacts: [
            recall('a', 'orders', 'Delivery'), recall('b', 'orders', 'Delivery'),
            recall('c', 'orders', 'Returns'), recall('d', 'support', 'Delivery'),
            dataArtifact('memory:retain:one', { written_count: 1 }), dataArtifact('memory:retain:two', { written_count: 1 }),
        ] }), DEFAULT_SETTINGS, 'en');
        expect(items.map(item => item.id)).toEqual(['b', 'c', 'd', 'memory:retain:one', 'memory:retain:two']);
    });

    it('distinguishes an open decision from a missing result', () => {
        const pending = task({ status: { state: 'TASK_STATE_INPUT_REQUIRED' }, artifacts: [dataArtifact('tool_call', toolCall)] });
        expect(taskActivity(pending, DEFAULT_SETTINGS, 'en')[0]?.status).toBe('waiting');
    });

    it('only confirms success when the service says ok', () => {
        for (const outcome of [undefined, 'unknown', null, false, 1, 'ok', 'rejected', 'cancelled', 'error']) {
            const result = dataArtifact('tool_result', { ...toolResult, outcome }, 'r');
            const history = task({ artifacts: [dataArtifact('tool_call', toolCall), result] });
            const expected = outcome === 'ok' ? 'done' : ['rejected', 'cancelled', 'error'].includes(String(outcome))
                ? outcome : 'unconfirmed';
            expect(taskActivity(history, DEFAULT_SETTINGS, 'en')[0]?.status).toBe(expected);
        }
    });

    it('labels skill loads by agent_skill_id and honours show_skill_loads / tool_calls / show_activity', () => {
        const skill = dataArtifact('tool_call', { tool: 'load_agent_skill', tool_call_id: 's1', args: { agent_skill_id: 'networkle-entities' } });
        const artifacts = [skill, dataArtifact('tool_call', toolCall)];
        expect(taskActivity(task({ artifacts }), DEFAULT_SETTINGS, 'en').map((item) => [item.kind, item.label])).toEqual([['skill', 'Skill “Networkle records”'], ['tool', 'Searching the web']]);
        expect(taskActivity(task({ artifacts }), { ...DEFAULT_SETTINGS, show_skill_loads: false }, 'en').map((item) => item.kind)).toEqual(['tool']);
        expect(taskActivity(task({ artifacts }), { ...DEFAULT_SETTINGS, tool_calls: 'hidden' }, 'en').map((item) => item.kind)).toEqual(['skill']);
        expect(taskActivity(task({ artifacts }), { ...DEFAULT_SETTINGS, show_activity: false }, 'en').map((item) => item.kind)).toEqual(['skill']);
        const unnamedSkill = dataArtifact('tool_call', { tool: 'load_agent_skill', tool_call_id: 's2', args: {} });
        expect(taskActivity(task({ artifacts: [unnamedSkill] }), DEFAULT_SETTINGS, 'en')[0]?.label).toBe('Loading a skill');
    });

    it('turns node_error_* artifacts into error chips (detail only when errors=detailed) and skips foreign payloads', () => {
        const artifacts = [
            dataArtifact('node_error_llm', { error: 'Rate limited' }),
            dataArtifact('node_error_empty', { error: '' }, 'e2'),
            dataArtifact('node_start', { node_id: 'llm' }),
            { artifactId: 'text', name: 'response', parts: [{ text: 'not data' }] },
            dataArtifact('weird', 'string payload', 'w'),
        ];
        const generic = taskActivity(task({ artifacts }), DEFAULT_SETTINGS, 'en');
        expect(generic).toEqual([
            { id: 'node_error_llm', kind: 'error', status: 'error', label: 'The request could not be completed', detail: '' },
            { id: 'e2', kind: 'error', status: 'error', label: 'The request could not be completed', detail: '' },
        ]);
        const detailed = taskActivity(task({ artifacts }), { ...DEFAULT_SETTINGS, errors: 'detailed' }, 'ru');
        expect(detailed.map((item) => [item.label, item.detail])).toEqual([['Rate limited', 'Rate limited'], ['Не удалось выполнить запрос', '']]);
        // Ошибки видны даже при скрытой активности инструментов
        expect(taskActivity(task({ artifacts }), { ...DEFAULT_SETTINGS, show_activity: false }, 'en')).toHaveLength(2);
    });
});

describe('cards, text, dialogue and error text', () => {
    it('shows a skill once, keeps standalone skill cards and respects hidden loads', () => {
        const card = (id: string) => ({ type: 'skill_activity', block_id: id, agent_skill_id: id, title: id, status: 'loaded' });
        const blocks = [card('wiki-pages'), card('manual')];
        const parts = [{ data: { kind: 'render', slot_id: 'conversation', blocks }, mediaType: UI_MEDIA_TYPE }];
        const call = { tool: 'load_agent_skill', tool_call_id: 'step' };
        const value = task({ artifactsById: { ui: { artifactId: 'ui', parts } }, artifacts: [
            dataArtifact('tool_call:step', { ...call, args: { agent_skill_id: 'wiki-pages' } }),
            dataArtifact('tool_result:step', { ...call, result: 'loaded', outcome: 'ok' }, 'done'),
        ] });
        const turn = conversationTurn(value, DEFAULT_SETTINGS, 'ru');
        expect(turn.activity.map(item => item.skillId)).toEqual(['wiki-pages']);
        expect(turn.cards).toEqual([blocks[1]]);
        expect(conversationTurn(value, { ...DEFAULT_SETTINGS, show_skill_loads: false }, 'ru').cards).toEqual([]);
    });

    it('collects conversation cards, replacing re-rendered blocks in place', () => {
        const parts = [
            { data: { kind: 'render', slot_id: 'conversation', blocks: [{ block_id: 'a', type: 'text', text: 'A1' }, { block_id: 'b', type: 'text', text: 'B' }] }, mediaType: UI_MEDIA_TYPE },
            { data: { kind: 'render', slot_id: 'sidebar', blocks: [{ block_id: 'x', type: 'text', text: 'X' }] }, mediaType: UI_MEDIA_TYPE },
            { data: { kind: 'navigate', page_id: 'main' }, mediaType: UI_MEDIA_TYPE },
            { data: { kind: 'render', slot_id: 'conversation', blocks: [{ block_id: 'a', type: 'text', text: 'A2' }] }, mediaType: UI_MEDIA_TYPE },
        ];
        const withUi = task({ artifactsById: { ui: { artifactId: 'ui', parts } } });
        expect(taskCards(withUi).map((block) => [block.block_id, block.text])).toEqual([['a', 'A2'], ['b', 'B']]);
        expect(taskCards(task())).toEqual([]);
        expect(taskCards(task({ artifactsById: {} }))).toEqual([]);
    });

    it('renders the acknowledged takeover turn once and keeps a different turn with identical text', () => {
        const snapshot = task({
            history: ['first', 'followup'].map(messageId => ({
                role: 'ROLE_USER', messageId, parts: [{ text: 'Hello' }],
            })),
            artifacts: [textArtifact('user_message', 'Hello', {
                artifactId: 'reply', metadata: { source_message_id: 'followup' },
            })],
        });
        expect(conversationLog(snapshot).map(entry => entry.id)).toEqual(['first']);
        expect(taskDialogue(snapshot).map(entry => entry.id)).toEqual(['reply']);
    });

    it('joins text artifacts by name and orders HITL replies with operator authors', () => {
        const operator = { user_id: 'u1', name: 'Olga' };
        const artifacts = [
            textArtifact('response', 'Hel', { artifactId: 'r1' }),
            textArtifact('user_message', 'Need a human', { artifactId: 'um' }),
            textArtifact('operator_reply', 'On it', { artifactId: 'or', metadata: { author: operator } }),
            textArtifact('operator_reply', 'no author', { artifactId: 'or2', metadata: { author: 'bad' } }),
            textArtifact('response', 'lo', { artifactId: 'r2' }),
        ];
        expect(taskText(task({ artifacts }), 'response')).toBe('Hello');
        expect(taskText(task({ artifacts }), 'reasoning')).toBe('');
        expect(taskDialogue(task({ artifacts }))).toEqual([
            { id: 'um', role: 'user', text: 'Need a human', author: null },
            { id: 'or', role: 'operator', text: 'On it', author: operator },
            { id: 'or2', role: 'operator', text: 'no author', author: null },
        ]);
    });

    it('renders the closing HITL reply once under its operator and retains distinct agent text', () => {
        const operator = textArtifact('operator_reply', 'Reviewed', {
            artifactId: 'op', metadata: { author: { name: 'Ana' } },
        });
        const turn = conversationTurn(task({
            artifacts: [operator],
            status: { state: 'TASK_STATE_COMPLETED', message: { role: 'ROLE_AGENT', parts: [{ text: 'Reviewed' }] } },
        }), {}, 'en');
        expect(turn.text).toBe('');
        expect(turn.dialogue).toEqual([{ id: 'op', role: 'operator', text: 'Reviewed', author: { name: 'Ana' } }]);
        const distinct = conversationTurn(task({ artifacts: [operator, textArtifact('response', 'Next step')] }), {}, 'en');
        expect(distinct.text).toBe('Next step');
        expect(distinct.dialogue).toHaveLength(1);
    });

    it('returns an error text only for failed tasks, detailed when configured and present', () => {
        const failed = task({
            status: { state: 'TASK_STATE_FAILED', message: { role: 'ROLE_AGENT', parts: [{ text: 'Budget exceeded' }] } },
            artifacts: [dataArtifact('node_error_parse', { error: 'Cannot read spreadsheet' })],
        });
        const summary = conversationTurn(failed, DEFAULT_SETTINGS, 'en');
        expect(summary.error).toBe('The request could not be completed');
        expect(summary.activity).toEqual([]);
        const details = conversationTurn(failed, { ...DEFAULT_SETTINGS, errors: 'detailed' }, 'en');
        expect(details.activity.map(item => item.label)).toEqual(['Cannot read spreadsheet']);
        expect(taskErrorText(failed, DEFAULT_SETTINGS, 'en')).toBe('The request could not be completed');
        expect(taskErrorText(failed, { ...DEFAULT_SETTINGS, errors: 'detailed' }, 'en')).toBe('Budget exceeded');
        const denied = task({
            status: {
                state: 'TASK_STATE_FAILED',
                message: { role: 'ROLE_AGENT', metadata: { access_denied: true }, parts: [{ text: 'private id' }] },
            },
        });
        expect(taskErrorText(denied, DEFAULT_SETTINGS, 'en')).toBe('Check your access to this resource and try again.');
        for (const limit of ['input', 'output']) {
            const limited = task({ status: {
                state: 'TASK_STATE_FAILED',
                message: { role: 'ROLE_AGENT', metadata: { llm_limit: limit }, parts: [{ text: 'private trace' }] },
            } });
            expect(taskErrorText(limited, DEFAULT_SETTINGS, 'ru')).toContain(limit === 'input' ? 'контекст модели' : 'лимита ответа');
            expect(taskErrorText(limited, { ...DEFAULT_SETTINGS, errors: 'detailed' }, 'en')).not.toContain('private trace');
        }
        const silentFailure = task({ status: { state: 'TASK_STATE_FAILED' } });
        expect(taskErrorText(silentFailure, { ...DEFAULT_SETTINGS, errors: 'detailed' }, 'ru')).toBe('Не удалось выполнить запрос');
        expect(taskErrorText(task(), { ...DEFAULT_SETTINGS, errors: 'detailed' }, 'en')).toBe('');
        expect(taskErrorText(task({ status: undefined }), DEFAULT_SETTINGS, 'en')).toBe('');
    });
});

describe('conversationTurn', () => {
    it('prefers the response artifact, then the user_message interrupt question, then the completed status message', () => {
        const author = { user_id: 'agent', name: 'Flow' };
        const withResponse = task({ artifacts: [textArtifact('response', 'Answer', { metadata: { author } }), textArtifact('reasoning', 'thinking')] });
        const turn = conversationTurn(withResponse, DEFAULT_SETTINGS, 'en');
        expect(turn).toMatchObject({ taskId: 't1', state: 'TASK_STATE_COMPLETED', settled: true, text: 'Answer', author, reasoning: '', interrupt: null, error: '', user: null, cards: [], activity: [], dialogue: [] });
        expect(conversationTurn(withResponse, { ...DEFAULT_SETTINGS, show_reasoning: true }, 'en').reasoning).toBe('thinking');

        const asking = task({ status: { state: 'TASK_STATE_INPUT_REQUIRED', message: { role: 'ROLE_AGENT', parts: [{ text: 'Your email?' }] } } });
        const askingTurn = conversationTurn(asking, DEFAULT_SETTINGS, 'en');
        expect(askingTurn.text).toBe('Your email?');
        expect(askingTurn.interrupt).toMatchObject({ kind: 'user_message', question: 'Your email?', continues: false });
        expect(askingTurn.settled).toBe(true);

        const operatorWait = task({ status: { state: 'TASK_STATE_INPUT_REQUIRED', message: { role: 'ROLE_AGENT', parts: [{ text: 'Operator will answer' }], metadata: { platform_interrupt: { body: { kind: 'operator_task', handoff_mode: 'takeover' } } } } } });
        const operatorTurn = conversationTurn(operatorWait, DEFAULT_SETTINGS, 'en');
        // Ожидание оператора — не вопрос пользователю, текст ответа пустой
        expect(operatorTurn.text).toBe('');
        expect(operatorTurn.interrupt).toMatchObject({ kind: 'operator_task', continues: true, handoffMode: 'takeover' });

        const completedByStatus = task({ status: { state: 'TASK_STATE_COMPLETED', message: { role: 'ROLE_AGENT', parts: [{ text: 'Done via status' }] } } });
        expect(conversationTurn(completedByStatus, DEFAULT_SETTINGS, 'en').text).toBe('Done via status');
        const working = task({ status: { state: 'TASK_STATE_WORKING', message: { role: 'ROLE_AGENT', parts: [{ text: 'partial' }] } } });
        expect(conversationTurn(working, DEFAULT_SETTINGS, 'en')).toMatchObject({ text: '', settled: false });
        expect(conversationTurn(task({ status: undefined }), DEFAULT_SETTINGS, 'en')).toMatchObject({ state: 'TASK_STATE_SUBMITTED', settled: false });
    });

    it('drops an interrupt question that only echoes the response text, keeping kind and actions', () => {
        const handoffStatus = (question: string) => ({
            state: 'TASK_STATE_INPUT_REQUIRED',
            message: { role: 'ROLE_AGENT', parts: [{ text: question }], metadata: { platform_interrupt: { question, body: { kind: 'handoff', target_flow_id: 'networkle' } } } },
        });
        const echoed = conversationTurn(task({ status: handoffStatus('Передаю управление агенту «NETWORKLE»'), artifacts: [textArtifact('response', 'Передаю управление агенту «NETWORKLE»\n')] }), DEFAULT_SETTINGS, 'ru');
        expect(echoed.text).toBe('Передаю управление агенту «NETWORKLE»\n');
        expect(echoed.interrupt).toMatchObject({ kind: 'handoff', question: '', continues: true });

        const distinct = conversationTurn(task({ status: handoffStatus('Подключаю NETWORKLE'), artifacts: [textArtifact('response', 'Секунду')] }), DEFAULT_SETTINGS, 'ru');
        expect(distinct.interrupt).toMatchObject({ kind: 'handoff', question: 'Подключаю NETWORKLE' });

        const oauth = { state: 'TASK_STATE_INPUT_REQUIRED', message: { role: 'ROLE_AGENT', parts: [{ text: 'Authorize Google' }], metadata: { platform_interrupt: { question: 'Authorize Google', body: { kind: 'oauth_required', auth_url: 'https://auth' } } } } };
        const oauthTurn = conversationTurn(task({ status: oauth, artifacts: [textArtifact('response', 'Authorize Google')] }), DEFAULT_SETTINGS, 'en');
        expect(oauthTurn.interrupt).toMatchObject({ kind: 'oauth_required', question: '', authUrl: 'https://auth' });
    });

    it('shows an ask_user answer without acknowledging another message with the same text', () => {
        const asking = task({
            status: { state: 'TASK_STATE_INPUT_REQUIRED' },
            history: [
                { messageId: 'u1', role: 'ROLE_USER', taskId: 't1', parts: [{ text: 'zambas124' }] },
                {
                    messageId: 'q1',
                    role: 'ROLE_AGENT',
                    taskId: 't1',
                    parts: [{ text: '' }],
                    metadata: {
                        tool_calls: [{ id: 'call-1', name: 'ask_user', arguments: { question: 'Создать задачу?' } }],
                    },
                },
                {
                    messageId: 'a1',
                    role: 'ROLE_AGENT',
                    taskId: 't1',
                    parts: [{ text: 'создай' }],
                    metadata: { tool_call_id: 'call-1' },
                },
            ],
        });
        expect(conversationLog(asking).map((entry) => [entry.role, entry.text])).toEqual([
            ['user', 'zambas124'],
            ['assistant', 'Создать задачу?'],
            ['user', 'создай'],
        ]);

        const store = new FlowUIStore();
        store.resetContext('c1');
        store.setPending({ text: 'создай', files: [], action: null, messageId: 'local' });
        store.applyFrame({ result: { task: task({
            status: { state: 'TASK_STATE_INPUT_REQUIRED' },
            history: [{ messageId: 'u1', role: 'ROLE_USER', taskId: 't1', parts: [{ text: 'zambas124' }] }],
        }) } });
        expect(store.pending).not.toBeNull();
        store.applyFrame({ result: { task: asking } });
        expect(store.pending?.messageId).toBe('local');
        const resumed = storedTurns(store, 'ru')[0];
        if (resumed === undefined) throw new Error('conversation turn is required');
        expect(resumed.entries.map((entry) => entry.text)).toEqual([
            'zambas124',
            'Создать задачу?',
            'создай',
        ]);
    });

    it('keeps each response and its activity before the corresponding ask_user answer on resume and reload', () => {
        const store = new FlowUIStore();
        store.resetContext('c1');
        const ask = { id: 'ask', name: 'ask_user', arguments: { question: 'When?' } };
        const history = [
            { messageId: 'first', role: 'ROLE_USER', parts: [{ text: 'Plan' }] },
            { messageId: 'q', role: 'ROLE_AGENT', parts: [{ text: 'First step' }], metadata: { tool_calls: [ask] } },
            { messageId: 'reply', role: 'ROLE_USER', parts: [{ text: 'July' }] },
        ];
        const artifacts = [
            dataArtifact('memory:recall:m', { hit_count: 2 }),
            textArtifact('response', 'First step'),
            dataArtifact('tool_call:ask', { tool: 'ask_user', tool_call_id: 'ask', args: ask.arguments }),
        ];
        store.setStreaming(true);
        store.setPending({ text: 'July', files: [], action: null, messageId: 'reply' });
        store.applyFrame({ result: { task: task({
            status: { state: 'TASK_STATE_INPUT_REQUIRED', message: { parts: [{ text: 'When?' }] } }, history, artifacts,
        }) } });
        store.activeTaskId = 't1';
        const resumed = storedTurns(store)[0];
        expect(resumed).toMatchObject({ settled: false, interrupt: null, text: '', activity: [] });
        expect(resumed?.entries.map(e => e.text)).toEqual(['Plan', 'First step', 'When?', 'July']);
        expect(resumed?.entries[1]?.activity?.map(item => item.kind)).toEqual(['memory']);
        store.applyFrame({ result: { statusUpdate: { taskId: 't1', contextId: 'c1', status: { state: 'TASK_STATE_COMPLETED' } } } });
        expect(store.taskRunning).toBe(false);
        const restored = conversationTurn(task({
            history: [...history, { role: 'ROLE_AGENT', parts: [{ text: 'July' }], metadata: { tool_call_id: 'ask' } },
                { role: 'ROLE_AGENT', parts: [{ text: 'Ready' }] }],
            artifacts: [...artifacts, textArtifact('response', 'Ready', { artifactId: 'second' })],
        }), DEFAULT_SETTINGS, 'en');
        expect([...restored.entries.map(e => e.text), restored.text]).toEqual(['Plan', 'First step', 'When?', 'July', 'Ready']);
    });

    it('preserves repeated answers, separate questions and matching activity through multiple interruptions', () => {
        const first = { id: 'a', name: 'ask_user', arguments: { question: 'Dates?' } };
        const second = { id: 'b', name: 'ask_user', arguments: { question: 'Flights?' } };
        const history = [
            { role: 'ROLE_USER', parts: [{ text: 'Trip' }] },
            ...[first, second].flatMap(call => [
                { role: 'ROLE_AGENT', metadata: { tool_calls: [call] } },
                { role: 'ROLE_USER', parts: [{ text: 'Yes' }] },
                { role: 'ROLE_AGENT', parts: [{ text: 'Yes' }], metadata: { tool_call_id: call.id } },
            ]),
        ];
        const artifacts = [
            ...[first, second].flatMap(({ id, arguments: args }) => [
                textArtifact('reasoning', id, { artifactId: 'thought-' + id }),
                textArtifact('response', 'Next', { artifactId: 'response-' + id }),
                dataArtifact('tool_call:' + id, { tool: 'ask_user', tool_call_id: id, args }),
            ]),
            textArtifact('response', 'Ready'),
        ];
        const turn = conversationTurn(task({ history, artifacts }), { show_reasoning: true }, 'en');
        expect([...turn.entries.map(e => e.text), turn.text]).toEqual(['Trip', 'Next', 'Dates?', 'Yes', 'Next', 'Flights?', 'Yes', 'Ready']);
        expect(turn.entries.flatMap(e => e.activity?.map(a => a.detail) ?? [])).toEqual(['a', 'b']);
        expect(turn.reasoning).toBe('');
        expect(conversationTurn(task({ history, artifacts }), {}, 'en').entries.flatMap(e => e.activity ?? [])).toEqual([]);
    });

    it('hides memory independently from tools and keeps repeated replies in different exchanges', () => {
        const result = conversationTurn(task({
            history: ['A', 'B', 'A'].map((text, i) => ({ role: i === 1 ? 'ROLE_AGENT' : 'ROLE_USER', parts: [{ text }] })),
            artifacts: [dataArtifact('memory:retain:m', { written_count: 1 }),
                dataArtifact('tool_call:t', { tool: 'search', tool_call_id: 't' }), textArtifact('response', 'B')],
        }), { show_memory: false }, 'en');
        expect(result.activity.map(item => item.label)).toEqual(['Search']);
        expect([...result.entries.map(e => e.text), result.text]).toEqual(['A', 'B', 'A', 'B']);
    });

    it('keeps the user message of a streaming turn: SUBMITTED snapshot first, then status/artifact frames', () => {
        const store = new FlowUIStore();
        store.resetContext('c1');
        store.setPending({ text: 'hello', files: [], action: null, messageId: 'm1' });
        store.applyFrame({ result: { task: task({
            status: { state: 'TASK_STATE_SUBMITTED' },
            history: [{ messageId: 'm1', role: 'ROLE_USER', taskId: 't1', parts: [{ text: 'hello' }] }],
        }) } });
        expect(store.pending).toBeNull();
        store.applyFrame({ result: { statusUpdate: { taskId: 't1', contextId: 'c1', status: { state: 'TASK_STATE_WORKING' } } } });
        store.applyFrame({ result: { artifactUpdate: { taskId: 't1', contextId: 'c1', append: true, lastChunk: false, artifact: textArtifact('response', 'Hi') } } });
        expect(storedTurns(store)[0]).toMatchObject({ user: { text: 'hello' }, text: 'Hi', settled: false });
        store.applyFrame({ result: { statusUpdate: { taskId: 't1', contextId: 'c1', status: { state: 'TASK_STATE_COMPLETED' } } } });
        expect(storedTurns(store)[0]).toMatchObject({ user: { text: 'hello' }, text: 'Hi', settled: true });
    });

    it('maps every ordered task of the store and dedupes session files by file_id or url', () => {
        const store = new FlowUIStore();
        store.resetContext('c1');
        const upload = { url: 'https://f/api/v1/files/download/f1/a.pdf', filename: 'a.pdf', mediaType: 'application/pdf' };
        const external = { url: 'https://cdn.example/x/photo.png', filename: 'photo.png', mediaType: 'image/png' };
        store.applyFrame({ result: { task: task({ id: 't1', history: [{ role: 'ROLE_USER', parts: [{ text: 'first' }, upload, external] }] }) } });
        store.applyFrame({ result: { task: task({ id: 't2', history: [{ role: 'ROLE_USER', parts: [{ text: 'second' }, upload, external] }],
            artifacts: [{ artifactId: 'state', name: 'state', parts: [{ data: { files: [
                { file_id: 'f1', url: 'https://f/api/v1/files/download/f1/a.pdf', original_name: 'a.pdf', content_type: 'application/pdf', file_size: 10 },
                { file_id: 'f2', url: 'https://f/api/v1/files/download/f2/b.png', original_name: 'b.png', content_type: 'image/png', file_size: 20 },
                { file_id: 'f2', file_size: 25 },
                'garbage', { url: '' },
            ] }, mediaType: 'application/json' }] }] }) } });
        const turns = storedTurns(store);
        expect(turns.map((turn) => [turn.taskId, turn.user?.text])).toEqual([['t1', 'first'], ['t2', 'second']]);
        const files = sessionFiles(store);
        expect(files).toHaveLength(3);
        expect(files.map((file) => file.file_id)).toEqual(['f1', null, 'f2']);
        expect(files[0]).toEqual({ file_id: 'f1', url: 'https://f/api/v1/files/download/f1/a.pdf', original_name: 'a.pdf', content_type: 'application/pdf', file_size: 10 });
        expect(files[1]).toMatchObject({ file_id: null, url: 'https://cdn.example/x/photo.png', original_name: 'photo.png', content_type: 'image/png' });
        expect(files[2]).toEqual({ file_id: 'f2', url: 'https://f/api/v1/files/download/f2/b.png', original_name: 'b.png', content_type: 'image/png', file_size: 25 });
    });
});

describe('deriveTurnToasts', () => {
    function storeWith(activeTask: FlowUiTask | null) {
        const store = new FlowUIStore();
        store.resetContext('c1');
        if (activeTask) {
            store.applyFrame({ result: { task: activeTask } });
            store.activeTaskId = typeof activeTask.id === 'string' ? activeTask.id : null;
        }
        return store;
    }

    it('shows a working toast with the last three non-error activity labels while the task runs', () => {
        const artifacts = ['a', 'b', 'c', 'd'].map((name) => dataArtifact('tool_call', { tool: `tool_${name}`, tool_call_id: name }, `tool_call_${name}`));
        artifacts.push(dataArtifact('node_error_x', { error: 'boom' }));
        const store = storeWith(task({ status: { state: 'TASK_STATE_WORKING' }, artifacts }));
        const toasts = deriveTurnToasts(store, DEFAULT_SETTINGS, 'en', { allowCancel: true });
        expect(Object.isFrozen(toasts)).toBe(true);
        expect(toasts).toEqual([{ id: 'working:t1', kind: 'working', title: 'Agent is working…', body: 'Tool “tool b” · Tool “tool c” · Tool “tool d”', streaming: true, canCancel: true, dismissible: false }]);
        expect(deriveTurnToasts(store, DEFAULT_SETTINGS, 'ru')[0]).toMatchObject({ title: 'Агент работает…', canCancel: false });
    });

    it('shows error or truncated response toasts once settled, and nothing without an active task or text', () => {
        expect(deriveTurnToasts(storeWith(null), DEFAULT_SETTINGS, 'en')).toEqual([]);
        const failed = storeWith(task({ status: { state: 'TASK_STATE_FAILED', message: { role: 'ROLE_AGENT', parts: [{ text: 'Quota' }] } } }));
        expect(deriveTurnToasts(failed, { ...DEFAULT_SETTINGS, errors: 'detailed' }, 'en')).toEqual([{ id: 'error:t1', kind: 'error', title: 'Error', body: 'Quota', streaming: false, canCancel: false, dismissible: true }]);
        const long = 'y'.repeat(300);
        const answered = storeWith(task({ artifacts: [textArtifact('response', long)] }));
        const [toast] = deriveTurnToasts(answered, DEFAULT_SETTINGS, 'en');
        expect(toast).toMatchObject({ id: 'response:t1', kind: 'response', title: 'Response', dismissible: true });
        expect(toast?.body).toBe(`${'y'.repeat(280)}…`);
        const short = storeWith(task({ artifacts: [textArtifact('response', 'ok')] }));
        expect(deriveTurnToasts(short, DEFAULT_SETTINGS, 'en')[0]?.body).toBe('ok');
        expect(deriveTurnToasts(storeWith(task()), DEFAULT_SETTINGS, 'en')).toEqual([]);
    });
});
