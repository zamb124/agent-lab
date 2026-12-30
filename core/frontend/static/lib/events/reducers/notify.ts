/**
 * Слайс notify (toast-уведомления).
 *
 * Поля state.notify:
 *   toasts: Array<{ id, type, message, duration, ts }>
 */

import { supportDiagnostic } from '../../utils/support-diagnostic.js';
import { CoreEvents } from '../contract.js';
import type { PlatformEvent } from '../contract.js';
import { isPlainRecord, payloadFields } from '../payload.js';

export interface NotifyToast {
    id: string;
    type: string;
    message: string;
    i18n_key: string | null;
    i18n_vars: Record<string, unknown> | null;
    diagnostic?: string | null;
    duration: number;
    ts: number;
}

export interface NotifyState {
    toasts: NotifyToast[];
}

export const initialNotifyState: NotifyState = Object.freeze({
    toasts: [],
});

let _toastSeq = 0;
function _nextToastId() {
    _toastSeq += 1;
    return `toast_${_toastSeq.toString(36)}`;
}

function sameFeedback(a: NotifyToast, b: NotifyToast): boolean {
    if (a.diagnostic !== b.diagnostic || a.type !== b.type || a.message !== b.message || a.i18n_key !== b.i18n_key || a.duration !== b.duration) return false;
    const left = a.i18n_vars;
    const right = b.i18n_vars;
    if (left === right) return true;
    if (!left || !right) return false;
    const keys = Object.keys(left);
    return keys.length === Object.keys(right).length
        && keys.every(key => Object.hasOwn(right, key) && left[key] === right[key]);
}

export function notifyReducer(state: NotifyState = initialNotifyState, event: PlatformEvent): NotifyState {
    switch (event.type) {
        case CoreEvents.AUTH_LOGOUT_REQUESTED:
        case CoreEvents.AUTH_COMPANY_SWITCHED:
            return initialNotifyState;
        case CoreEvents.UI_TOAST_SHOW: {
            const p = payloadFields(event);
            const hasMessage = typeof p.message === 'string' && p.message.length > 0;
            const hasI18nKey = typeof p.i18n_key === 'string' && p.i18n_key.length > 0;
            if (!hasMessage && !hasI18nKey) return state;
            const vars = p.i18n_vars;
            if (vars != null && !isPlainRecord(vars)) {
                throw new Error(`${event.type}: i18n_vars must be an object`);
            }
            const id = typeof p.id === 'string' && p.id ? p.id : null;
            const toast = {
                id: id ?? _nextToastId(),
                type: typeof p.type === 'string' && p.type ? p.type : 'info',
                message: hasMessage ? (p.message as string) : '',
                i18n_key: hasI18nKey ? (p.i18n_key as string) : null,
                i18n_vars: vars == null ? null : vars,
                diagnostic: p.type === 'error' ? supportDiagnostic(p.diagnostic) : null,
                duration: typeof p.duration === 'number' ? p.duration : 3000,
                ts: event.meta.ts,
            };
            if (id) {
                const existing = state.toasts.find(item => item.id === id);
                if (existing) {
                    if (sameFeedback(existing, toast)) return state;
                    return { ...state, toasts: state.toasts.map(item => item === existing ? toast : item) };
                }
            } else if (state.toasts.some(item => sameFeedback(item, toast))) {
                return state;
            }

            return { ...state, toasts: [...state.toasts, toast] };
        }
        case CoreEvents.UI_TOAST_DISMISS: {
            const p = payloadFields(event);
            const id = p.id;
            if (typeof id !== 'string' || !id) return state;
            const next = state.toasts.filter((t) => t.id !== id);
            if (next.length === state.toasts.length) return state;
            return { ...state, toasts: next };
        }
        case CoreEvents.UI_TOAST_CLEAR:
            return state.toasts.length === 0 ? state : { ...state, toasts: [] };
        default:
            return state;
    }
}
