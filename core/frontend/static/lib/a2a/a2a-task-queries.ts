/** Чтение сохранённых задач A2A. Только серверная история подтверждает приём сообщения. */
import { isPlainRecord } from '../events/payload.js';
import { buildGetTaskBody, buildListTasksBody, type A2aRpcBody, type A2aUserMessage } from './a2a-codec.js';

type RequestTask = (body: A2aRpcBody) => Promise<Record<string, unknown>>;

export function historyHasUserMessage(history: unknown, messageId: string): boolean {
    return Array.isArray(history) && history.some(item =>
        isPlainRecord(item) && item.role === 'ROLE_USER' && item.messageId === messageId);
}

type Turn = Pick<A2aUserMessage, 'taskId' | 'contextId' | 'messageId'>;

export function confirmsTurn(task: unknown, message: Turn): boolean {
    return isPlainRecord(task) && task.id === message.taskId && task.contextId === message.contextId
        && historyHasUserMessage(task.history, message.messageId);
}

export async function acceptedTask(message: Turn, request: RequestTask) {
    if (!message.taskId || !message.contextId) return null;
    try {
        const { result } = await request(buildGetTaskBody(message.taskId));
        if (!isPlainRecord(result) || result.id !== message.taskId || result.contextId !== message.contextId) {
            throw new Error('flow-ui: GetTask returned a different task');
        }
        return confirmsTurn(result, message) ? result : null;
    } catch (error) {
        if (error instanceof Error && 'code' in error && error.code === -32001) return null;
        throw error;
    }
}

/** Сохраняем порядок создания с сервера. Повтор задачи либо курсора означает ошибку протокола. */
export async function* contextTasks(contextId: string, request: RequestTask) {
    const taskIds = new Set<string>();
    const cursors = new Set<string>();
    let pageToken = '';
    do {
        const { result } = await request(buildListTasksBody({ contextId, pageToken }));
        if (!isPlainRecord(result) || !Array.isArray(result.tasks)) {
            throw new Error('flow-ui: ListTasks result.tasks must be an array');
        }
        for (const task of result.tasks) {
            if (!isPlainRecord(task) || task.contextId !== contextId) throw new Error('flow-ui: ListTasks returned invalid context');
            if (typeof task.id !== 'string' || !task.id || taskIds.has(task.id)) {
                throw new Error('flow-ui: ListTasks returned duplicate task');
            }
            taskIds.add(task.id);
            yield task;
        }
        const next = result.nextPageToken ?? '';
        if (typeof next !== 'string') throw new Error('flow-ui: ListTasks nextPageToken must be a string');
        if (cursors.has(next)) throw new Error('flow-ui: ListTasks returned duplicate cursor');
        cursors.add(next);
        pageToken = next;
    } while (pageToken);
}
