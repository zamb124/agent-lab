/**
 * Модалки tracing/logs flows — polling, пока Tempo/Loki ещё индексируют.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { collectFactories, registerFactory, getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { chatObservationUrl } from '@platform/lib/utils/chat-observability.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/flows/ui/pages/chat-page.js';
import { flowsResource } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import {
    tracesBySessionOp,
    tracesByTaskOp,
    tracesByTraceOp,
} from '../../../../apps/flows/ui/events/resources/traces.resource.js';
import {
    logsBySessionOp,
    logsByTraceOp,
    logsByRequestOp,
    logsBySpanOp,
    logsByUserOp,
} from '../../../../apps/flows/ui/events/resources/logs.resource.js';
import { flowsCodeAgentLogsOp } from '../../../../apps/flows/ui/events/resources/code-agent.resource.js';
import {
    FlowsTracingModal,
} from '../../../../apps/flows/ui/modals/flows-tracing-modal.js';
import {
    FlowsLogsModal,
} from '../../../../apps/flows/ui/modals/flows-logs-modal.js';
import {ensureTokensLoaded, q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';

const FACTORIES = [
    flowsResource,
    tracesBySessionOp,
    tracesByTaskOp,
    tracesByTraceOp,
    logsBySessionOp,
    logsByTraceOp,
    logsByRequestOp,
    logsBySpanOp,
    logsByUserOp,
    flowsCodeAgentLogsOp,
];

const SVG_RESPONSE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"></svg>';

function svgResponse() {
    return new Response(SVG_RESPONSE, {
        status: 200,
        headers: { 'content-type': 'image/svg+xml' },
    });
}

function bootstrap() {
    for (const factory of FACTORIES) {
        registerFactory(factory);
    }
    const collected = collectFactories(FACTORIES);
    bootstrapTestBus({ slices: collected.slices, effects: collected.effects });
}

function traceRoot() {
    return {
        span_id: 'span_1',
        trace_id: 'trace_1',
        operation_name: 'root',
        kind: 'SPAN_KIND_SERVER',
        start_time: '2026-05-15T10:00:00.000Z',
        end_time: '2026-05-15T10:00:00.010Z',
        duration_ms: 10,
        status: 'UNSET',
        service_name: 'flows',
        attributes: {},
        events: [],
        children: [],
    };
}

function cleanupPortaledModals() {
    for (const el of qsa(document!, 'flows-tracing-modal, flows-logs-modal')) {
        el.remove();
    }
}

describe('flows observability modals polling', () => {
    let originalFetch: typeof window.fetch;
    let originalWsRequest: typeof platformWs.request;
    let originalTraceInterval: number;
    let originalTraceMax: number;
    let originalLogsInterval: number;
    let originalLogsMax: number;

    beforeEach(() => {
        originalFetch = window.fetch;
        originalWsRequest = platformWs.request;
        originalTraceInterval = FlowsTracingModal.pollIntervalMs;
        originalTraceMax = FlowsTracingModal.pollMaxAttempts;
        originalLogsInterval = FlowsLogsModal.pollIntervalMs;
        originalLogsMax = FlowsLogsModal.pollMaxAttempts;
        resetPlatformState();
        bootstrap();
        window.fetch = async () => svgResponse();
        FlowsTracingModal.pollIntervalMs = 10;
        FlowsTracingModal.pollMaxAttempts = 4;
        FlowsLogsModal.pollIntervalMs = 10;
        FlowsLogsModal.pollMaxAttempts = 4;
    });

    afterEach(() => {
        window.fetch = originalFetch;
        platformWs.request = originalWsRequest;
        FlowsTracingModal.pollIntervalMs = originalTraceInterval;
        FlowsTracingModal.pollMaxAttempts = originalTraceMax;
        FlowsLogsModal.pollIntervalMs = originalLogsInterval;
        FlowsLogsModal.pollMaxAttempts = originalLogsMax;
        cleanupPortaledModals();
        fixtureCleanup();
    });

    async function openChatLink(kind: 'tracing' | 'logs', taskId: string, allowed = true) {
        const url = new URL(chatObservationUrl('https://team.example.test', 'lara', 'dev/2', { kind, taskId, contextId: 'c1' }));
        expect(url.pathname).to.equal('/flows/lara/branch/dev%2F2/session/lara%3Ac1');
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'u1', name: 'User', company_id: 'team' } });
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
            routeKey: 'flow_chat_branch_session', params: { flowId: 'lara', branchId: 'dev/2', sessionId: 'lara:c1' },
            pathname: url.pathname, search: url.search + '&view=chat',
        });
        window.fetch = async (input, init) => {
            const path = new URL(input instanceof Request ? input.url : String(input), location.origin).pathname;
            if (path.endsWith('/interface')) return Response.json({
                flow_id: 'lara', branch_id: 'dev/2', flow_identity: { title: 'Lara', image_url: null }, look: null,
                viewer: { can_interact: true, can_share: false, auth_mode: 'platform' },
                capabilities: { cancel: false, voice: false, files: false },
                document: { start_page_id: 'chat', pages: [{ page_id: 'chat', title: 'Chat', blocks: [
                    { type: 'conversation', block_id: 'conversation', settings: { show_trace_actions: allowed } },
                ] }] },
            });
            if (path.endsWith('/sessions/workspace')) return Response.json({
                projects: [], active_project_id: null, sessions: { items: [], offset: 0, limit: 30, total: 0 },
            });
            if (init?.method === 'POST') return Response.json({ result: { tasks: ['t1', 'latest'].map(id => ({
                id, contextId: 'c1', status: { state: 'TASK_STATE_COMPLETED' },
                history: [{ role: 'ROLE_USER', taskId: id, parts: [{ text: 'Question' }] }],
                artifacts: [{ artifactId: 'response', name: 'response', parts: [{ text: 'Answer' }] }],
            })) } });
            return svgResponse();
        };
        const navigations: unknown[] = [];
        bus.subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, event => navigations.push(event.payload));
        await fixture(html`<div>
            <platform-modal-stack></platform-modal-stack>
            <flows-chat-page flow-id="lara" branch-id="dev/2" session-id="lara:c1"></flows-chat-page>
        </div>`);
        await waitUntil(() => navigations.length > 0, 'consume the diagnostic link after chat history loads');
        expect(navigations).to.deep.equal([{
            routeKey: 'flow_chat_branch_session', params: { flowId: 'lara', branchId: 'dev/2', sessionId: 'lara:c1' },
            search: '?view=chat', replace: true,
        }]);
    }

    for (const kind of ['tracing', 'logs'] as const) {
        it(`desktop link opens the ${kind} modal for the selected earlier response`, async () => {
            const requests: string[] = [];
            platformWs.request = async opts => {
                requests.push(opts.type);
                if (opts.type === 'flows/traces/by_session_requested') {
                    return { session_id: 'lara:c1', spans: [{ ...traceRoot(), task_id: 'latest', trace_id: 'other' }] };
                }
                if (opts.type === 'flows/traces/by_task_requested') {
                    return { task_id: 't1', spans: [{ ...traceRoot(), task_id: 't1' }] };
                }
                if (opts.type === 'flows/logs/by_trace_requested') {
                    return { trace_id: 'trace_1', count: 1, entries: [{
                        timestamp: '2026-05-15T10:00:00.000Z', level: 'info', service: 'flows', message: 'selected reply', raw: {},
                    }] };
                }
                return { items: [], count: 0 };
            };
            await openChatLink(kind, 't1');
            const selector = `flows-${kind}-modal`;
            await waitUntil(() => document.querySelector(selector), selector);
            const modal = qs<FlowsTracingModal | FlowsLogsModal>(document, selector);
            expect(modal.sessionId).to.equal('lara:c1');
            expect(modal.taskId).to.equal('t1');
            await waitUntil(() => modal.shadowRoot?.querySelector(kind === 'logs' ? 'platform-log-viewer' : 'platform-trace-viewer'),
                'data for the selected response');
            expect(requests).to.include('flows/traces/by_task_requested');
            if (modal instanceof FlowsLogsModal) {
                expect(requests).to.include('flows/logs/by_trace_requested');
                expect(requests).not.to.include('flows/logs/by_session_requested');
                expect(modal._effectiveTraceId()).to.equal('trace_1');
            }
        });
    }

    for (const allowed of [true, false]) {
        it(`rejects a link for ${allowed ? 'a task outside the chat' : 'a viewer without diagnostics'}`, async () => {
            const warnings: unknown[] = [];
            getPlatformBus().subscribeType(CoreEvents.UI_TOAST_SHOW, event => warnings.push(event.payload));
            await openChatLink('logs', allowed ? 'other-chat' : 't1', allowed);
            expect(warnings).to.have.length(1);
            expect(document.querySelector('flows-logs-modal')).to.equal(null);
        });
    }

    it('tracing modal keeps loading and retries until spans appear', async () => {
        let sessionCalls = 0;
        platformWs.request = async (opts) => {
            if (!opts || typeof opts.type !== 'string') {
                throw new Error('observability ws stub: opts.type required');
            }
            if (opts.type === 'flows/traces/by_session_requested') {
                sessionCalls += 1;
                return sessionCalls < 2 ? { spans: [] } : { spans: [traceRoot()] };
            }
            throw new Error(`unexpected ws: ${opts.type}`);
        };

        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'flows.tracing',
            props: { sessionId: 'session_1' },
        });
        await elementUpdated(stack);
        const modal = qs(document!, 'flows-tracing-modal');
        await waitUntil(() => modal?.shadowRoot?.querySelector('.tracing-loading'), 'tracing loading state');
        await waitUntil(
            () => q(shadow(modal), 'platform-trace-viewer'),
            'trace viewer after polling',
            { timeout: 1000 },
        );

        expect(sessionCalls).to.be.at.least(2);
        expect(q(shadow(modal), '.tracing-empty')).to.equal(null);
    });

    it('logs modal keeps loading and retries until session log entries appear', async () => {
        await ensureTokensLoaded();
        let logsCalls = 0;
        platformWs.request = async (opts) => {
            if (!opts || typeof opts.type !== 'string') {
                throw new Error('observability ws stub: opts.type required');
            }
            if (opts.type === 'flows/logs/by_session_requested') {
                logsCalls += 1;
                return logsCalls < 2
                    ? { entries: [], count: 0 }
                    : {
                        entries: [{
                            timestamp: '2026-05-15T10:00:00.000Z',
                            level: 'info',
                            service: 'flows',
                            message: 'indexed log line',
                            raw: { message: 'indexed log line' },
                        }],
                        count: 1,
                    };
            }
            if (opts.type === 'flows/traces/by_session_requested') {
                return { spans: [] };
            }
            throw new Error(`unexpected ws: ${opts.type}`);
        };

        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'flows.logs',
            props: { sessionId: 'session_1' },
        });
        await elementUpdated(stack);
        const modal = qs(document!, 'flows-logs-modal');
        await waitUntil(() => modal?.shadowRoot?.querySelector('.logs-loading'), 'logs loading state');
        await waitUntil(() => {
            const viewer = q(shadow(modal), 'platform-log-viewer');
            return viewer?.shadowRoot?.textContent.includes('indexed log line');
        }, 'log viewer after polling', { timeout: 1000 });

        expect(logsCalls).to.be.at.least(2);
        const viewer = shadow(qs(shadow(modal), 'platform-log-viewer'));
        const list = qs(viewer, '.log-list');
        list.style.width = '280px';
        const copy = qs(viewer, '.log-copy-btn');
        const rect = copy.getBoundingClientRect();
        expect(copy.offsetWidth).to.equal(copy.offsetHeight);
        expect(copy.offsetWidth).to.equal(matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 24);
        expect(getComputedStyle(copy).borderRadius).to.equal('9999px');
        expect(list.scrollWidth).to.equal(list.clientWidth);
        expect(rect.right).to.be.at.most(list.getBoundingClientRect().right);
    });
});
