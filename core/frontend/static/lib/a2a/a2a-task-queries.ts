/** Чтение сохранённых задач A2A. Только серверная история подтверждает приём сообщения. */
import { isPlainRecord } from '../events/payload.js';
import { buildGetTaskBody, buildListTasksBody, type A2aRpcBody, type A2aUserMessage } from './a2a-codec.js';

type RequestTask = (body: A2aRpcBody) => Promise<Record<string, unknown>>;

export function historyHasUserMessage(history: unknown, messageId: string): boolean {
    return Array.isArray(history) && history.some(item =>
        isPlainRecord(item) && item.role === 'ROLE_USER' && item.messageId === messageId);
}

export async function acceptedTask(message: A2aUserMessage, request: RequestTask) {
    if (!message.taskId || !message.contextId) return null;
    const { result } = await request(buildGetTaskBody(message.taskId));
    if (!isPlainRecord(result) || result.id !== message.taskId || result.contextId !== message.contextId) return null;
    return historyHasUserMessage(result.history, message.messageId) ? result : null;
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
            if (!isPlainRecord(task)) throw new Error('flow-ui: ListTasks task must be an object');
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
