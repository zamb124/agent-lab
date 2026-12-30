import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus, bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { prices, signIn } from '../helpers/company-prices.js';
import { type TestEl } from '../helpers/dom.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { flowsVoiceProvidersCatalogLoadOp } from '@platform/lib/events/resources/voice-providers-catalog.resource.js';
import { editorResource } from '../../../../apps/flows/ui/events/resources/editor.resource.js';
import { buildFlowPublishBody } from '../../../../apps/flows/ui/_helpers/flows-resolvers.js';
import '../../../../apps/flows/ui/components/editor/flows-flow-property-panel.js';

const original = platformWs.request;
const catalog = {
    stt_tts_provider_ids: ['inference', 'cloud_ru', 'mock'],
    stt_inference_models: ['asr-a', 'asr-b'],
    tts_inference_models: ['tts-a', 'tts-b'],
    cloud_ru_stt_models: ['cloud-asr'], cloud_ru_tts_models: ['cloud-tts'],
    tts_inference_voice_hints: [
        { api_model_id: 'tts-a', voice_ids: ['serena', 'ryan'] },
        { api_model_id: 'tts-b', voice_ids: ['dylan'] },
    ],
    response_format_ids: ['mp3', 'wav', 'pcm'], inference_tts_format_ids: ['wav', 'pcm'],
    speech_language_ids: ['en', 'ru'], vad_provider_ids: ['inference'],
    tts_sample_rate_ids: [16000, 24000],
    vad_sample_rate_ids: [8000, 16000],
};
function body() {
    return buildFlowPublishBody(editorResource.selectors.slice(getPlatformBus().getState()));
}

async function open(model = 'tts-a') {
    const bus = getPlatformBus();
    bus.dispatch('flows/editor/flow_loaded', {
        branchId: 'sales',
        flow: {
            flow_id: 'demo', name: 'Demo', version: 'v1', entry: 'main',
            nodes: { main: { node_type: 'llm_node', name: 'Main', llm: {provider: 'openrouter', model: 'vendor/text'} } }, edges: [],
            speech: { stt: { provider: 'inference', model: 'asr-a' },
                tts: { provider: 'inference', model, sample_rate: 24000, voice: 'serena', response_format: 'pcm' } },
            branches: { sales: { name: 'Sales', speech: { tts: { voice: 'ryan' } } } },
        },
    });
    const panel = await fixture<TestEl>(html`<flows-flow-property-panel flowid="demo" .branchId=${'sales'}></flows-flow-property-panel>`);
    const root = panel.shadowRoot!;
    await waitUntil(() => root.querySelectorAll('section h4').length === 6);
    const field = (section: number, option: string): TestEl => {
        const fields = root.querySelectorAll<TestEl>('section')[section]!.querySelectorAll<TestEl>('platform-field');
        const result = Array.from(fields).find(f => f.config?.values?.some((v: {value: string}) => v.value === option));
        if (!result) throw new Error('Missing option ' + option);
        return result;
    };
    const pick = async (target: TestEl, value: string) => {
        target.dispatchEvent(new CustomEvent('change', { detail: { value } }));
        await elementUpdated(panel);
    };
    return { panel, field, pick, root };
}

describe('Flow speech publication', () => {
    beforeEach(() => {
        resetPlatformState();
        platformWs.request = async opts => {
            expect(opts.type).to.equal('flows/voice_providers/catalog_requested');
            return catalog;
        };
        bootstrapTestBus({ factories: [editorResource, flowsVoiceProvidersCatalogLoadOp] });
    });
    afterEach(() => {
        platformWs.request = original;
        fixtureCleanup();
    });

    it('distinguishes inherited, own-key and company-paid voice profiles before selection', async () => {
        await bootstrapLocalizedTestBus('flows', { factories: [editorResource, flowsVoiceProvidersCatalogLoadOp] });
        signIn('Альфа');
        const quote = prices('Альфа', '0');
        quote.speech_sources.tts = 'cloud_ru';
        quote.rates.push({key: 'tts', state: 'external', amount: null, example_quantity: null, example_total: null});
        quote.provider_options.inference?.push({key: 'tts', state: 'free', amount: '0', example_quantity: 1000, example_total: '0'});
        platformWs.request = async request => request.type === 'frontend/billing/quotes_requested' ? quote : catalog;
        const {field, root, pick} = await open();
        const headers = () => Array.from(root.querySelectorAll('platform-price-chip[action="tts"]'),
            node => node.shadowRoot?.querySelector('button')?.dataset.mode);
        await waitUntil(() => headers().every(mode => mode === 'free'));
        const badge = (section: number, option: string) => field(section, 'cloud_ru').config.values
            .find((item: {value: string}) => item.value === option)?.badge?.label;
        expect(badge(1, 'cloud_ru')).to.equal('Платно');
        expect(badge(1, 'inference')).to.equal('Бесплатно');
        const tts = () => Array.from(root.querySelectorAll<TestEl>('section')[1]!.querySelectorAll<TestEl>('platform-field'))
            .filter(f => f.config?.values?.some((v: {value: string}) => v.value === 'cloud_ru'))[1]!;
        await pick(tts(), 'cloud_ru');
        await waitUntil(() => headers().every(mode => mode === 'external'));
        expect(headers()).to.deep.equal(['external', 'external']);
        await pick(tts(), 'inference');
        await waitUntil(() => headers().every(mode => mode === 'free'));
        expect(body()).to.have.nested.property('speech.tts.provider', 'inference');
    });

    it('changes ASR and synthesis independently and preserves explicit branch choices', async () => {
        const {field, pick} = await open();
        expect(field(1, 'pcm').config.values.map((v: {value: string}) => v.value)).to.deep.equal(['', 'wav', 'pcm']);
        await pick(field(1, 'asr-b'), 'asr-b');
        await pick(field(1, 'ryan'), 'ryan');
        await pick(field(1, 'tts-b'), 'tts-b');
        expect(body()).to.have.nested.property('speech.stt.model', 'asr-b');
        expect(body()).to.have.nested.property('speech.tts.model', 'tts-b');
        expect(body()).to.have.deep.nested.property('nodes.main.llm', {provider: 'openrouter', model: 'vendor/text'});
        expect(body()).not.to.have.nested.property('speech.tts.voice');
        expect(body()).to.have.nested.property('branches.sales.speech.tts.voice', 'ryan');
        await pick(field(2, 'tts-a'), 'tts-a');
        expect(body()).to.have.nested.property('branches.sales.speech.tts.model', 'tts-a');
        expect(body()).not.to.have.nested.property('branches.sales.speech.tts.voice');
        await pick(field(2, 'ryan'), 'ryan');
        expect(body()).to.have.nested.property('branches.sales.speech.tts.voice', 'ryan');
        await pick(field(1, 'dylan'), 'dylan');
        expect(body()).to.have.nested.property('branches.sales.speech.tts.voice', 'ryan');
    });

    it('removes incompatible parameters atomically on provider change', async () => {
        const {root, pick} = await open();
        const providers = Array.from(root.querySelectorAll<TestEl>('section')[1]!.querySelectorAll<TestEl>('platform-field'))
            .filter(f => f.config?.values?.some((v: {value: string}) => v.value === 'cloud_ru'));
        expect(providers).to.have.length(2);
        await pick(providers[1]!, 'cloud_ru');
        expect(body()).to.have.deep.nested.property('speech.tts', {provider: 'cloud_ru'});
        expect(body()).to.have.nested.property('speech.stt.model', 'asr-a');
    });

    it('shows the unavailable selection and permits an explicit reset without changing branches', async () => {
        const {root, pick, field, panel} = await open('removed');
        expect(root.querySelector('[role="alert"]')).to.exist;
        expect(field(1, 'removed').value).to.equal('removed');
        await pick(field(1, 'tts-b'), 'tts-b');
        const sections = root.querySelectorAll('section');
        expect(sections[1]!.querySelector('[role="alert"]')).not.to.exist;
        expect(sections[2]!.querySelector('[role="alert"]')).to.exist;
        expect(field(2, 'ryan').value).to.equal('ryan');
        await pick(field(2, 'dylan'), 'dylan');
        expect(root.querySelector('[role="alert"]')).not.to.exist;
        root.querySelectorAll('section')[1]!.querySelector<HTMLElement>('platform-button')!.click();
        await elementUpdated(panel);
        expect(body()).to.have.property('speech', null);
        expect(body()).to.have.deep.nested.property('nodes.main.llm', {provider: 'openrouter', model: 'vendor/text'});
        expect(body()).to.have.nested.property('branches.sales.speech.tts.voice', 'dylan');
    });

    it('switches branch providers, keeps a zero VAD threshold and restores inheritance', async () => {
        const {root, panel, field, pick} = await open();
        const originalSpeech = body()!.speech;
        const section = root.querySelectorAll('section')[2]!;
        const provider = (index: number) => Array.from(section.querySelectorAll<TestEl>('platform-field'))
            .filter(f => f.config?.values?.some((v: {value: string}) => v.value === 'cloud_ru'))[index]!;
        await pick(provider(0), 'cloud_ru');
        await pick(field(2, 'cloud-asr'), 'cloud-asr');
        await pick(provider(1), 'cloud_ru');
        await pick(field(2, 'cloud-tts'), 'cloud-tts');
        await pick(field(2, 'mp3'), 'mp3');
        await pick(field(2, '0.00'), '0.00');
        expect(body()).to.have.deep.nested.property('branches.sales.speech', {
            stt: {provider: 'cloud_ru', model: 'cloud-asr'},
            tts: {provider: 'cloud_ru', model: 'cloud-tts', response_format: 'mp3'},
            vad: {threshold: 0},
        });
        await pick(provider(1), 'inference');
        expect(body()).to.have.deep.nested.property('branches.sales.speech.tts', {provider: 'inference'});
        await pick(field(2, 'tts-b'), 'tts-b');
        await pick(field(2, 'dylan'), 'dylan');
        await pick(field(2, 'wav'), 'wav');
        expect(body()).to.have.deep.nested.property('branches.sales.speech.tts',
            {provider: 'inference', model: 'tts-b', voice: 'dylan', response_format: 'wav'});
        section.querySelector<HTMLElement>('platform-button')!.click();
        await elementUpdated(panel);
        expect(body()).not.to.have.nested.property('branches.sales.speech');
        expect(body()).to.have.deep.property('speech', originalSpeech);
    });
});
