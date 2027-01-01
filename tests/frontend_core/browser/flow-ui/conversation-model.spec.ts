import { renderFlowVoicePrice } from '@platform/lib/components/platform-price-chip.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { signIn, voicePrices } from '../helpers/company-prices.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { emulateMedia, executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import type { FlowUIConversation } from '@platform/lib/flow-ui/components/flow-ui-conversation.js';
import { FlowUIClient } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';

describe('Модель и контекст в общем чате', function () {
    this.timeout(15000);
    beforeEach(async () => { await ensureTokensLoaded(); });
    const request = platformWs.request;
    afterEach(() => {
        fixtureCleanup();
        platformWs.request = request;
    });

    it('pairs voice with the active branch and omits the price on shared and embedded surfaces', async () => {
        await bootstrapLocalizedTestBus('billing', {});
        signIn('Альфа');
        platformWs.request = async () => voicePrices('Альфа');
        const { ui, root, host, store } = await chat();
        host.flowId = 'chat';
        host.baseUrl = '/flows';
        host.voiceBaseUrl = '/voice';
        host.companyId = 'Альфа';
        host.renderVoicePrice = renderFlowVoicePrice;
        const free = { provider: 'linnex_llm', model: 'free' };
        const own = { provider: 'custom:team', model: 'original' };
        host.modelOptions = [{ selection: free, label: 'Linnex' }, { selection: own, label: 'Team' }];
        host.selectLlm(free);
        const selector = 'platform-price-chip[action=voice]';
        const voice = () => shadow(qs(ui, selector));
        const mode = () => qs(voice(), 'button').dataset.mode;
        const model = () => qs(shadow(qs(ui, 'flow-ui-model-picker')), '.trigger').dataset.route;
        const show = async (auth: string, stt: string) => {
            store.setInterface({
                ...store.interface!, capabilities: { voice: true, model_selection: true }, viewer: { auth_mode: auth, can_interact: true },
                voice_providers: { stt },
            });
            root.requestUpdate();
            await elementUpdated(root);
        };
        await show('platform', 'inference');
        expect(qs(ui, selector).previousElementSibling).to.equal(qs(ui, '.composer-voice-session'));
        await waitUntil(() => mode() === 'free');
        await show('platform', 'cloud_ru');
        await waitUntil(() => mode() === 'paid');
        const rates = () => [...voice().querySelectorAll('[data-rate] b')].map(line => line.textContent);
        const before = rates();
        expect(before).to.have.lengthOf(3);
        expect(model()).to.equal('free');
        const trigger = qs(shadow(qs(ui, 'flow-ui-model-picker')), '.trigger');
        const send = qs(ui, '.composer .send');
        const rect = send.getBoundingClientRect();
        const picker = trigger.getBoundingClientRect();
        expect(rect.width).to.equal(rect.height);
        expect(rect.height).to.equal(picker.height);
        expect(rect.top).to.be.closeTo(picker.top, 0.5);
        expect(getComputedStyle(send).borderRadius).to.equal(getComputedStyle(trigger).borderRadius);
        host.selectLlm(own);
        root.requestUpdate();
        await elementUpdated(root);
        await waitUntil(() => model() === 'byok');
        expect(mode()).to.equal('paid');
        expect(rates()).to.deep.equal(before);
        host.selectLlm(null);
        await show('share', 'inference');
        expect(ui.querySelector(selector)).to.equal(null);
        host.embedId = 'embed';
        await show('platform', 'cloud_ru');
        expect(ui.querySelector(selector)).to.equal(null);
    });

    async function chat(picker = true) {
        const host = new PlatformFlowUI();
        host.locale = 'ru';
        host.modelPicker = picker;
        const { store } = host;
        const client = new FlowUIClient({ baseUrl: '/flows', flowId: 'chat', store });
        host.client = client;
        store.setInterface({
            flow_id: 'chat', branch_id: 'default', look: null,
            viewer: { can_edit_flow: false, can_interact: true, can_share: false, auth_mode: 'platform' },
            capabilities: { cancel: true, files: true, voice: false, model_selection: picker },
            document: { start_page_id: 'main', pages: [{ page_id: 'main', title: 'Чат', blocks: [] }] },
        });
        store.resetContext('chat');
        const root = await fixture<FlowUIConversation>(html`
            <flow-ui-conversation style="display:flex;width:320px;height:520px;container-type:inline-size"
                .host=${host}></flow-ui-conversation>
        `);
        const ui = shadow(root);
        const live = () => ui.querySelector('.chat-model[data-live] .model-name')?.textContent;
        const update = async (result: Record<string, unknown>) => {
            client.applyFrame({ result });
            await elementUpdated(root);
        };
        const start = () => update({ task: {
            id: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_WORKING' },
            history: [{ role: 'ROLE_USER', taskId: 'turn', parts: [{ text: 'Привет' }] }], artifacts: [],
        } });
        const chunk = (id: string, name: string, metadata?: Record<string, string>) => update({ artifactUpdate: {
            taskId: 'turn', contextId: 'chat', append: true,
            artifact: { artifactId: id, name, metadata, parts: [{ text: 'Текст' }] },
        } });
        const done = () => update({ statusUpdate: {
            taskId: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
        } });
        const compaction = (data: Record<string, unknown>, artifactId = 'summary') => update({ artifactUpdate: {
            taskId: 'turn', contextId: 'chat', append: false, lastChunk: !data.running,
            artifact: { artifactId, name: 'context_compaction', parts: [{ data }] },
        } });
        return { ui, root, host, store, live, start, chunk, done, update, compaction };
    }

    for (const [width, height, theme] of [[840, 640, 'dark'], [390, 740, 'light']] as const) {
        it(`не повторяет имя основного агента и сохраняет модель и действия, ${width}px`, async () => {
            const page = document.documentElement;
            const previous = page.dataset.theme;
            try {
                await setViewport({ width: width + 16, height: height + 16 });
                page.dataset.theme = theme;
                const { host, root, ui, update } = await chat(false);
                host.assistantTitle = 'Lara';
                root.style.width = `${width}px`;
                root.style.height = `${height}px`;
                root.style.background = 'var(--flow-ui-page-background)';
                root.style.fontFamily = 'var(--font-sans)';
                for (const [id, question, answer] of [
                    ['first', 'Что изменилось в проекте?', 'Вчера команда обновила план запуска и согласовала бюджет.'],
                    ['second', 'Когда запуск?', 'Запуск запланирован на **15 апреля**.'],
                ] as const) {
                    await update({ task: {
                        id, contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
                        history: [{ role: 'ROLE_USER', taskId: id, parts: [{ text: question }] }],
                        artifacts: [
                            { artifactId: 'tool', name: 'tool_result:search',
                                parts: [{ data: { tool: 'search', tool_call_id: 'search', result: 'План запуска' } }] },
                            { artifactId: 'read', name: 'tool_result:read',
                                parts: [{ data: { tool: 'read_file', tool_call_id: 'read', result: '15 апреля' } }] },
                            { artifactId: 'answer', name: 'response', parts: [{ text: answer }],
                                metadata: { provider: 'openai', model: id === 'first' ? 'gpt-mini' : 'gpt-pro',
                                    author: { flow_id: 'chat', kind: 'agent', name: '' } } },
                        ],
                    } });
                }
                await executeServerCommand('review-screenshot', {
                    path: `artifacts/review/chat-agent-${theme}.png`, x: 8, y: 8, width, height,
                });
                const feed = qs(ui, '.task-feed');
                expect(feed.textContent).not.to.contain('Lara');
                expect(feed.querySelectorAll('.bubble.assistant')).to.have.length(2);
                expect(feed.querySelectorAll('.fu-activity')).to.have.length(2);
                expect([...feed.querySelectorAll('.model-name')].map(el => el.textContent)).to.deep.equal(['gpt-mini', 'gpt-pro']);
                expect(feed.scrollWidth).to.be.at.most(feed.clientWidth + 1);
            } finally {
                if (previous === undefined) delete page.dataset.theme;
                else page.dataset.theme = previous;
            }
        });
    }

    it('подписывает только смену агента, в том числе на границе групп истории', async () => {
        const { host, ui, root, store } = await chat(false);
        host.assistantTitle = 'Lara';
        const main = { kind: 'agent', flow_id: 'chat', name: 'Lara' };
        const analyst = { kind: 'subagent', flow_id: 'analysis', name: 'Аналитик' };
        const reply = (index: number, author?: typeof main) => {
            const id = `task-${index}`;
            store.applyFrame({ result: { task: {
                id, contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
                history: [{ role: 'ROLE_USER', taskId: id, parts: [{ text: 'Вопрос' }] }],
                artifacts: [{ artifactId: 'answer', name: 'response', parts: [{ text: 'Ответ' }],
                    metadata: author ? { author } : {} }],
            } } });
        };
        for (let i = 0; i < 63; i++) reply(i, main);
        reply(63, analyst);
        reply(64, analyst);
        reply(65, { ...analyst, flow_id: 'review', name: 'Редактор' });
        reply(66);
        reply(67, main);
        await elementUpdated(root);
        const labels = () => [...ui.querySelectorAll('.assistant .author')].map(el => el.textContent);
        expect(labels()).to.deep.equal(['Аналитик', 'Редактор', 'Lara']);
        expect(qs(ui, '[data-task-id="task-64"]').querySelector('.author')).to.equal(null);
        reply(63, main);
        await elementUpdated(root);
        expect(qs(ui, '[data-task-id="task-64"] .author').textContent).to.equal('Аналитик');
        expect(labels()).to.deep.equal(['Аналитик', 'Редактор', 'Lara']);
        store.resetContext('another');
        await elementUpdated(root);
        expect(labels()).to.deep.equal([]);
        expect(qs(ui, '.greeting .greeting-mark')).to.be.instanceOf(HTMLImageElement);
    });

    it('различает авторов в истории одного хода и сохраняет подпись оператора', async () => {
        const { host, ui, update } = await chat(false);
        host.assistantTitle = 'Lara';
        const author = { kind: 'subagent', flow_id: 'research', name: 'Исследователь' };
        await update({ task: {
            id: 'handoff', contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
            history: ['Нашёл отчёт', 'Проверил данные'].map((text, index) => ({
                role: 'ROLE_AGENT', messageId: String(index), parts: [{ text }], metadata: { author },
            })),
            artifacts: [
                { artifactId: 'response', name: 'response', parts: [{ text: 'Готово' }] },
                { artifactId: 'operator', name: 'operator_reply', parts: [{ text: 'Подтверждаю' }],
                    metadata: { author: { name: 'Анна' } } },
            ],
        } });
        expect([...ui.querySelectorAll('.assistant .author')].map(el => el.textContent))
            .to.deep.equal(['Исследователь', 'Lara']);
        expect(qs(ui, '.operator .author').textContent).to.equal('Оператор · Анна');
    });

    it('при стриминге не показывает заголовок до ответа и не раскрывает служебный ID субагента', async () => {
        const { host, ui, start, update, done } = await chat(false);
        host.assistantTitle = 'Lara';
        await start();
        expect(qs(ui, '.task').textContent).not.to.contain('Lara');
        for (const text of ['План', ' готов']) {
            await update({ artifactUpdate: {
                taskId: 'turn', contextId: 'chat', append: true,
                artifact: { artifactId: 'answer', name: 'response', parts: [{ text }],
                    metadata: { author: { kind: 'subagent', flow_id: 'internal-id', name: '' } } },
            } });
        }
        await done();
        expect(qs(ui, '.assistant .author').textContent).to.equal('Субагент');
        expect(qs(ui, '.task').textContent).not.to.contain('internal-id');
    });

    for (const [width, theme] of [[320, 'dark'], [760, 'light']] as const) {
        it(`показывает сводку до ответа без перезапуска анимации, ${width}px`, async () => {
            const htmlRoot = document.documentElement;
            const prev = htmlRoot.dataset.theme;
            try {
                await setViewport({ width: width + 32, height: 560 });
                await emulateMedia({ reducedMotion: 'no-preference' });
                htmlRoot.dataset.theme = theme;
                const { ui, root, start, compaction, chunk, done } = await chat(false);
                root.style.width = `${width}px`;
                root.style.background = 'var(--flow-ui-page-background)';
                root.style.fontFamily = 'var(--font-sans)';
                await start();
                await compaction({ running: true, percent: 0 });
                const panel = qs(ui, '.context-progress');
                const bar = qs(panel, '[role=progressbar]');
                const mark = qs(panel, '.glint');
                expect(bar.getAttribute('aria-label')).to.equal('Суммирую диалог');
                expect(bar.hasAttribute('aria-valuenow')).to.equal(false);
                expect(getComputedStyle(mark).animationName).to.equal('collect-glint');
                expect(ui.querySelector('.typing')).to.equal(null);
                await emulateMedia({ reducedMotion: 'reduce' });
                expect(panel.getAnimations({ subtree: true })).to.have.lengthOf(0);
                await compaction({ running: true, percent: 42 });
                expect(qs(ui, '.glint')).to.equal(mark);
                expect(bar.getAttribute('aria-valuenow')).to.equal('42');
                expect(panel.getAnimations({ subtree: true })).to.have.lengthOf(0);
                expect(panel.textContent).to.contain('42%');
                await emulateMedia({ reducedMotion: 'no-preference' });
                await compaction({ running: true, percent: 68 });
                expect(qs(ui, '.glint')).to.equal(mark);
                expect(bar.getAttribute('aria-valuenow')).to.equal('68');
                expect(panel.scrollWidth).to.be.at.most(panel.clientWidth + 1);
                const rect = panel.getBoundingClientRect();
                expect(rect.right).to.be.at.most(root.getBoundingClientRect().right);
                await executeServerCommand('review-screenshot', {
                    path: `artifacts/review/context-live-${theme}.png`, x: 8, y: 8, width, height: 180,
                });
                await compaction({ running: false, summarized_messages: 18, retained_messages: 6 });
                expect(ui.querySelector('[role=progressbar]')).to.equal(null);
                await chunk('answer', 'response');
                await done();
                expect(ui.querySelectorAll('[data-kind=context]')).to.have.lengthOf(1);
                expect(qs(ui, '[data-kind=context] pre').textContent).to.contain('18');
            } finally {
                if (prev === undefined) delete htmlRoot.dataset.theme;
                else htmlRoot.dataset.theme = prev;
                await emulateMedia({ reducedMotion: 'no-preference' });
            }
        });
    }

    it('убирает индикатор при отмене и при закрытии без сводки', async () => {
        const { ui, start, compaction, update } = await chat(false);
        await start();
        await compaction({ running: true });
        await compaction({ running: false });
        expect(ui.querySelector('[data-kind=context]')).to.equal(null);
        await compaction({ running: true }, 'second');
        expect(ui.querySelectorAll('[data-kind=context]')).to.have.lengthOf(1);
        await update({ statusUpdate: {
            taskId: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_CANCELED' },
        } });
        expect(ui.querySelector('[data-kind=context]')).to.equal(null);
    });

    it('скрывает модель на всём ходе и меняет вид истории без повторной отправки', async () => {
        const { root, ui, start, chunk, done } = await chat(false);
        root.settings = { show_model: false };
        await start();
        await chunk('reply', 'response', { provider: 'openai', model: 'gpt-mini' });
        expect(ui.querySelector('.chat-model, #active-model')).to.equal(null);
        await done();
        expect(ui.querySelector('.chat-model')).to.equal(null);
        expect(qs(ui, '.assistant-response').textContent).to.contain('Текст');
        expect(qs(ui, '.copy-btn')).to.exist;
        root.settings = { show_model: true };
        await elementUpdated(root);
        expect(qs(ui, '.model-name').textContent).to.equal('gpt-mini');
        root.settings = { show_model: false };
        await elementUpdated(root);
        expect(ui.querySelector('.chat-model')).to.equal(null);
    });

    it('в Авто следует за фактической моделью, сохраняет её под ответом и возвращает выбор', async () => {
        const { host, ui, start, live, chunk, done } = await chat();
        host.llmSelection = { provider: 'linnex_llm', model: 'free' };
        host.modelOptions = [{ selection: { provider: 'linnex_llm', model: 'openai:gpt-mini' }, label: 'GPT Mini' }];
        await start();
        expect(live()).to.equal(undefined);
        await chunk('thought', 'reasoning', { provider: 'openai', model: 'first' });
        expect(live()).to.equal('first');
        await chunk('reply', 'response', { provider: 'openai', model: 'gpt-mini' });
        await chunk('reply', 'response');
        expect(live()).to.equal('GPT Mini');
        expect(qs(ui, '.model-auto').textContent).to.equal('Авто');
        expect(ui.querySelectorAll('flow-ui-model-picker')).to.have.length(0);
        await done();
        expect(live()).to.equal(undefined);
        expect(qs(ui, '.task .model-name').textContent).to.equal('GPT Mini');
        expect(ui.querySelectorAll('flow-ui-model-picker')).to.have.length(1);
        expect(host.llmSelection.model).to.equal('free');
    });

    it('не выдаёт запрошенную модель за ответ и не переносит результат в новый запрос', async () => {
        const { host, ui, store, root, live, start, chunk } = await chat();
        host.llmSelection = { provider: 'openai', model: 'requested' };
        await start();
        await chunk('reply', 'response', { provider: 'openai', model: 'fallback' });
        expect(live()).to.equal('fallback');
        expect(ui.querySelectorAll('.model-auto')).to.have.length(0);
        store.setPending({ createdTaskId: 'new', messageId: 'next', text: 'Ещё', files: [] });
        await elementUpdated(root);
        expect(live()).to.equal(undefined);
        expect(host.llmSelection.model).to.equal('requested');
    });

    it('без переключателя показывает длинное имя одной строкой и раскрывает его по нажатию', async () => {
        const { ui, start, live, chunk } = await chat(false);
        const model = 'deepseek/deepseek-v3.2-speciale-2025-12-01:free';
        await start();
        await chunk('reply', 'response', { provider: 'openrouter', model });
        expect(live()).to.equal(model);
        const badge = qs<HTMLButtonElement>(ui, '.chat-model[data-live]');
        const row = qs<HTMLElement>(ui, '.actions');
        const pulse = getComputedStyle(qs(ui, '.model-pulse'), '::before');
        expect(pulse.animationName === 'none').to.equal(matchMedia('(prefers-reduced-motion: reduce)').matches);
        expect(badge.clientHeight).to.be.lessThan(40);
        expect(row.scrollWidth).to.be.at.most(row.clientWidth + 1);
        badge.click();
        const detail = qs<HTMLElement>(ui, '#active-model');
        expect(detail.matches(':popover-open')).to.equal(true);
        expect(detail.textContent).to.contain(model);
        expect(detail.scrollWidth).to.be.at.most(detail.clientWidth + 1);
        badge.click();
        expect(detail.matches(':popover-open')).to.equal(false);
    });

    it('после паузы ждёт следующего вызова и не приписывает ему модель до инструмента', async () => {
        const { live, start, chunk } = await chat();
        await start();
        await chunk('thought', 'reasoning', { provider: 'openai', model: 'first' });
        await chunk('ask', 'tool_call:ask');
        expect(live()).to.equal(undefined);
        await chunk('answer', 'response', { provider: 'openai', model: 'second' });
        expect(live()).to.equal('second');
    });

    it('восстанавливает подпись из истории и пропускает старые ответы и служебные значения', async () => {
        const { ui, update, live } = await chat(false);
        for (const [id, metadata] of Object.entries({
            withoutMetadata: undefined, auto: { provider: 'linnex_llm', model: 'free' },
            missing: { provider: 'openai' }, saved: { provider: 'openai', model: 'gpt-mini' },
        })) {
            await update({ task: {
                id, contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
                artifacts: [{ artifactId: id, name: 'response', metadata, parts: [{ text: 'Ответ' }] }],
            } });
        }
        expect(live()).to.equal(undefined);
        expect(ui.querySelectorAll('.chat-model')).to.have.length(1);
        expect(qs(ui, '.model-name').textContent).to.equal('gpt-mini');
    });
});
