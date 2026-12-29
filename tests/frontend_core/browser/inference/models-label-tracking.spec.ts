/**
 * Подписи карточки модели и отступ острова реестра — общие токены.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import inferenceEn from '../../../../core/i18n/translations/en/inference.json' with { type: 'json' };
import {
    linnexLocalModelsResource,
    linnexLocalModelRetryOp,
    linnexLocalModelCancelOp,
} from '../../../../apps/frontend/ui/events/resources/inference.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '../../../../apps/frontend/ui/pages/api-keys/inference-models-page.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const UPDATED_AT = '2026-11-20T09:30:00.000Z';

const SHOT = '/tmp/inference-models-label-tracking.png';
const originalRequest = platformWs.request;

function seedInference() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, inference: inferenceEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'inference' },
        { source: 'system' },
    );
}

describe('inference models label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('inference');
        platformWs.request = async opts => {
            expect(opts.payload).to.deep.equal({});
            if (opts.type !== 'frontend/local_models/list_requested') throw new Error(`unexpected command ${opts.type}`);
            return { items: [{
                model_id: 'mdl_qwen',
                kind: 'embedding',
                hf_model_id: 'Qwen/Qwen3-Embedding-0.6B',
                api_model_id: 'qwen/qwen3-embedding-0.6b',
                status: 'ready',
                artifact_revision: 'release-1',
                generation: 'g1',
                routable: true,
                params: {},
                error: null,
                created_at: '2026-11-01T09:30:00.000Z',
                updated_at: UPDATED_AT,
            }] };
        };
        bootstrapTestBus({ factories: [linnexLocalModelsResource, linnexLocalModelRetryOp, linnexLocalModelCancelOp] });
        seedInference();
        await ensureTokensLoaded();
        await setViewport({ width: 1280, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = originalRequest;
        document.querySelectorAll('platform-confirm-modal').forEach(node => node.remove());
        fixtureCleanup();
    });

    it('keeps the public ID and submits the observed generation with the new revision', async () => {
        const list = platformWs.request;
        let sent: unknown;
        platformWs.request = async opts => {
            const data = await list({ ...opts, type: 'frontend/local_models/list_requested', payload: {} }) as { items: Record<string, unknown>[] };
            const live = { ...data.items[0], kind: 'rerank', hf_model_id: 'Qwen/Qwen3-Reranker-0.6B', api_model_id: 'search-ranker', params: { revision: 'v1' }, candidate_status: 'idle' };
            if (opts.type === 'frontend/local_models/create_requested') {
                sent = opts.payload;
                return { ...live, candidate_status: 'pending' };
            }
            return { items: [live] };
        };
        const page = await fixture<TestEl>(html`<linnex-local-models-page></linnex-local-models-page>`);
        const root = page.shadowRoot!;
        await waitUntil(() => !!root.querySelector('.status-ready'));
        root.querySelector<HTMLElement>('.model-header platform-button')!.click();
        await waitUntil(() => !!root.querySelector('.add-card'));
        const fields = root.querySelectorAll('.add-card platform-field');
        expect(fields).to.have.length(2);
        expect(fields[1]).to.have.property('value', 'v1');
        fields[0]!.dispatchEvent(new CustomEvent('change', { detail: { value: 'repo/new' } }));
        await waitUntil(() => Reflect.get(fields[1]!, 'value') === '');

        fields[1]!.dispatchEvent(new CustomEvent('change', { detail: { value: 'v2' } }));
        root.querySelector<HTMLElement>('.add-card platform-button')!.click();
        await waitUntil(() => !!sent);
        expect(sent).to.deep.equal({
            kind: 'rerank', hf_model_id: 'repo/new', api_model_id: 'search-ranker',
            expected_generation: 'g1', params: { revision: 'v2' },
        });
    });

    for (const width of [390, 1180]) {
        it(`binds chat limits to the current deployment and blocks invalid values at ${width}px`, async () => {
            await setViewport({ width, height: 1100 });
            const list = platformWs.request;
            let sent: unknown;
            const params = {
                filename: 'model.gguf', sha256: 'b'.repeat(64), revision: 'a'.repeat(40),
                size_bytes: 4096, context_length: 8192, max_tokens: 512, gpu_mib: 4096, host_mib: 3072,
            };
            platformWs.request = async opts => {
                const data = await list({ ...opts, type: 'frontend/local_models/list_requested', payload: {} }) as { items: Record<string, unknown>[] };
                const current = {
                    ...data.items[0], kind: 'chat', api_model_id: 'text', hf_model_id: 'org/model',
                    params, candidate_status: 'idle',
                };
                if (opts.type === 'frontend/local_models/create_requested') {
                    sent = opts.payload;
                    return { ...current, candidate_status: 'pending' };
                }
                return { items: [current] };
            };
            const page = await fixture<TestEl>(html`<linnex-local-models-page></linnex-local-models-page>`);
            const root = page.shadowRoot!;
            await waitUntil(() => !!root.querySelector('.status-ready'));
            root.querySelector<HTMLElement>('.model-header platform-button')!.click();
            await waitUntil(() => !!root.querySelector('.token-limits'));
            const area = root.querySelector<HTMLElement>('.token-limits')!;
            const limits = area.querySelectorAll('platform-field');
            const publish = root.querySelector<HTMLElement>('.add-card platform-button')!;
            const change = (index: number, value: number) => limits[index]!.dispatchEvent(new CustomEvent('change', { detail: { value } }));
            expect(limits[0]).to.have.property('value', 8192);
            expect(limits[1]).to.have.property('value', 512);
            expect(area.querySelector('output')!.textContent).to.contain('7,680');
            for (const [window, max] of [[0, 100], [4096, 4096], [4096, 0], [2048, 4096], [8192, 1.5]] as const) {
                change(0, window);
                change(1, max);
                await page.updateComplete;
                expect(publish.hasAttribute('disabled')).to.equal(true);
                publish.click();
                expect(sent).to.equal(undefined);
            }
            change(0, 131072);
            change(1, 8192);
            await waitUntil(() => !publish.hasAttribute('disabled'));
            expect(area.querySelector('output')!.textContent).to.contain('122,880');
            expect(area.scrollWidth).to.be.at.most(area.clientWidth + 1);
            const capacity = root.querySelector<HTMLElement>('.capacity')!;
            const setCapacity = (index: number, value: number) => capacity.querySelectorAll('platform-field')[index]!
                .dispatchEvent(new CustomEvent('change', { detail: { value } }));
            for (const slots of [2, 3]) {
                setCapacity(0, slots);
                await page.updateComplete;
                expect(publish.hasAttribute('disabled')).to.equal(true);
                setCapacity(1, 6200);
                setCapacity(2, 4100);
                await page.updateComplete;
                expect(publish.hasAttribute('disabled')).to.equal(false);
            }
            change(0, 65536);
            await page.updateComplete;
            expect(publish.hasAttribute('disabled')).to.equal(true);
            change(0, 131072);
            setCapacity(0, 2);
            await page.updateComplete;
            expect(publish.hasAttribute('disabled')).to.equal(true);
            setCapacity(1, 6200);
            setCapacity(2, 4100);
            await page.updateComplete;
            expect(publish.hasAttribute('disabled')).to.equal(false);
            expect(capacity.scrollWidth).to.be.at.most(capacity.clientWidth + 1);
            const form = root.querySelector<HTMLElement>('.add-card')!;
            expect(form.scrollWidth).to.be.at.most(form.clientWidth + 1);
            await Promise.all(form.getAnimations().map(animation => animation.finished));
            const box = form.getBoundingClientRect();
            await executeServerCommand('review-screenshot', {
                path: `/tmp/linnex-chat-limits-${width}.png`,
                x: box.x, y: box.y, width: box.width, height: box.height,
            });
            publish.click();
            await waitUntil(() => !!sent);
            expect(sent).to.deep.equal({
                kind: 'chat', api_model_id: 'text', hf_model_id: 'org/model', expected_generation: 'g1',
                params: { ...params, context_length: 131072, max_tokens: 8192, parallel_slots: 2, gpu_mib: 6200, host_mib: 4100 },
            });
        });
    }

    for (const action of ['restore', 'remove'] as const) {
        it('confirms the displayed model before ' + action + ' and sends exactly one command', async () => {
            const list = platformWs.request;
            const commands: unknown[] = [];
            platformWs.request = async opts => {
                const data = await list({ ...opts, type: 'frontend/local_models/list_requested', payload: {} }) as { items: Record<string, unknown>[] };
                const live = {
                    ...data.items[0], kind: 'rerank', api_model_id: 'rank-public', hf_model_id: 'repo/current',
                    candidate_status: 'idle', previous_source: 'repo/previous', previous_revision: 'abcdef1234567890',
                };
                if (opts.type === 'frontend/local_models/list_requested') return { items: [live] };
                commands.push([opts.type, opts.payload]);
                return action === 'restore' ? { ...live, candidate_status: 'pending' } : { model_id: 'mdl_qwen' };
            };
            const page = await fixture<TestEl>(html`<linnex-local-models-page></linnex-local-models-page>`);
            const root = page.shadowRoot!;
            await waitUntil(() => !!root.querySelector('.status-ready'));
            const selector = action === 'restore'
                ? '.model-header platform-button:last-child'
                : '.model-footer platform-button[icon="trash"]';
            for (const approve of [false, true]) {
                root.querySelector<HTMLElement>(selector)!.click();
                await waitUntil(() => !!document.querySelector('platform-confirm-modal[open]'));
                const dialog = document.querySelector('platform-confirm-modal[open]')!.shadowRoot!;
                expect(dialog.textContent).to.include(action === 'restore' ? 'repo/previous' : 'rank-public');
                if (action === 'restore') expect(dialog.textContent).to.include('abcdef123456');
                expect(commands).to.deep.equal([]);
                const button = approve ? (action === 'restore' ? '.btn-primary' : '.btn-danger') : '.btn-secondary';
                dialog.querySelector<HTMLElement>('.confirm-actions ' + button)!.click();
                await waitUntil(() => !document.querySelector('platform-confirm-modal[open]'));
            }
            await waitUntil(() => commands.length > 0);
            expect(commands).to.deep.equal(action === 'restore'
                ? [['frontend/local_models/create_requested', {
                    kind: 'rerank', api_model_id: 'rank-public', hf_model_id: 'repo/previous',
                    expected_generation: 'g1', rollback: true,
                }]]
                : [['frontend/local_models/remove_requested', { model_id: 'mdl_qwen' }]]);
        });
    }

    it('cancels only the displayed replacement on a narrow viewport', async () => {
        await setViewport({ width: 360, height: 780 });
        let sent: unknown;
        const list = platformWs.request;
        platformWs.request = async opts => {
            if (opts.type === 'frontend/local_models/cancel_requested') {
                sent = opts.payload;
                return {};
            }
            const data = await list(opts) as { items: Record<string, unknown>[] };
            if (!sent) Object.assign(data.items[0]!, {
                kind: 'tts', candidate_id: 'job1', candidate_status: 'warming', candidate_source: 'repo/next',
            });
            return data;
        };
        const page = await fixture<TestEl>(html`<linnex-local-models-page></linnex-local-models-page>`);
        const root = page.shadowRoot!;
        await waitUntil(() => !!root.querySelector('[role="status"] platform-button'));
        expect(document.documentElement.scrollWidth).to.be.at.most(360);
        root.querySelector<HTMLElement>('[role="status"] platform-button')!.click();
        await waitUntil(() => !root.querySelector('.status-warming'));
        expect(sent).to.deep.equal({ model_id: 'mdl_qwen', candidate_id: 'job1' });
        expect(root.querySelector('.status-ready')).to.exist;
    });

    it('retries the exact placement once and reads the new state through the same catalog', async () => {
        const calls: string[] = [];
        const list = platformWs.request;
        let retryPayload: unknown;
        platformWs.request = async opts => {
            calls.push(opts.type);
            if (opts.type === 'frontend/local_models/retry_requested') {
                retryPayload = opts.payload;
                return { model_id: 'mdl_qwen', status: 'pending' };
            }
            const data = await list(opts) as { items: Record<string, unknown>[] };
            if (!retryPayload) Object.assign(data.items[0]!, { status: 'failed', routable: false, error: 'memory_exhausted' });
            return data;
        };
        const page = await fixture<TestEl>(html`<linnex-local-models-page></linnex-local-models-page>`);
        await waitUntil(() => !!page.shadowRoot?.querySelector('.status-failed'));
        expect(page.shadowRoot!.querySelector('.error-text')?.textContent).to.equal(inferenceEn.models.memory_exhausted);
        page.shadowRoot!.querySelector<HTMLElement>('.model-footer platform-button[icon="refresh"]:not([hidden])')!.click();
        await waitUntil(() => !!page.shadowRoot?.querySelector('.status-ready'));
        expect(page.shadowRoot!.querySelector('.model-footer platform-button[icon="refresh"]')).to.equal(null);
        expect(page.shadowRoot!.querySelector('.error-text')).to.equal(null);
        expect(retryPayload).to.deep.equal({ model_id: 'mdl_qwen' });
        expect(calls).to.deep.equal([
            'frontend/local_models/list_requested', 'frontend/local_models/retry_requested',
            'frontend/local_models/list_requested',
        ]);
    });

    it('подписи модели и отступ острова стоят на общих токенах', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="track" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <span id="inset" style="display:none;padding:var(--island-page-inset);"></span>
                <platform-island padding="none" style="display:block;width:1080px;">
                    <linnex-local-models-page></linnex-local-models-page>
                </platform-island>
            </div>
        `);
        seedInference();
        await waitUntil(() => {
            const page = document.querySelector('linnex-local-models-page');
            if (!(page instanceof HTMLElement) || page.shadowRoot === null) return false;
            const header = page.shadowRoot.querySelector('page-header');
            const title = header instanceof HTMLElement ? header.shadowRoot?.textContent ?? '' : '';
            const text = page.shadowRoot.textContent ?? '';
            const updated = formatPlatformDateTime(UPDATED_AT, 'en');
            return title.includes(inferenceEn.models.title) && text.includes('Kind') && text.includes('qwen/qwen3-embedding-0.6b') && text.includes(updated);
        }, 'models ready', { timeout: 4000 });

        const track = document.querySelector('#track');
        const inset = document.querySelector('#inset');
        const page = document.querySelector('linnex-local-models-page');
        const label = page instanceof HTMLElement ? page.shadowRoot?.querySelector('.meta-label') : null;
        const body = page instanceof HTMLElement ? page.shadowRoot?.querySelector('.page-body') : null;
        if (!(track instanceof HTMLElement) || !(inset instanceof HTMLElement) || !(label instanceof HTMLElement) || !(body instanceof HTMLElement)) {
            throw new Error('models label required');
        }
        expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(track).letterSpacing);
        expect(getComputedStyle(body).paddingTop).to.equal(getComputedStyle(inset).paddingTop);

        const island = stage.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('models island required');
        const box = island.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
