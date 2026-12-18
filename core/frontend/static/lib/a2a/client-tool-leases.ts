import { isPlainRecord } from '../events/payload.js';
import { storageGetJson, storageRemove, storageSetJson } from '../utils/platform-storage.js';
import { platformStorageKey } from '../utils/storage-keys.js';
import { CLAIM_TTL_SECONDS, type ClientToolLeasePayload } from './contract.gen.js';
import { createProtocolId } from './a2a-codec.js';

const LEASE_MS = CLAIM_TTL_SECONDS * 1000;
const key = platformStorageKey('frontend', 'companion.local_leases');
const active = new Set<string>();

interface Entry {
    scope: string;
    lease: ClientToolLeasePayload;
}

function entries(): Entry[] {
    const raw = storageGetJson(key);
    if (!Array.isArray(raw)) return [];
    const result: Entry[] = [];
    for (const item of raw) {
        if (!isPlainRecord(item) || typeof item.scope !== 'string' || !isPlainRecord(item.lease)) continue;
        const { task_id, device_name, lease_id } = item.lease;
        if (typeof task_id === 'string' && typeof device_name === 'string' && typeof lease_id === 'string') {
            result.push({ scope: item.scope, lease: { task_id, device_name, lease_id } });
        }
    }
    return result;
}

// Only the single-instance desktop shell opts in. Never persist credentials, tool arguments or results.
function rememberLease(scope: string, lease: ClientToolLeasePayload): void {
    storageSetJson(key, [...entries(), { scope, lease }]);
    active.add(lease.lease_id);
}

function finishLease(lease: ClientToolLeasePayload, settled: boolean): void {
    active.delete(lease.lease_id);
    if (!settled) return;
    const remaining = entries().filter(entry => entry.lease.lease_id !== lease.lease_id);
    if (remaining.length) storageSetJson(key, remaining);
    else storageRemove(key);
}

/** При CancelTask нативная команда останавливается сразу. Ранний release
 * позволил бы фоновому процессу снова забрать ещё не отменённую задачу. */
export class ClientToolTurn extends AbortController {
    private cancellation: Promise<void> | undefined;
    leaving = false;

    stopForCancellation() {
        let settled!: () => void;
        this.cancellation = new Promise<void>(resolve => { settled = resolve; });
        this.abort();
        return settled;
    }

    async releaseAfterCancellation(release: () => Promise<void>) {
        if (this.cancellation) await this.cancellation;
        await release();
    }
}

/** REST-зеркало Flows и восстановление незакрытых аренд одного профиля. */
export class ClientToolLeases {
    constructor(
        private readonly baseUrl: string,
        private readonly credentials: RequestCredentials,
        private readonly headers: () => Promise<Record<string, string>>,
        private readonly report: (error: unknown) => void,
    ) {}

    private async request(path: 'claim' | 'release', lease: ClientToolLeasePayload, headers: Record<string, string>, signal?: AbortSignal) {
        const base = this.baseUrl.replace(/\/+$/, '');
        const response = await fetch(`${base}/api/v1/client-tools/${path}`, {
            method: 'POST', credentials: this.credentials, signal: signal ?? null,
            headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...headers },
            keepalive: path === 'release',
            body: JSON.stringify(lease),
        });
        if (!response.ok) throw new Error(`client-tools/${path}: HTTP ${response.status}`);
        const body: unknown = await response.json();
        if (!isPlainRecord(body)) throw new Error('Invalid client tool lease response');
        return body;
    }

    private async release(lease: ClientToolLeasePayload, headers?: Record<string, string>) {
        try {
            const reply = await this.request('release', lease, headers ?? await this.headers());
            if (typeof reply.released !== 'boolean') throw new Error('Invalid client tool release response');
            finishLease(lease, true);
        } catch (error) {
            this.report(error);
            // Окно могло закрыться без ответа. Повторяем только release, под тем же профилем.
            finishLease(lease, false);
        }
    }

    async recover(scope: string, device: string) {
        for (const entry of entries()) {
            const { lease } = entry;
            if (entry.scope !== scope || lease.device_name !== device || active.has(lease.lease_id)) continue;
            active.add(lease.lease_id);
            await this.release(lease);
        }
    }

    async claim(taskId: string, device: string, scope: string | undefined, turn: ClientToolTurn) {
        const headers = await this.headers();
        if (turn.signal.aborted) return null;
        const lease = { task_id: taskId, device_name: device, lease_id: createProtocolId('lease') };
        if (scope) rememberLease(scope, lease);
        const requested = Date.now();
        const reply = await this.request('claim', lease, headers, turn.signal).catch((error: unknown) => {
            if (!turn.signal.aborted) this.report(error);
            return null;
        });
        if (reply?.granted !== true) {
            if (scope) finishLease(lease, reply?.granted === false);
            return null;
        }
        const release = () => turn.releaseAfterCancellation(() => this.release(lease, headers));
        const projectId = reply.project_id;
        if (turn.signal.aborted || Date.now() >= requested + LEASE_MS || (projectId !== null && (typeof projectId !== 'string' || !projectId.trim()))) {
            await release();
            return null;
        }

        // После передачи в IPC срок и продление контролирует ядро вместе с локальной операцией.
        let settled = false;
        const finish = (consumed: boolean) => {
            if (settled) return;
            settled = true;
            globalThis.removeEventListener?.('pagehide', leave);
            if (consumed) {
                if (scope) finishLease(lease, true);
            } else void release();
        };
        const leave = () => { turn.leaving = true; turn.abort(); finish(false); };
        globalThis.addEventListener?.('pagehide', leave, { once: true });
        return { payload: lease, projectId, finish };
    }
}
