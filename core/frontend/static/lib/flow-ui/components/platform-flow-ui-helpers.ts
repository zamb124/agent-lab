import type { LitElement } from 'lit';
import { isPlainRecord } from '../../events/payload.js';
import type { A2aFileSource } from '../../a2a/a2a-codec.js';
import type { FlowUiRecord, FlowUIStore } from '../runtime/flow-ui-store.js';
import type { HitlConversation } from '../runtime/hitl-transport.js';

export const EDITING_CAPABILITIES = Object.freeze({ cancel: false, files: false, voice: false });

export type FlowUiStatus = 'idle' | 'loading' | 'ready' | 'error' | 'unavailable';
export type HitlMode = 'takeover' | 'single_reply';

export interface FlowUiInteractionPolicy {
    mode?: string;
    conversation?: HitlConversation;
    can_send?: boolean;
}

/** The same host can replace its store when the conversation changes. */
export function observeFlowNetwork(host: { store: FlowUIStore }): () => void {
    const controller = new AbortController();
    const sync = () => host.store.setOffline(navigator.onLine === false);
    for (const event of ['offline', 'online', 'pageshow']) {
        window.addEventListener(event, sync, { signal: controller.signal });
    }
    sync();
    return () => controller.abort();
}

export function dismissOnOutsidePress(host: LitElement, open: () => boolean, close: () => void) {
    const outside = (event: Event) => { if (!event.composedPath().includes(host)) close(); };
    const stop = () => document.removeEventListener('pointerdown', outside, true);
    host.addController({
        hostUpdated() {
            if (open()) document.addEventListener('pointerdown', outside, true);
            else stop();
        },
        hostDisconnected() { stop(); close(); },
    });
}

export function presentText(value: unknown): string {
    return value === undefined || value === null ? '' : String(value);
}

export function flowRecord(value: unknown): FlowUiRecord | undefined {
    if (value === undefined || value === null) {
        return undefined;
    }
    if (!isPlainRecord(value)) {
        throw new Error('platform-flow-ui: object required');
    }
    return value;
}

export function fileSources(refs: readonly Record<string, unknown>[]): A2aFileSource[] {
    return refs.map((ref) => {
        const source: A2aFileSource = {};
        if ('url' in ref) source.url = ref.url;
        if ('content_type' in ref) source.content_type = ref.content_type;
        if ('original_name' in ref) source.original_name = ref.original_name;
        return source;
    });
}

/** Имя ассистента одинаково в рабочей области и в автономном виджете. */
export function resolveAssistantName(override: string | null, record: FlowUiRecord | null): string {
    const name = override?.trim();
    if (name) return name;
    const title = flowRecord(record?.look)?.assistant_title;
    if (typeof title === 'string' && title.trim()) return title.trim();
    const identity = flowRecord(record?.flow_identity)?.title;
    return typeof identity === 'string' ? identity.trim() : '';
}
