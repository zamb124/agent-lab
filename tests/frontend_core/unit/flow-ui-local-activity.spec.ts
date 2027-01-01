/** Лента flow-ui: local_* tools обязаны визуально отличаться как исполняемые на компьютере пользователя. */

import { describe, expect, it } from 'vitest';
import { taskActivity, type FlowUiTask } from '@platform/lib/flow-ui/runtime/conversation.js';

function taskWithTool(payload: Record<string, unknown>): FlowUiTask {
    return {
        id: 'task-1',
        status: { state: 'TASK_STATE_WORKING' },
        artifacts: [
            {
                artifactId: 'a1',
                name: 'tool_call_c1',
                parts: [{ data: payload }],
            },
        ],
    };
}

describe('taskActivity local tool highlighting', () => {
    it('marks local_* tools as local_tool and exposes the target path in label', () => {
        const items = taskActivity(
            taskWithTool({
                tool: 'local_read',
                tool_call_id: 'c1',
                args: { path: 'documents/отчёт.txt' },
            }),
            { show_activity: true, tool_calls: 'detailed', errors: 'detailed' },
            'ru',
        );
        expect(items).toHaveLength(1);
        expect(items[0]!.kind).toBe('local_tool');
        expect(items[0]!.label).toBe('Чтение локального файла · documents/отчёт.txt');
    });

    it('uses command as the visible target for local_shell', () => {
        const items = taskActivity(
            taskWithTool({
                tool: 'local_shell',
                tool_call_id: 'c1',
                args: { command: 'python scripts/build.py' },
            }),
            { show_activity: true, tool_calls: 'detailed', errors: 'detailed' },
            'ru',
        );
        expect(items[0]!.kind).toBe('local_tool');
        expect(items[0]!.label).toBe('Команда на устройстве · python scripts/build.py');
    });


    it('keeps the target label when the result artifact without args arrives', () => {
        // Регрессия живого прогона: result-артефакт не несёт args и не должен
        // затирать подпись «read · path», собранную на call-артефакте.
        const task: FlowUiTask = {
            id: 'task-1',
            status: { state: 'TASK_STATE_WORKING' },
            artifacts: [
                {
                    artifactId: 'a1',
                    name: 'tool_call:c1',
                    parts: [{ data: { tool: 'local_read', tool_call_id: 'c1', args: { path: 'documents/отчёт.txt' } } }],
                },
                {
                    artifactId: 'a2',
                    name: 'tool_result:c1',
                    parts: [{ data: { tool: 'local_read', tool_call_id: 'c1', outcome: 'ok', result: 'содержимое' } }],
                },
            ],
        };
        const items = taskActivity(task, { show_activity: true, tool_calls: 'detailed', errors: 'detailed' }, 'ru');
        expect(items).toHaveLength(1);
        expect(items[0]!.label).toBe('Чтение локального файла · documents/отчёт.txt');
        expect(items[0]!.status).toBe('done');
    });

    it('keeps server-side tools in the ordinary tool kind', () => {
        const items = taskActivity(
            taskWithTool({
                tool: 'web_search',
                tool_call_id: 'c1',
                args: { path: 'not-a-local-path' },
            }),
            { show_activity: true, tool_calls: 'detailed', errors: 'detailed' },
            'ru',
        );
        expect(items[0]!.kind).toBe('tool');
        expect(items[0]!.label).toBe('Поиск в интернете');
    });
});
