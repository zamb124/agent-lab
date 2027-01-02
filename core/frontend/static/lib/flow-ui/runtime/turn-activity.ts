/**
 * Тосты хода агента для страниц без блока ``conversation``: пока Task стримит —
 * «агент работает» с активностью инструментов, после — ответ или ошибка.
 */

import type { FlowUIConversationSettings } from '../../events/wire/flows.gen.js';
import { conversationTurn } from './conversation.js';
import { flowUIText } from '../utils/text.js';

export interface TurnToast {
    id: string;
    kind: 'working' | 'response' | 'error';
    title: string;
    body: string;
    streaming: boolean;
    canCancel: boolean;
    dismissible: boolean;
}

export function deriveTurnToasts(
    store: { task: (id: string | null) => Record<string, unknown> | null | undefined; activeTaskId: string | null; resumingTaskId?: string | null },
    settings: FlowUIConversationSettings,
    locale: string,
    { allowCancel = false }: { allowCancel?: boolean } = {},
): readonly TurnToast[] {
    const task = store.task(store.activeTaskId);
    if (!task) return Object.freeze([]);
    const turn = conversationTurn(task, settings, locale, store.resumingTaskId);
    const toast = (kind: TurnToast['kind'], body: string): readonly TurnToast[] => Object.freeze([{
        id: `${kind}:${turn.taskId}`,
        kind,
        title: flowUIText(locale, 'turn_toast_' + kind),
        body,
        streaming: !turn.settled,
        canCancel: !turn.settled && allowCancel,
        dismissible: turn.settled,
    }]);
    if (!turn.settled) {
        const running = turn.activity.filter(item => item.kind !== 'error').map(item => item.label);
        return toast('working', running.slice(-3).join(' · '));
    }
    if (turn.error) return toast('error', turn.error);
    if (!turn.text) return Object.freeze([]);
    return toast('response', turn.text.length > 280 ? `${turn.text.slice(0, 280)}…` : turn.text);
}
