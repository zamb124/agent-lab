/**
 * Заголовок приглашения в звонок того же кегля, что page-header.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, createAsyncOp, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/sync/ui/pages/sync-call-join-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/call-join-title.png';
const TITLE = 'Стендап';
const TOKEN = 'tok';

const callJoinInfoOp = createAsyncOp({
    name: 'sync/call_join_info',
    transport: 'http',
    silent: true,
    restMirror: { method: 'GET', path: '/sync/api/v1/calls/join/:link_token' },
    request: async () => ({
        link_token: TOKEN,
        channel_name: TITLE,
        creator_display_name: 'Анна Соколова',
        creator_avatar_url: '',
        company_id: '',
    }),
});

const callJoinAcceptOp = createAsyncOp({
    name: 'sync/call_join_accept',
    transport: 'http',
    silent: true,
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/join/:link_token' },
    request: async () => {
        throw new Error('call join accept is not part of this test');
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

function titleText(selector: string): string {
    const title = titleEl(selector);
    return title === null ? '' : title.textContent ?? '';
}

function titleEl(selector: string): HTMLElement | null {
    const host = document.querySelector(selector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) return null;
    const title = host.shadowRoot.querySelector('.title');
    return title instanceof HTMLElement ? title : null;
}

function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return { size: style.fontSize, weight: style.fontWeight, tracking: style.letterSpacing };
}

describe('call join title', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        bootstrapTestBus({ factories: [callJoinInfoOp, callJoinAcceptOp] });
        seedSync();
        getPlatformBus().dispatch(CoreEvents.AUTH_ASSUMED_ANONYMOUS, {}, { source: 'system' });
        await loadTokens();
        await setViewport({ width: 1400, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('приглашение в звонок стоит тем же заголовком, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island style="display:block;width:420px;height:220px;">
                    <page-header id="island" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <sync-call-join-page id="join" .linkToken=${TOKEN} style="width:420px;"></sync-call-join-page>
            </div>
        `);
        seedSync();
        await waitUntil(
            () => titleText('#island') === TITLE
                && titleText('#join') === TITLE
                && (document.querySelector('#join')?.shadowRoot?.textContent?.includes('Join as guest') ?? false)
                && (document.querySelector('#join')?.shadowRoot?.textContent?.includes('Анна Соколова') ?? false),
            'join card ready',
            { timeout: 4000 },
        );
        seedSync();

        const islandTitle = titleEl('#island');
        const joinTitle = titleEl('#join');
        if (islandTitle === null || joinTitle === null) throw new Error('titles required');
        const island = metrics(islandTitle);
        const join = metrics(joinTitle);
        expect(join.size).to.equal(island.size);
        expect(join.weight).to.equal(island.weight);
        expect(join.tracking).to.equal(island.tracking);

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
