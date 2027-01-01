import type { ClientToolCallSpec, ClientToolResultItem } from './contract.gen.js';
import { isPlainRecord } from '../events/payload.js';
import { frameRecord, statusState } from './frame-readers.js';

export const REVIEW_TOOL = 'platform_review_tool';

/** Исполнитель клиентских инструментов внутри сессии (окно Linnex Agent, вкладка редактора flow). */
export interface ClientToolsHandler {
    /**
     * Уходит в `metadata.device_name` хода: волну desktop-каталога local_* не подхватывает
     * другое устройство. `null` — клиент не desktop-исполнитель (browser-поверхность вроде
     * редактора flow): её волны в индекс устройств не попадают, и local_* этого хода
     * остаются доступны настоящему устройству.
     */
    deviceName: string | null;
    leaseScope?: () => string;
    workspaceRevision?: () => string;
    /** Имена client tools, которые клиент исполняет сам; уходят в `metadata.client_tools` хода. */
    clientToolNames?: readonly string[];
    execute(interrupt: ClientToolsInterruptWire, projectId: string | null, taskId?: string | null, leaseId?: string, signal?: AbortSignal): Promise<ClientToolResultItem[]>;
    cancel?(leaseId: string): Promise<void>;
}

export interface ClientToolsInterruptWire {
    kind: 'client_tools';
    question: string;
    calls: ClientToolCallSpec[];
    /**
     * Фаза волны из ``metadata.platform_client_tools`` (I7): awaiting_device — живая
     * проекция ждёт устройство; executing — устройство исполняет; recovering — ждём повторного подключения; closing — дедлайн
     * закрывает волну синтетикой. События фаз durable, tail видит смену без reload.
     */
    phase: 'awaiting_device' | 'executing' | 'recovering' | 'closing';
    device: string | null;
    /** ISO-дедлайн ожидания устройства из metadata парковки (UX-отсчёт, enforcement на сервере). */
    deadlineAt: string | null;
}

/** platform_interrupt.body.kind === 'client_tools' у parked Task после завершения стрима. */
export function clientToolsInterruptOf(task: Record<string, unknown> | null | undefined): ClientToolsInterruptWire | null {
    if (task === null || task === undefined) return null;
    const status = task.status;
    if (!isPlainRecord(status)) return null;
    if (statusState(status) !== 'TASK_STATE_INPUT_REQUIRED') return null;
    const message = frameRecord(status.message, 'status.message');
    const metadata = message === undefined ? undefined : frameRecord(message.metadata, 'status.message.metadata');
    const interrupt = metadata === undefined ? undefined : frameRecord(metadata.platform_interrupt, 'platform_interrupt');
    const body = interrupt === undefined ? undefined : frameRecord(interrupt.body, 'platform_interrupt.body');
    if (body === undefined || body.kind !== 'client_tools') return null;
    if (!Array.isArray(body.calls) || body.calls.length === 0) {
        throw new Error('flow-ui: client_tools interrupt requires non-empty calls');
    }
    const calls: ClientToolCallSpec[] = body.calls.map((raw: unknown, index: number) => {
        const spec = frameRecord(raw, `calls[${index}]`);
        if (spec === undefined || typeof spec.tool_call_id !== 'string' || spec.tool_call_id === ''
            || typeof spec.name !== 'string' || spec.name === ''
            || typeof spec.node_id !== 'string' || spec.node_id === '') {
            throw new Error('flow-ui: client_tools call spec requires tool_call_id, name and node_id');
        }
        const revision = spec.workspace_revision;
        if (revision != null && (typeof revision !== 'string' || !revision)) {
            throw new Error('flow-ui: invalid workspace revision');
        }
        const args = frameRecord(spec.arguments, `calls[${index}].arguments`);
        return {
            tool_call_id: spec.tool_call_id,
            name: spec.name,
            arguments: args === undefined ? {} : args,
            node_id: spec.node_id,
            ...(revision == null ? {} : { workspace_revision: revision }),
        };
    });
    const waveMeta = metadata === undefined ? undefined : frameRecord(metadata.platform_client_tools, 'platform_client_tools');
    const phaseRaw = waveMeta?.phase;
    const phase = phaseRaw === 'executing' || phaseRaw === 'recovering' || phaseRaw === 'closing' ? phaseRaw : 'awaiting_device';
    return {
        kind: 'client_tools',
        question: typeof body.question === 'string' ? body.question : '',
        calls,
        phase,
        device: typeof waveMeta?.device === 'string' && waveMeta.device !== '' ? waveMeta.device : null,
        deadlineAt: typeof waveMeta?.deadline_at === 'string' && waveMeta.deadline_at !== '' ? waveMeta.deadline_at : null,
    };
}
