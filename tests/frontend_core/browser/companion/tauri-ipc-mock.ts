/**
 * Управляемый double границы `window.__TAURI__` для компонентных тестов companion-shell.
 *
 * Это не мок внутреннего компонента: граница Tauri IPC в production — Rust-процесс ОС,
 * которого в браузерном тесте нет по определению. Мок generic: список команд не
 * дублируется — любая незапрограммированная команда бросает, поэтому рассинхрона
 * с контрактом не бывает; поведение команд проверяют L3/L4 слои против ядра.
 */

export interface IpcCall {
    command: string;
    args: Record<string, unknown>;
}

type Handler = (args: Record<string, unknown>) => unknown;

export class TauriIpcMock {
    readonly calls: IpcCall[] = [];
    private readonly _handlers = new Map<string, Handler>();
    private readonly _listeners = new Map<string, Set<(event: { payload: unknown }) => void>>();
    private readonly _invoke: (cmd: string, args?: Record<string, unknown>) => Promise<unknown>;
    private readonly _listen: (event: string, handler: (event: { payload: unknown }) => void) => Promise<() => void>;

    constructor() {
        this._invoke = async (cmd, args = {}) => {
            this.calls.push({ command: cmd, args });
            const handler = this._handlers.get(cmd);
            if (handler === undefined) throw new Error(`tauri mock: no response programmed for ${cmd}`);
            const value = handler(args);
            if (value instanceof Error) throw value;
            // Типизированный IPC-конверт Rust (`{kind, message}`) — rejection invoke как есть,
            // не Error: production сериализует IpcError через границу именно объектом.
            if (value !== null && typeof value === 'object' && 'kind' in value) throw value;
            return value;
        };
        this._listen = async (event, handler) => {
            const handlers = this._listeners.get(event) ?? new Set();
            handlers.add(handler);
            this._listeners.set(event, handlers);
            return () => handlers.delete(handler);
        };
    }

    install(): void {
        window.__TAURI__ = {
            core: { invoke: this._invoke as never },
            event: { listen: this._listen as never },
        };
    }

    uninstall(): void {
        delete window.__TAURI__;
    }

    /** Ответ команды; `new Error(...)` или `{kind, message}` — отказ IPC, как error-ветка Rust. */
    respond(command: string, value: unknown): void {
        this._handlers.set(command, () => value);
    }

    respondWith(command: string, handler: Handler): void {
        this._handlers.set(command, handler);
    }

    emit(event: string, payload: unknown): void {
        for (const handler of this._listeners.get(event) ?? []) handler({ payload });
    }

    callsTo(command: string): IpcCall[] {
        return this.calls.filter((call) => call.command === command);
    }
}

export function credentialsFixture(host = 'http://platform.test') {
    return {
        host,
        account: {
            api_key: 'test-api-key',
            company_id: 'company-test',
            company_name: 'Test Company',
            company_subdomain: null,
            user_id: 'user-test',
            user_name: 'Test User',
        },
    };
}

export function agentFixture(flowId: string, name: string, description: string | null = null) {
    return {
        flow_id: flowId,
        name,
        description,
        store_card_image_url: null,
        hidden: false,
    };
}
