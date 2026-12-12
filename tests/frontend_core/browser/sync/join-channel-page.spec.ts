/**
 * Страница входа в канал по invite-ссылке: preview рендерит канал и компанию,
 * join-кнопка вызывает op, отказ preview показывает unavailable-состояние.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, createAsyncOp, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import '../../../../apps/sync/ui/pages/sync-join-channel-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/join-channel-page.png';
const TOKEN = 'invitetoken123';

let joinCalls = 0;
let previewFails = false;
const navigations: Array<Record<string, unknown>> = [];

const invitePreviewOp = createAsyncOp({
    name: 'sync/channel_invite_preview',
    transport: 'ws',
    silent: true,
    wsTimeoutMs: 5000,
    restMirror: { method: 'GET', path: '/sync/api/v1/channel-invites/:link_token/preview' },
    request: async () => {
        if (previewFails) throw new WsTransportError('invite disabled', 'unavailable');
        return {
            channel_id: 'ch-invite',
            channel_name: 'Design partners',
            company_name: 'Acme Corp',
            already_member: false,
        };
    },
});

const inviteJoinOp = createAsyncOp({
    name: 'sync/channel_invite_join',
    transport: 'ws',
    silent: true,
    wsTimeoutMs: 5000,
    restMirror: { method: 'POST', path: '/sync/api/v1/channel-invites/:link_token/join' },
    request: async () => {
        joinCalls += 1;
        return { channel_id: 'ch-invite' };
    },
});

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function seedSync() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, sync: syncEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'sync' },
        { source: 'system' },
    );
}

function pageShadowText(selector: string): string {
    const host = document.querySelector(selector);
    return host?.shadowRoot?.textContent ?? '';
}

describe('join channel page', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        joinCalls = 0;
        previewFails = false;
        navigations.length = 0;
        setDefaultI18nNamespace('sync');
        bootstrapTestBus({ factories: [invitePreviewOp, inviteJoinOp] });
        getPlatformBus().subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, (event) => {
            if (event.payload && typeof event.payload === 'object') {
                navigations.push(event.payload as Record<string, unknown>);
            }
        });
        seedSync();
        getPlatformBus().dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, {}, { source: 'system' });
        await loadTokens();
        await setViewport({ width: 1400, height: 800 });
        document.body.style.margin = '0';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('preview рендерит канал и компанию, кнопка Join вызывает join op', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <sync-join-channel-page id="join" .linkToken=${TOKEN}></sync-join-channel-page>
            </div>
        `);
        await waitUntil(
            () => pageShadowText('#join').includes('Design partners')
                && pageShadowText('#join').includes('Acme Corp'),
            'preview rendered',
            { timeout: 4000 },
        );

        const host = document.querySelector('#join');
        const button = host?.shadowRoot?.querySelector('platform-button');
        if (!(button instanceof HTMLElement)) throw new Error('join button required');
        expect(button.textContent ?? '').to.contain('Join');
        button.click();
        await waitUntil(() => joinCalls === 1, 'join op invoked', { timeout: 2000 });
        await waitUntil(
            () => navigations.some(
                (n) => n.routeKey === 'channel'
                    && typeof n.params === 'object'
                    && (n.params as Record<string, unknown>).channelId === 'ch-invite',
            ),
            'SPA navigate to channel requested',
            { timeout: 2000 },
        );

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });

    it('отказ preview показывает unavailable-состояние без кнопки join', async () => {
        previewFails = true;
        await fixture<TestEl>(html`
            <sync-join-channel-page id="joinfail" .linkToken=${TOKEN}></sync-join-channel-page>
        `);
        await waitUntil(
            () => pageShadowText('#joinfail').includes('Link is invalid'),
            'unavailable rendered',
            { timeout: 4000 },
        );
        const button = document.querySelector('#joinfail')?.shadowRoot?.querySelector('platform-button');
        expect(button).to.equal(null);
    });
});
