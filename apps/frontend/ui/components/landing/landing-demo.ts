import { readInstantMilliseconds } from '@platform/lib/utils/instant.js';
import { html, nothing } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { resolveVoiceHttpOriginFromFlowsBaseUrl } from '@platform/lib/voice/voice-http-origin.js';
import '@platform/lib/flow-ui/shell/drawer.js';
import { trackPublicGoal } from '../../_helpers/public-analytics.js';

type DemoCard = Record<string, unknown> & {
    flow_id: string;
    branch_id: string;
    embed_id: string;
};

function isDemoCard(value: unknown): value is DemoCard {
    return isPlainRecord(value) && ['flow_id', 'branch_id', 'embed_id'].every(
        key => typeof value[key] === 'string' && value[key] !== '',
    );
}

export function demoCards(result: unknown, locale: string): DemoCard[] {
    if (result == null) return [];
    if (!isPlainRecord(result) || !Array.isArray(result.items) || !result.items.every(isDemoCard)) {
        throw new Error('Invalid landing demo catalog');
    }
    return result.items.filter(card => card.interface_locale === 'auto' || card.interface_locale === locale);
}

/** Страницы выбирают карточку. Сессия и окно принадлежат выбранному embed. */
export class LandingDemo {
    readonly catalog;
    private readonly session;
    private readonly locale;
    private selected: DemoCard | null = null;
    private opened = false;
    private access: { embedId: string; token: string; expiresAt: number } | null = null;
    private issuing: { embedId: string; request: Promise<{ Authorization: string }> } | null = null;

    constructor(private readonly host: PlatformElement) {
        this.catalog = host.useOp('frontend/landing_agents_load');
        this.session = host.useOp('frontend/landing_demo_session');
        this.locale = host.select(state => state.i18n.locale);
    }

    get items() {
        return demoCards(this.catalog.lastResult, this.locale.value).map((card): DemoCard => card.flow_id === 'support_demo' ? {
            ...card,
            name: this.host.t('digital_workers.support_title', {}, 'landing'),
            greeting_message: this.host.t('digital_workers.support_text', {}, 'landing'),
        } : card);
    }

    async openFlow(flowId: string) {
        if (this.catalog.busy) return;
        const result = this.selected?.flow_id === flowId ? this.selected : null;
        const card = result ?? demoCards(await this.catalog.run(null), this.locale.value)
            .find(item => item.flow_id === flowId);
        if (!this.host.isConnected) return;
        if (!card) {
            this.host.toast('digital_workers.load_error', { namespace: 'landing', type: 'error' });
            return;
        }
        this.open(card);
    }

    open(card: DemoCard) {
        if (card.embed_id !== this.selected?.embed_id) this.access = null;
        this.selected = card;
        this.opened = true;
        this.host.requestUpdate();
        trackPublicGoal('demo_start');
    }

    private async headers(embedId: string) {
        // Загрузка интерфейса, сообщения и голос принадлежат одному гостю.
        if (this.access?.embedId === embedId && this.access.expiresAt > Date.now() + 15_000) {
            return { Authorization: `Bearer ${this.access.token}` };
        }
        if (this.issuing?.embedId === embedId) return this.issuing.request;
        const request = this.issueHeaders(embedId);
        this.issuing = { embedId, request };
        try {
            return await request;
        } finally {
            if (this.issuing?.request === request) this.issuing = null;
        }
    }

    private async issueHeaders(embedId: string) {
        const result = await this.session.run({ embed_id: embedId, expires_in_seconds: 900 });
        const expiresAt = isPlainRecord(result) ? readInstantMilliseconds(result.expires_at) : null;
        if (!isPlainRecord(result) || typeof result.token !== 'string' || !result.token || expiresAt === null) {
            this.host.toast('digital_workers.session_error_generic', { namespace: 'landing', type: 'error' });
            throw new Error('Landing demo session unavailable');
        }
        if (this.selected?.embed_id === embedId) {
            this.access = { embedId, token: result.token, expiresAt };
        }
        return { Authorization: `Bearer ${result.token}` };
    }

    render() {
        const card = this.selected;
        if (!card) return nothing;
        const baseUrl = new URL('/flows', window.location.origin).href;
        const config = {
            embedId: card.embed_id,
            flowId: card.flow_id,
            branchId: card.branch_id,
            baseUrl,
            companyId: 'system',
            voiceBaseUrl: resolveVoiceHttpOriginFromFlowsBaseUrl(baseUrl),
            profile: 'embed_public',
            theme: card.theme,
            locale: card.interface_locale === 'auto' ? this.locale.value : card.interface_locale,
            showLauncher: true,
            credentials: 'omit',
            toggleEventName: 'landing-demo-flow-ui-toggle',
            getRequestHeaders: () => this.headers(card.embed_id),
        };
        return keyed(card.embed_id, html`
            <flow-ui-drawer .open=${this.opened} .config=${config}
                @flow-ui-drawer-open-changed=${(event: CustomEvent<{ open: boolean }>) => {
                    this.opened = event.detail.open;
                    this.host.requestUpdate();
                }}>
            </flow-ui-drawer>
        `);
    }
}
