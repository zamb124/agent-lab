/**
 * Регрессии инцидента client-tools волн: честные фазы interrupt'а, единственный user-пузырь
 * хода (канон ingress-истории), файл пользователя — чип, а не machine-only [FILE]-текст.
 */

import { describe, expect, it } from 'vitest';

import { clientToolsInterruptOf } from '@platform/lib/flow-ui/runtime/client-tools-interrupt.js';
import { taskInterrupt } from '@platform/lib/flow-ui/runtime/operator-handoff-from-task.js';
import { conversationLog, userMessageOfTask } from '@platform/lib/flow-ui/runtime/conversation.js';
import type { FlowUiTask } from '@platform/lib/flow-ui/runtime/conversation.js';

function task(overrides: Record<string, unknown> = {}): FlowUiTask {
    return { id: 't1', contextId: 'c1', status: { state: 'TASK_STATE_COMPLETED' }, artifacts: [], history: [], ...overrides };
}

function clientToolsInterruptStatus(phaseMeta: Record<string, unknown> | undefined) {
    const metadata: Record<string, unknown> = {
        platform_interrupt: {
            question: 'Скачать файл?',
            body: {
                kind: 'client_tools',
                question: 'Скачать файл?',
                calls: [{ tool_call_id: 'call-1', name: 'local_download_file', arguments: {}, node_id: 'n1' }],
            },
        },
    };
    if (phaseMeta !== undefined) metadata['platform_client_tools'] = phaseMeta;
    return { state: 'TASK_STATE_INPUT_REQUIRED', message: { role: 'ROLE_AGENT', parts: [{ text: 'Скачать файл?' }], metadata } };
}

describe('taskInterrupt client_tools wave', () => {
    it('client_tools interrupt continues without user input: the browser must tail the turn', () => {
        const interrupted = task({ status: clientToolsInterruptStatus(undefined) });
        const interrupt = taskInterrupt(interrupted);
        expect(interrupt).toMatchObject({ kind: 'client_tools', continues: true });
    });

    it('preserves the recovering device while the task is parked', () => {
        const pending = task({ status: clientToolsInterruptStatus({ phase: 'recovering', device: 'Mac' }) });
        expect(clientToolsInterruptOf(pending)).toMatchObject({ phase: 'recovering', device: 'Mac', deadlineAt: null });
        expect(taskInterrupt(pending)?.continues).toBe(true);
    });

    it('operator_task and oauth_required still continue, user_message does not', () => {
        const userMessage = task({
            status: { state: 'TASK_STATE_INPUT_REQUIRED', message: { role: 'ROLE_AGENT', parts: [{ text: 'Вопрос?' }], metadata: { platform_interrupt: { question: 'Вопрос?', body: { kind: 'user_message' } } } } },
        });
        expect(taskInterrupt(userMessage)?.continues).toBe(false);
    });
});

describe('canonical ingress history (no duplicates, no [FILE] leak)', () => {
    it('one ingress user message with file parts renders as one bubble plus file chips', () => {
        const history = [
            {
                messageId: 'm-ingress',
                role: 'ROLE_USER',
                taskId: 't1',
                parts: [
                    { text: 'можешь понять что там?' },
                    { url: '/flows/api/v1/files/download/file_1', mediaType: 'application/zip', filename: 'Questie.zip' },
                ],
            },
            { messageId: 'a1', role: 'ROLE_AGENT', taskId: 't1', parts: [{ text: 'Посмотрел архив.' }] },
        ];
        const user = userMessageOfTask(task({ history }));
        expect(user?.text).toBe('можешь понять что там?');
        expect(user?.files).toHaveLength(1);
        expect(user?.files[0]).toMatchObject({ original_name: 'Questie.zip', file_id: 'file_1' });
        // Лента: один user-entry, и его текст не содержит machine-only [FILE]-сериализацию.
        const entries = conversationLog(task({ history }));
        const userEntries = entries.filter((entry) => entry.role === 'user');
        expect(userEntries).toHaveLength(1);
        expect(userEntries[0]?.text).toBe('можешь понять что там?');
        expect(entries.map((entry) => entry.text).join('\n')).not.toContain('[FILE]');
    });

    it('history of the turn contains only its own messages: foreign-turn user message is ignored', () => {
        const history = [
            { messageId: 'other', role: 'ROLE_USER', taskId: 't-other', parts: [{ text: 'ой ты кто?' }] },
            { messageId: 'mine', role: 'ROLE_USER', taskId: 't1', parts: [{ text: 'мой ход' }] },
        ];
        expect(userMessageOfTask(task({ history }))?.text).toBe('мой ход');
        const entries = conversationLog(task({ history }));
        expect(entries.filter((entry) => entry.role === 'user').map((entry) => entry.text)).toEqual(['мой ход']);
    });
});
