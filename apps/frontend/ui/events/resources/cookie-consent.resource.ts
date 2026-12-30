/**
 * Согласие на cookie: slice выбора + POST в журнал.
 *
 * API:
 *   POST /frontend/api/public/cookie-consent
 */
import { createAsyncOp, createSlice } from '@platform/lib/events/index.js';
import { httpRequest } from '@platform/lib/events/http.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const DECISIONS = new Set(['accept_all', 'necessary_only', 'custom']);

export const cookieConsentRecordOp = createAsyncOp({
    name: 'frontend/cookie_consent_record',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/public/cookie-consent' },
    request: async ({ payload }) => {
        if (!isPlainRecord(payload)) {
            throw new Error('frontend/cookie_consent_record: payload required');
        }
        const decision = payload.decision;
        if (typeof decision !== 'string' || !DECISIONS.has(decision)) {
            throw new Error('frontend/cookie_consent_record: decision required');
        }
        const analyticsAllowed = payload.analytics_allowed;
        if (typeof analyticsAllowed !== 'boolean') {
            throw new Error('frontend/cookie_consent_record: analytics_allowed boolean required');
        }
        const consentTextVersion = payload.consent_text_version;
        if (typeof consentTextVersion !== 'string' || consentTextVersion === '') {
            throw new Error('frontend/cookie_consent_record: consent_text_version required');
        }
        const locale = payload.locale;
        if (locale !== 'ru' && locale !== 'en') {
            throw new Error('frontend/cookie_consent_record: locale must be ru or en');
        }
        const body: Record<string, string | boolean> = {
            decision,
            analytics_allowed: analyticsAllowed,
            consent_text_version: consentTextVersion,
            locale,
        };
        const supersedes = payload.supersedes_cookie_consent_id;
        if (typeof supersedes === 'string' && supersedes !== '') {
            body.supersedes_cookie_consent_id = supersedes;
        }
        return httpRequest({
            method: 'POST',
            url: '/frontend/api/public/cookie-consent',
            body,
            credentials: 'omit',
            referrerPolicy: 'no-referrer',
            redirect: 'error',
            signal: AbortSignal.timeout(10000),
        });
    },
});

export const cookieConsentSlice = createSlice({
    name: 'frontend/cookie_consent',
    extraInitial: {
        hydrated: false,
        settingsOpen: false,
        cookieConsentId: '',
        consentTextVersion: '',
        decision: '',
        analyticsAllowed: false,
        analyticsOffered: false,
        decidedAt: '',
        analyticsDraft: false,
    },
    extraEvents: {
        HYDRATED: 'hydrated',
        DECIDED: 'decided',
        SETTINGS_OPENED: 'settings_opened',
        SETTINGS_CLOSED: 'settings_closed',
        ANALYTICS_DRAFT_SET: 'analytics_draft_set',
    },
    actions: {
        hydrate: 'hydrated',
        decide: 'decided',
        openSettings: 'settings_opened',
        closeSettings: 'settings_closed',
        setAnalyticsDraft: 'analytics_draft_set',
    },
    extraReducer: (state, event, events) => {
        if (event.type === events.HYDRATED || event.type === events.DECIDED) {
            const payload = event.payload;
            if (event.type === events.HYDRATED && isPlainRecord(payload)
                && typeof payload.pendingWithdrawal === 'string' && payload.pendingWithdrawal) {
                return { ...state, hydrated: true, cookieConsentId: payload.pendingWithdrawal,
                    analyticsDraft: false, analyticsAllowed: false, decision: '' };
            }
            if (!isPlainRecord(payload) || typeof payload.cookieConsentId !== 'string' || !payload.cookieConsentId
                || typeof payload.consentTextVersion !== 'string' || !payload.consentTextVersion
                || typeof payload.decision !== 'string' || !DECISIONS.has(payload.decision)
                || typeof payload.analyticsAllowed !== 'boolean' || typeof payload.analyticsOffered !== 'boolean'
                || typeof payload.decidedAt !== 'string' || !payload.decidedAt
                || (payload.analyticsAllowed && (!payload.analyticsOffered || payload.decision === 'necessary_only'))) {
                if (event.type === events.HYDRATED) return { ...state, hydrated: true };
                throw new Error('cookieConsentSlice: invalid receipt');
            }
            return {
                ...state,
                hydrated: true,
                settingsOpen: event.type === events.HYDRATED && state.settingsOpen,
                cookieConsentId: payload.cookieConsentId,
                consentTextVersion: payload.consentTextVersion,
                decision: payload.decision,
                analyticsAllowed: payload.analyticsAllowed,
                analyticsOffered: payload.analyticsOffered,
                decidedAt: payload.decidedAt,
                analyticsDraft: payload.analyticsAllowed,
            };
        }
        if (event.type === events.SETTINGS_OPENED) {
            return {
                ...state,
                settingsOpen: true,
                analyticsDraft: state.analyticsAllowed,
            };
        }
        if (event.type === events.SETTINGS_CLOSED) {
            return { ...state, settingsOpen: false };
        }
        if (event.type === events.ANALYTICS_DRAFT_SET) {
            const payload = event.payload;
            const draft = isPlainRecord(payload) ? payload.value : undefined;
            if (typeof draft !== 'boolean') {
                throw new Error('cookieConsentSlice.setAnalyticsDraft: value boolean required');
            }
            return { ...state, analyticsDraft: draft };
        }
        return state;
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/cookie_consent_record': typeof cookieConsentRecordOp;
        'frontend/cookie_consent': typeof cookieConsentSlice;
    }
}
