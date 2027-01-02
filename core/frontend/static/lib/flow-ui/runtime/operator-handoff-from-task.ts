/**
 * Interrupt Task из ``status.message.metadata.platform_interrupt`` (A2A INPUT_REQUIRED).
 * ``operator_task``, ``oauth_required`` и ``handoff`` продолжаются без хода пользователя —
 * такие Tasks клиент дочитывает через SubscribeToTask до terminal-состояния.
 */

import { isPlainRecord, recordOrEmpty, stringField } from '../../events/payload.js';
import { isInterruptedTaskState } from '../../a2a/a2a-stream.js';
import { textFromParts } from '../../a2a/parts.js';

// client_tools: волну резюмит Desktop или sweeper дедлайна без хода пользователя —
// браузер обязан тейлить ход, иначе продолжение невидимо до перезагрузки.
const CONTINUING_KINDS: ReadonlySet<string> = new Set(['operator_task', 'oauth_required', 'handoff', 'client_tools']);

type FlowUiRecord = Record<string, unknown>;

export interface FlowUiTaskInterrupt {
    kind: string;
    question: string;
    continues: boolean;
    handoffMode: string;
    workItemId: string | null;
    taskTitle: string;
    authUrl: string;
    provider: string;
    service: string;
}

export function taskInterrupt(task: FlowUiRecord | null | undefined): FlowUiTaskInterrupt | null {
    if (!task || typeof task !== 'object') return null;
    const status = recordOrEmpty(task.status);
    if (!isInterruptedTaskState(status.state)) return null;
    const message = recordOrEmpty(status.message);
    const owner = recordOrEmpty(task.metadata);
    const meta = recordOrEmpty(message.metadata);
    const breakpoint = owner.breakpoint === true || meta.breakpoint === true;
    const interrupt = recordOrEmpty(meta.platform_interrupt ?? owner.platform_interrupt);
    const body = recordOrEmpty(interrupt.body);
    const kind = breakpoint ? 'breakpoint' : stringField(body.kind) ?? 'user_message';
    return {
        kind,
        question: stringField(interrupt.question) ?? textFromParts(message.parts),
        continues: CONTINUING_KINDS.has(kind),
        handoffMode: stringField(body.handoff_mode) ?? 'single_reply',
        workItemId: stringField(body.work_item_id),
        taskTitle: stringField(body.task_title) ?? '',
        authUrl: stringField(body.auth_url) ?? '',
        provider: stringField(body.provider) ?? '',
        service: stringField(body.service) ?? '',
    };
}

export interface OperatorHandoff {
    mode: 'single_reply' | 'takeover';
    workItemId: string | null;
    taskId: string;
}

export function operatorHandoffFromTask(task: FlowUiRecord | null | undefined): OperatorHandoff | null {
    if (!task) return null;
    const interrupt = taskInterrupt(task);
    if (interrupt === null || interrupt.kind !== 'operator_task') return null;
    if (interrupt.handoffMode !== 'takeover' && interrupt.handoffMode !== 'single_reply') {
        throw new Error(`operatorHandoffFromTask: unsupported handoff_mode ${JSON.stringify(interrupt.handoffMode)}`);
    }
    const taskId = task.id ? String(task.id) : '';
    return { mode: interrupt.handoffMode, workItemId: interrupt.workItemId, taskId };
}

export function operatorHandoffFromTasks(tasksById: unknown, taskOrder: unknown): OperatorHandoff | null {
    const order: unknown[] = Array.isArray(taskOrder) ? taskOrder : [];
    const byId = recordOrEmpty(tasksById);
    for (let index = order.length - 1; index >= 0; index -= 1) {
        const raw = byId[String(order[index])];
        if (raw !== undefined && raw !== null && !isPlainRecord(raw)) {
            throw new Error('operatorHandoffFromTasks: task must be an object');
        }
        const handoff = operatorHandoffFromTask(raw);
        if (handoff) return handoff;
    }
    return null;
}
