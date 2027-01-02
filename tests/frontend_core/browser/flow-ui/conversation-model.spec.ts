import messages from '../../../../core/i18n/translations/ru/flow_ui.json' with { type: 'json' };
import english from '../../../../core/i18n/translations/en/flow_ui.json' with { type: 'json' };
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
import { render } from 'lit';
import { renderToolReview } from '@platform/lib/flow-ui/components/flow-ui-review.js';
import { platformFlowUIStyles } from '@platform/lib/flow-ui/components/platform-flow-ui.styles.js';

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

    async function chat(picker = true, locale = 'ru') {
        const host = new PlatformFlowUI();
        host.locale = locale;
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

    for (const [width, locale, theme] of [[320, 'ru', 'light'], [390, 'en', 'dark']] as const) {
        it(`показывает имя объекта, сохраняет ID в подробностях и экранирует текст, ${locale}`, async () => {
            const { start, update, host, done } = await chat(false, locale);
            await start();
            const file = 'file_7d2ef77', title = 'Счёт <img src=x> ' + '2027'.repeat(30);
            await update({ statusUpdate: {
                taskId: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_INPUT_REQUIRED', message: {
                    role: 'ROLE_AGENT', messageId: 'wait', parts: [{ text: 'Review' }],
                    metadata: { platform_interrupt: { body: { kind: 'client_tools', calls: [{
                        name: 'platform_review_tool', node_id: 'main', tool_call_id: 'delete',
                        arguments: { tool: 'documents_permanent_delete', decision_id: 'one', effects: ['delete'],
                            fields: { file_id: file }, targets: { file_id: title } },
                    }] } } },
                } },
            } });
            const ui = await fixture<HTMLElement>(html`<section style="width:${width}px">
                <style>${platformFlowUIStyles.cssText}</style>${renderToolReview(host.client!, locale)}
            </section>`);
            const panel = qs<HTMLElement>(ui, '.tool-review');
            expect(qs(panel, 'mark[data-target=file_id]').textContent).to.equal(title);
            expect(panel.querySelector('mark img')).to.equal(null);
            expect(panel.innerText).not.to.contain(file);
            expect(panel.scrollWidth).to.be.at.most(panel.clientWidth + 1);
            qs<HTMLElement>(panel, 'summary').click();
            expect(panel.innerText).to.contain(file);
            expect(qs(panel, '[data-choice=accept]').hasAttribute('data-danger')).to.equal(true);
            await done();
        });

        it(`показывает позиции построчно, различает вставку, замену и создание связи, ${locale}`, async () => {
            const { start, update, host, done } = await chat(false, locale);
            await start();
            const calls = [
                { tool: 'stock_transfers_create', fields: { moves: [{ product_id: 'p7', product_qty: 3 }] },
                    targets: { moves: { 'product_id:p7': 'Pencil' } } },
                { tool: 'create_file', fields: { content_mode: 'raw', content: 'raw', pdf_max_image_width_pt: 400, docx_image_width_inches: 5 } },
                { tool: 'edit_file', fields: { replace_all: false } },
                { tool: 'sheets_append_rows', fields: { value_input_option: 'USER_ENTERED', insert_data_option: 'INSERT_ROWS' } },
                { tool: 'documents_patch_access', fields: { resource_kind: 'catalog', members: [], link_permission: 'viewer' } },
                { tool: 'wiki_rotate_public_link', fields: { permission: 'editor' } },
                { tool: 'sync_create_channel', fields: { type: 'topic', namespace: 'default', name: 'topic' } },
                { tool: 'mail_add_member', fields: { role: 'member' } },
                { tool: 'gdocs_share_document', fields: { role: 'reader' } },
                { tool: 'sheets_share', fields: { role: 'writer' } },
                { tool: 'gdocs_insert_text', fields: { text: 'Today', index: 1 } },
                { tool: 'gdocs_find_replace', fields: { find: 'Today', replace: 'Tomorrow' } },
                { tool: 'tables_create', fields: { scope: 'flow_session', columns: [{name: 'product', column_type: 'text'}]} },
                { tool: 'tables_insert', fields: { rows: [{column_type: 'text', scope: 'flow_session'}]} },
                { tool: 'networkle_create_relationship', fields: { source_entity_id: 'A', target_entity_id: 'B' } },
                { tool: 'wiki_delete_page', fields: { wiki_page_id: 'one' } },
                { tool: 'wiki_restore_page', fields: { wiki_page_id: 'two' } },
                { tool: 'work_item_create', fields: { title: 'queue', assignee_type: 'queue', priority: 'normal' } },
                { tool: 'work_item_move', fields: { item_state: 'in_progress' } },
                { tool: 'work_item_assign', fields: { assignee_type: 'self' } },
            ].map(({ tool, fields, targets }) => ({
                name: 'platform_review_tool', node_id: 'main', tool_call_id: tool,
                arguments: { tool, fields, targets, decision_id: tool },
            }));
            await update({ statusUpdate: {
                taskId: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_INPUT_REQUIRED', message: {
                    role: 'ROLE_AGENT', messageId: 'wait', parts: [{ text: 'Review' }],
                    metadata: { platform_interrupt: { body: { kind: 'client_tools', calls } } },
                } },
            } });
            const ui = await fixture<HTMLElement>(html`<section style="width:${width}px">
                <style>${platformFlowUIStyles.cssText}</style>${renderToolReview(host.client!, locale)}
            </section>`);
            const rows = qs<HTMLElement>(ui, '[data-target=moves]');
            expect(rows.innerText.split('\n')).to.have.length(2);
            expect(rows.innerText).to.contain('Pencil');
            expect(rows.innerText).not.to.contain('p7');
            expect(rows.innerText).to.contain('3');
            expect(ui.scrollWidth).to.be.at.most(ui.clientWidth + 1);
            const ru = locale === 'ru';
            expect(qs(ui, '[data-target=columns]').textContent).to.include(ru ? 'Текст' : 'Text');
            expect(qs(ui, '[data-target=scope]').textContent).to.include(ru ? 'сеанса' : 'session');
            expect(qs(ui, '[data-review=tables_create] details').textContent).to.include('flow_session');
            expect(qs(ui, '[data-review=tables_insert] mark').textContent).to.include('flow_session').and.include('text');
            const file = qs(ui, '[data-review=create_file]');
            expect(qs(file, 'dl').textContent).to.include(ru ? 'Без преобразования' : 'As provided').and.include('raw').and.not.include('PDF').and.not.include('DOCX');
            expect(qs(file, 'details').textContent).to.include('PDF').and.include('400').and.include('DOCX');
            expect(qs(ui, '[data-review=edit_file] dt').textContent).to.equal(ru ? 'Заменить все вхождения' : 'Replace all matches');
            expect(qs(ui, '[data-review=sheets_append_rows]').textContent).to.include(ru ? 'Вставить новые строки' : 'Insert new rows').and.not.include('USER_ENTERED');
            expect(qs(ui, '[data-review=gdocs_insert_text] strong').textContent).to.include(ru ? 'Вставка' : 'Inserting');
            expect(qs(ui, '[data-review=gdocs_find_replace] strong').textContent).to.include(ru ? 'Замена' : 'Replacing');
            expect(qs(ui, '[data-review=wiki_delete_page] small').textContent).to.include(ru ? 'Вложенные страницы' : 'Nested pages');
            expect(qs(ui, '[data-review=wiki_restore_page] small').textContent).to.include(ru ? 'только эта страница' : 'Only this page');
            const access = qs(ui, '[data-review=documents_patch_access]');
            expect(qs(ui, '[data-review=wiki_rotate_public_link] mark').textContent).to.equal(ru ? 'Редактирование' : 'Edit');
            expect(access.textContent).to.include(ru ? 'Папка' : 'Folder').and.include(ru ? 'Только просмотр' : 'View only')
                .and.include(ru ? 'Убрать всех из списка участников' : 'Remove everyone from the member list');
            const channel = qs(ui, '[data-review=sync_create_channel]');
            expect(qs(channel, 'mark').textContent).to.equal('topic');
            expect(channel.textContent).to.include(ru ? 'Тематический канал' : 'Topic channel').and.include(ru ? 'Основное' : 'Default');
            expect(qs(ui, '[data-review=mail_add_member] mark').textContent).to.equal(ru ? 'Участник' : 'Member');
            expect(qs(ui, '[data-review=gdocs_share_document] mark').textContent).to.equal(ru ? 'Читатель' : 'Reader');
            expect(qs(ui, '[data-review=sheets_share] mark').textContent).to.equal(ru ? 'Редактор' : 'Editor');
            const values = Array.from(ui.querySelectorAll('[data-review^=work_item_] mark'), mark => mark.textContent);
            expect(values).to.deep.equal(ru ? ['queue', 'Очередь', 'Обычный', 'В работе', 'Текущий ИИ-сотрудник']
                : ['queue', 'Queue', 'Normal', 'In progress', 'Current AI employee']);
            const relation = qs(ui, '[data-review=networkle_create_relationship]');
            expect(qs(relation, 'dt').textContent).to.equal(ru ? 'Исходная карточка' : 'Source entity');
            expect(qs(relation, 'dd').textContent).to.equal('A');
            await done();
        });

        async function reviewPanel(tool: string, fields: Record<string, unknown>, targets: Record<string, string>) {
            const { root, start, update, host, done } = await chat(false, locale);
            await start();
            await setViewport({width: width + 16, height: 536});
            await update({ statusUpdate: {
                taskId: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_INPUT_REQUIRED', message: {
                    role: 'ROLE_AGENT', messageId: tool, parts: [{ text: 'Review' }],
                    metadata: { platform_interrupt: { body: { kind: 'client_tools', calls: [{
                        name: 'platform_review_tool', node_id: 'main', tool_call_id: tool,
                        arguments: { tool, fields, targets, decision_id: tool },
                    }] } } },
                } },
            } });
            root.hidden = true;
            const ui = await fixture<HTMLElement>(html`<section data-resolved-theme=${theme}
                style="position:fixed;left:8px;top:8px;width:${width}px;height:520px"></section>`);
            const view = ui.attachShadow({mode: 'open'});
            render(html`<style>${platformFlowUIStyles.cssText}</style><div class="viewport"
                style="height:100%;justify-content:end">${renderToolReview(host.client!, locale)}</div>`, view);
            return { view, done };
        }

        it(`показывает роль и адрес общего ящика до согласования, ${locale}`, async () => {
            const role = locale === 'ru' ? 'member' : 'manager';
            const targets = { user_id: 'Alex', mailbox_binding_id: 'team@example.test' };
            const fields = { user_id: 'u1', mailbox_binding_id: 'm1', role };
            const { view, done } = await reviewPanel('mail_add_member', fields, targets);
            const panel = qs<HTMLElement>(view, '.tool-review');
            expect(panel.innerText).to.include(targets.mailbox_binding_id).and.include(targets.user_id);
            expect(panel.innerText).to.include(locale === 'ru' ? 'Участник' : 'Manager');
            expect(panel.scrollWidth).to.be.at.most(panel.clientWidth + 1);
            const box = panel.getBoundingClientRect();
            expect(box.bottom).to.be.at.most(innerHeight);
            await executeServerCommand('review-screenshot', {
                path: `artifacts/review/mail-access-${theme}.png`, x: box.x, y: box.y, width: box.width, height: box.height,
            });
            await done();
        });

        it(`показывает снятие реакции в Sync, ${locale}`, async () => {
            const { start, update, host, done } = await chat(false, locale);
            await start();
            await update({ statusUpdate: {
                taskId: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_INPUT_REQUIRED', message: {
                    role: 'ROLE_AGENT', messageId: 'wait', parts: [{ text: 'Review' }],
                    metadata: { platform_interrupt: { body: { kind: 'client_tools', calls: [{
                        name: 'platform_review_tool', node_id: 'main', tool_call_id: 'reaction',
                        arguments: { tool: 'sync_react_message', decision_id: 'one',
                            fields: { channel_id: 'channel', message_id: 'message', emoji: null } },
                    }] } } },
                } },
            } });
            const ui = await fixture<HTMLElement>(html`<section>${renderToolReview(host.client!, locale)}</section>`);
            const label = locale === 'ru' ? 'Снять реакцию' : 'Remove reaction';
            expect(qs(ui, '[data-choice=accept]').textContent?.trim()).to.include(label);
            expect(qs(ui, '[data-review]').textContent).to.include('message').and.not.include('null');
            await done();
        });

        it(`поясняет выбор значений при слиянии карточек, ${locale}`, async () => {
            const tool = 'networkle_merge_entities';
            const ru = locale === 'ru';
            const targets = { source_entity_id: ru ? 'Клиент' : 'Customer', survivor_entity_id: ru ? 'Заказчик' : 'Buyer' };
            const fields = { source_entity_id: 'a', survivor_entity_id: 'b',
                scalar_choices: { name: 'survivor' }, attribute_choices: { partner: 'source' } };
            const { view, done } = await reviewPanel(tool, fields, targets);
            expect(qs(view, '[data-target=scalar_choices]').textContent).to.contain(targets.survivor_entity_id);
            expect(qs(view, '[data-target=attribute_choices]').textContent).to.contain(targets.source_entity_id);
            expect(qs(view, 'details').textContent).to.include('survivor').and.include('source');
            expect(qs(view, '[data-choice=accept]').hasAttribute('data-danger')).to.equal(true);
            const panel = qs<HTMLElement>(view, '.tool-review');
            expect(panel.scrollWidth).to.be.at.most(panel.clientWidth + 1);
            const box = panel.getBoundingClientRect();
            expect(box.right).to.be.at.most(innerWidth);
            expect(box.bottom).to.be.at.most(innerHeight);
            const body = qs(view, '.review-body');
            expect(body.scrollHeight).to.be.at.most(body.clientHeight + 1);
            await executeServerCommand('review-screenshot', {
                path: `artifacts/review/merge-${theme}.png`, x: box.x, y: box.y, width: box.width, height: box.height,
            });
            await done();
        });

        it(`держит кнопки согласования в поле зрения при длинном письме, ${width}px`, async () => {
            const page = document.documentElement;
            const previous = page.dataset.theme;
            try {
                await setViewport({ width: width + 16, height: 536 });
                page.dataset.theme = theme;
                const { root, host, start, update, ui, done } = await chat(false, locale);
                await start();
                const fields = {
                    to_addresses: ['team@example.test'],
                    subject: locale === 'ru' ? 'План поставки' : 'Delivery plan',
                    body_text: (locale === 'ru' ? 'Поставка в пятницу. ' : 'Delivery on Friday. ').repeat(85),
                };
                await update({ statusUpdate: {
                    taskId: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_INPUT_REQUIRED', message: {
                        role: 'ROLE_AGENT', messageId: 'wait', parts: [{ text: 'Review' }],
                        metadata: { platform_interrupt: { body: { kind: 'client_tools', calls: [{
                            name: 'platform_review_tool', node_id: 'main', tool_call_id: 'send',
                            arguments: { tool: 'mail_send', decision_id: 'one', fields },
                        }] } } },
                    } },
                } });
                expect(ui.querySelector('.composer textarea')).to.equal(null);
                const client = host.client!;
                expect(client.review).to.have.length(1);
                root.hidden = true;
                const surface = await fixture<HTMLElement>(html`<section data-resolved-theme=${theme} style="position:fixed;left:8px;top:8px;
                    width:${width}px;height:520px"></section>`);
                const view = surface.attachShadow({ mode: 'open' });
                render(html`<style>${platformFlowUIStyles.cssText}</style><div class="viewport"
                    style="height:100%;justify-content:end">${renderToolReview(client, locale)}</div>`, view);
                const body = qs(view, '.review-body');
                expect(body.scrollHeight).to.be.greaterThan(body.clientHeight);
                expect(qs(body, 'mark').textContent).to.equal('team@example.test');
                const accept = qs(view, '[data-choice=accept]');
                const reject = qs(view, '[data-choice=reject]');
                const box = accept.getBoundingClientRect();
                expect(box.height).to.be.at.least(44);
                expect(box.right).to.be.at.most(width + 8);
                expect(reject.getBoundingClientRect().top).to.equal(box.top);
                expect(reject.getBoundingClientRect().right).to.be.lessThan(box.left);
                expect(box.bottom).to.be.at.most(528);
                await executeServerCommand('review-screenshot', {
                    path: `artifacts/review/server-decision-${theme}.png`, x: 8, y: 228, width, height: 300,
                });
                body.scrollTop = body.scrollHeight;
                expect(accept.getBoundingClientRect().top).to.equal(box.top);
                await done();
                expect(client.review).to.equal(null);
                expect(ui.querySelector('.composer textarea')).not.to.equal(null);
            } finally {
                if (previous === undefined) delete page.dataset.theme;
                else page.dataset.theme = previous;
            }
        });

        it(`показывает старое и новое название вместе с обеими кнопками, ${width}px`, async () => {
            const page = document.documentElement;
            const previous = page.dataset.theme;
            try {
                const height = 560;
                await setViewport({ width: width + 16, height: height + 16 });
                page.dataset.theme = theme;
                const { root, ui, update } = await chat(false, locale);
                const ru = locale === 'ru';
                Object.assign(root.style, {
                    width: `${width}px`, height: `${height}px`, fontFamily: 'var(--font-sans)',
                    background: 'var(--flow-ui-page-background)',
                });
                const originalName = ru ? 'Журнал' : 'Log';
                const proposedName = ru ? 'Отчёт по складу' : 'Warehouse report';
                const buttons = [
                    ['apply_pending_action', 'primary', ru ? 'Применить' : 'Apply'],
                    ['reject_pending_action', 'secondary', ru ? 'Отклонить' : 'Decline'],
                ].map(([name, variant, label]) => ({
                    type: 'button', block_id: name, variant, label, action: { name, payload: { pending_action_id: 'p7' } },
                }));
                await update({ task: {
                    id: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
                    history: [{ role: 'ROLE_USER', taskId: 'turn', parts: [{ text: ru ? 'Переименуй агента' : 'Rename the agent' }] }],
                    artifacts: [{ artifactId: 'ui', name: 'ui', parts: [{
                        mediaType: 'application/vnd.platform.ui+json',
                        data: { kind: 'render', slot_id: 'conversation', blocks: [
                            { type: 'action_preview', block_id: 'preview', title: ru ? 'Настройки агента' : 'Agent settings',
                                summary: ru ? 'Проверьте изменения перед сохранением.' : 'Review the changes before saving.',
                                parameters: { pending_action_id: 'p7', flow_changes: { name: proposedName }, previous: { name: originalName } } },
                            ...buttons,
                        ] },
                    }] }],
                } });
                const feed = qs(ui, '.task-feed');
                expect(qs(feed, 'dt').textContent).to.equal(ru ? 'Название' : 'Name');
                expect(qs(feed, 'del').textContent).to.equal(originalName);
                expect(qs(feed, 'ins').textContent).to.equal(proposedName);
                expect(feed.textContent).not.to.contain('pending_action_id');
                const apply = qs(feed, '[data-action=apply_pending_action]').getBoundingClientRect();
                const reject = qs(feed, '[data-action=reject_pending_action]').getBoundingClientRect();
                expect(Math.abs(apply.top - reject.top)).to.be.lessThan(2);
                expect(apply.right).to.be.lessThan(reject.left);
                expect(Math.min(apply.height, reject.height)).to.be.at.least(36);
                expect(reject.right).to.be.at.most(feed.getBoundingClientRect().right);
                expect(feed.scrollWidth).to.be.at.most(feed.clientWidth + 1);
                await executeServerCommand('review-screenshot', {
                    path: `artifacts/review/inline-decision-${theme}.png`, x: 8, y: 8, width, height,
                });
            } finally {
                if (previous === undefined) delete page.dataset.theme;
                else page.dataset.theme = previous;
            }
        });
    }

    // The catalog gate enforces exact equality with builtin_tools() for both languages.
    const tools = Object.keys(messages).filter(key => key.startsWith('tool_title_'))
        .map(key => key.slice('tool_title_'.length)).sort();
    const actions = tools.filter(tool => tool !== 'ask_user');
    const pageSize = 14;
    const batch = (tools: string[], outcomes: string[]) => tools.flatMap((tool, i) => {
        const tool_call_id = 'step-' + i;
        const outcome = outcomes[i % outcomes.length];
        return [
            { artifactId: 'call-' + i, name: 'tool_call:' + tool_call_id,
                parts: [{ data: { tool, tool_call_id, args: {} } }] },
            ...(!outcome ? [] : [{ artifactId: 'result-' + i, name: 'tool_result:' + tool_call_id,
                parts: [{ data: { tool, tool_call_id, outcome, result: 'private-test-output' } }] }]),
        ];
    });

    for (const [locale, theme] of [['ru', 'light'], ['en', 'dark']] as const) {
        for (let offset = 0; offset < actions.length; offset += pageSize) {
            const names = actions.slice(offset, offset + pageSize);
            it(`история действий · ${locale} · ${names[0]} — ${names.at(-1)}`, async () => {
                const previous = document.documentElement.dataset.theme;
                try {
                    const width = 390, height = 1020;
                    await setViewport({ width: width + 16, height: height + 16 });
                    document.documentElement.dataset.theme = theme;
                    const { root, ui, update } = await chat(false, locale);
                    root.style.cssText += `;width:${width}px;height:${height}px;background:var(--flow-ui-page-background);font-family:var(--font-sans)`;
                    const question = locale === 'ru' ? 'Покажи историю действий' : 'Show my activity history';
                    const answer = locale === 'ru' ? 'Вот список действий за этот сеанс.' : 'Here is the activity for this session.';
                    const show = async (outcomes: string[]) => {
                        await update({ task: {
                            id: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
                            history: [{ role: 'ROLE_USER', taskId: 'turn', parts: [{ text: question }] }],
                            artifacts: [...batch(names, outcomes),
                                { artifactId: 'answer', name: 'response', parts: [{ text: answer }] }],
                        } });
                        const details = qs<HTMLDetailsElement>(ui, '.fu-activity');
                        if (!details.open) qs(details, 'summary').click();
                        await new Promise(resolve => requestAnimationFrame(resolve));
                        const chips = Array.from(details.querySelectorAll<HTMLElement>('.fu-chip'));
                        expect(chips).to.have.length(names.length);
                        const dict = locale === 'ru' ? messages : english;
                        for (const [i, chip] of chips.entries()) {
                            const name = names[i]!;
                            const status = outcomes[i % outcomes.length];
                            const caption = dict[('tool_title_' + name) as keyof typeof dict];
                            expect(chip.textContent, name).to.contain(caption);
                            expect(chip.dataset.status, name).to.equal(status === 'ok' ? 'done' : status);
                            expect(chip.scrollWidth, name).to.be.at.most(chip.clientWidth + 1);
                            expect(chip.getBoundingClientRect().height, name).to.be.at.least(24);
                            if (status !== 'ok') expect(chip.textContent).to.contain(dict[('tool_status_' + status) as keyof typeof dict]);
                        }
                        expect(details.textContent).not.to.contain('private-test-output');
                        expect(ui.textContent).to.contain(answer);
                        return details;
                    };
                    const capture = async (group: HTMLDetailsElement, name: string) => {
                        const bounds = group.getBoundingClientRect();
                        expect(bounds.top).to.be.at.least(root.getBoundingClientRect().top - 1);
                        expect(bounds.bottom).to.be.at.most(qs(ui, '.composer').getBoundingClientRect().top + 1);
                        await executeServerCommand('review-screenshot', {
                            path: `artifacts/review/tools-${name}-${offset}.png`,
                            x: Math.floor(bounds.x), y: Math.floor(bounds.y),
                            width: Math.ceil(bounds.width), height: Math.ceil(bounds.height),
                        });
                    };
                    await capture(await show(['ok']), locale);
                    // In three passes each action takes each outcome, next to other, different outcomes.
                    const states = ['error', 'rejected', 'cancelled'];
                    for (let shift = 0; shift < states.length; shift++) {
                        const group = await show([...states.slice(shift), ...states.slice(0, shift)]);
                        expect(group.hasAttribute('data-error')).to.equal(true);
                        if (!shift && locale === 'ru') await capture(group, 'statuses');
                        const summary = qs(group, 'summary');
                        summary.click();
                        expect(group.open).to.equal(false);
                        expect(summary.textContent).to.contain((locale === 'ru' ? messages : english).tool_status_error);
                        expect(summary.scrollWidth).to.be.at.most(summary.clientWidth + 1);
                    }
                } finally {
                    if (previous === undefined) delete document.documentElement.dataset.theme;
                    else document.documentElement.dataset.theme = previous;
                }
            });
        }
    }

    it('показывает вопрос и ответ вместо технической записи ask_user', async () => {
        expect(tools).to.include('ask_user');
        const { ui, root, update } = await chat(false);
        root.style.background = 'var(--flow-ui-page-background)';
        root.style.fontFamily = 'var(--font-sans)';
        await update({ task: {
            id: 'turn', contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
            history: [
                { role: 'ROLE_USER', taskId: 'turn', parts: [{ text: 'Найди отчёт' }] },
                { role: 'ROLE_AGENT', taskId: 'turn', parts: [{ text: '' }], metadata: {
                    tool_calls: [{ id: 'step-0', name: 'ask_user', arguments: { question: 'За какой месяц?' } }],
                } },
                { role: 'ROLE_AGENT', taskId: 'turn', parts: [{ text: 'За май' }], metadata: { tool_call_id: 'step-0' } },
            ],
            artifacts: [...batch(['ask_user'], ['ok']), { artifactId: 'answer', name: 'response', parts: [{ text: 'Нашла отчёт за май.' }] }],
        } });
        const feed = qs(ui, '.task-feed');
        expect(feed.textContent).to.contain('За какой месяц?');
        expect(feed.textContent).to.contain('За май');
        expect(feed.textContent).not.to.contain('ask_user');
        expect(feed.querySelectorAll('.fu-chip')).to.have.length(0);
        await executeServerCommand('review-screenshot', {
            path: 'artifacts/review/tools-question.png', x: 8, y: 8, width: 320, height: 520,
        });
    });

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
                                parts: [{ data: { tool: 'search', tool_call_id: 'search', outcome: 'ok', result: 'План запуска' } }] },
                            { artifactId: 'read', name: 'tool_result:read',
                                parts: [{ data: { tool: 'read_file', tool_call_id: 'read', outcome: 'ok', result: '15 апреля' } }] },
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
