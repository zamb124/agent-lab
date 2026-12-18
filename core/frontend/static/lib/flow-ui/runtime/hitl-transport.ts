/**
 * Транспорт оператора (profile ``operator_handoff``): история и live-кадры — A2A Task
 * пользователя через ``FlowUIClient`` (ListTasks + SubscribeToTask), отправка — HITL REST
 * (``takeover``) либо завершение WorkItem ответом (``single_reply``).
 */

import { buildWorkItemFileCreateSpecJson } from '../../utils/file-create-spec.js';
import { isPlatformFileRef, resolvePlatformFileRefs } from '../../utils/platform-file-upload.js';
import { isPlainRecord } from '../../events/payload.js';
import { A2aRejection, A2aTransportError } from '../../a2a/a2a-stream.js';
import { randomUuid } from '../../a2a/a2a-codec.js';
import { flowUIText } from '../utils/text.js';
import type { FlowUiBlock, FlowUiRecord } from './flow-ui-store.js';
import { templatePaths } from './templating.js';
import type { FlowUIClient } from './flow-ui-client.js';

type FlowUiLocale = 'ru' | 'en';

export interface HitlConversation {
    session_id: string;
    context_id: string;
    flow_id: string;
    branch_id?: string;
    a2a_task_id: string;
}

interface HitlConnection {
    baseUrl: string;
    credentials: RequestCredentials;
    getHeaders: () => Promise<Record<string, string>>;
}

function confirmedTurn(turn: unknown, key: string): boolean {
    return isPlainRecord(turn) && turn.role === 'operator' && turn.message_id === 'hitl-op:' + key;
}

function fieldValueText(value: unknown, locale: FlowUiLocale): string {
    if (Array.isArray(value)) return value.map((item) => fieldValueText(item, locale)).join(', ');
    if (typeof value === 'boolean') return flowUIText(locale, value ? 'value_yes' : 'value_no');
    if (isPlatformFileRef(value)) return value.original_name;
    if (value === null || value === undefined) return '';
    if (typeof value === 'object') return JSON.stringify(value);
    return String(value);
}

/**
 * Ход оператора из ui-action. HITL REST принимает только текст и файлы, поэтому значения
 * полей идут строками «подпись: значение» в порядке страницы, файлы ``file_upload`` —
 * вложениями, а действие без полей уходит своим именем.
 *
 * @param {{ name: string }} action
 * @param {Record<string, unknown>} fields
 * @param {object[]} inputBlocks блоки активной страницы, пишущие поле state
 * @param {'ru' | 'en'} locale
 * @returns {{ text: string, files: object[] }}
 */
export function operatorTurnFromAction(
    action: { name?: unknown } | null | undefined,
    fields: FlowUiRecord,
    inputBlocks: FlowUiBlock[],
    locale: FlowUiLocale,
): { text: string; files: unknown[] } {
    if (!action || typeof action.name !== 'string' || action.name === '') {
        throw new Error('hitl-transport: operator action requires name');
    }
    const lines: string[] = [];
    const files: unknown[] = [];
    for (const block of inputBlocks) {
        const field = block.field as string;
        if (!Object.prototype.hasOwnProperty.call(fields, field)) continue;
        const value = fields[field];
        if (block.type === 'file_upload') {
            if (Array.isArray(value)) files.push(...value);
            continue;
        }
        const label = typeof block.label === 'string' && block.label !== '' && templatePaths(block.label).length === 0
            ? block.label
            : field;
        lines.push(`${label}: ${fieldValueText(value, locale)}`);
    }
    return { text: lines.length > 0 ? lines.join('\n') : action.name, files };
}

export class FlowUIHitlTransport {
    readonly conversation: HitlConversation;
    readonly mode: 'single_reply' | 'takeover';
    readonly workItemId: string;
    private readonly connection: HitlConnection;
    private readonly abort = new AbortController();
    private _client: FlowUIClient | null = null;
    completed = false;

    constructor(workItemId: string, policy: { mode?: string; conversation?: HitlConversation } | null, connection: HitlConnection) {
        if (!workItemId.trim() || !connection.baseUrl.trim()) throw new Error('hitl-transport: work item and base URL required');
        if (policy?.mode !== 'single_reply' && policy?.mode !== 'takeover') throw new Error('hitl-transport: invalid mode');
        const conversation = policy.conversation;
        if (!conversation) throw new Error('hitl-transport: conversation required');
        for (const key of ['session_id', 'context_id', 'flow_id', 'a2a_task_id'] as const) {
            if (typeof conversation[key] !== 'string' || !conversation[key].trim()) throw new Error(`hitl-transport: missing ${key}`);
        }
        this.workItemId = workItemId.trim();
        this.conversation = conversation;
        this.mode = policy.mode;
        this.connection = connection;
    }

    async attach(client: FlowUIClient) {
        this._client = client;
        await client.open({ contextId: this.conversation.context_id });
        if (!this.abort.signal.aborted) client.tail(this.conversation.a2a_task_id, { untilTerminal: true });
    }

    private async request(url: string, body?: FlowUiRecord): Promise<unknown> {
        const headers = await this.connection.getHeaders();
        const { signal } = this.abort;
        try {
            const response = await fetch(url, {
                signal, credentials: this.connection.credentials, method: body ? 'POST' : 'GET',
                headers: { Accept: 'application/json', 'Content-Type': 'application/json', ...headers },
                body: body ? JSON.stringify(body) : null,
            });
            if (response.status >= 400 && response.status < 500 && response.status !== 408) {
                throw new A2aRejection(`hitl-transport: HTTP ${response.status}`);
            }
            if (!response.ok) throw new A2aTransportError(`hitl-transport: HTTP ${response.status}`);
            return await response.json();
        } catch (error) {
            signal.throwIfAborted();
            if (error instanceof TypeError || error instanceof SyntaxError) throw new A2aTransportError(error.message, { cause: error });
            throw error;
        }
    }

    /** Сверяем ключ именно этой отправки, включая случай уже закрытой другим оператором задачи. */
    private confirms(value: unknown, key: string, snapshot: boolean): boolean {
        if (!isPlainRecord(value)) return false;
        if (this.mode === 'single_reply') {
            return value.work_item_id === this.workItemId && value.state === 'done'
                && isPlainRecord(value.resolution) && value.resolution.resolution_id === key;
        }
        if (!snapshot) return confirmedTurn(value, key);
        return value.work_item_id === this.workItemId && Array.isArray(value.turns)
            && value.turns.some(turn => confirmedTurn(turn, key));
    }

    async send(input: { text: string; files: unknown[] }, onFilesReady?: () => void) {
        const client = this._client;
        if (!client || this.completed || client.store.streaming || client.store.offline) throw new Error('hitl-transport: cannot send');
        const text = input.text.trim();
        const single = this.mode === 'single_reply';
        const id = encodeURIComponent(this.workItemId);
        const url = single ? `/worktracker/api/v1/work-items/${id}`
            : `${this.connection.baseUrl.replace(/\/$/, '')}/api/v1/hitl/${id}/conversation`;
        const key = randomUuid();
        client.store.setStreaming(true);
        if (client.store.error) client.store.setError(null);
        try {
            const files = await resolvePlatformFileRefs(input.files, {
                buildSpec: () => buildWorkItemFileCreateSpecJson({ workItemId: this.workItemId }),
                credentials: this.connection.credentials,
                headers: await this.connection.getHeaders(),
            });
            if (!text && !files.length) throw new Error('hitl-transport: send requires text or files');
            const body = single ? { resolution_id: key, resolution_text: text, resolution_files: files }
                : { text, idempotency_key: key, file_ids: files.map(file => file.file_id) };
            onFilesReady?.();
            try {
                const result = await this.request(url + (single ? '/complete' : '/messages'), body);
                if (!this.confirms(result, key, false)) throw new Error('hitl-transport: wrong reply identity');
            } catch (error) {
                if (!(error instanceof A2aTransportError)) throw error;
                const snapshot = await client.checkDelivery(this.abort.signal, () => this.request(url));
                if (!this.confirms(snapshot, key, true)) throw error;
            }
            this.completed = single;
        } finally {
            client.store.setStreaming(false);
        }
    }

    dispose() {
        this.abort.abort();
        this._client?.stopTail();
        this._client = null;
    }
}
