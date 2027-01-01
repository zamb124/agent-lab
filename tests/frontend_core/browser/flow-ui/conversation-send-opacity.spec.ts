/**
 * Композер переписки: выключенная отправка на общей непрозрачности,
 * пробелы, текст, режим редактора и Enter по пустому полю.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { blockElement } from '@platform/lib/flow-ui/editor/selection.js';
import '@platform/lib/flow-ui/components/platform-flow-ui.js';
import '@platform/lib/flow-ui/shell/drawer.js';

const DISABLED_SHOT = '/tmp/conversation-send-disabled.png';
const ENABLED_SHOT = '/tmp/conversation-send-enabled.png';

const CHAT_DOCUMENT = {
    start_page_id: 'main',
    pages: [
        {
            page_id: 'main',
            title: 'Чат',
            blocks: [
                { block_id: 'agent-identity', type: 'agent_identity', visible_when: null, title: '', image_url: '' },
                {
                    block_id: 'conversation',
                    type: 'conversation',
                    visible_when: null,
                    settings: {
                        greeting: 'Чем помочь?',
                        suggested_prompts: ['Что умеешь?'],
                        placeholder: 'Напишите сообщение',
                        show_reasoning: false,
                        tool_calls: 'compact',
                        show_activity: false,
                        show_skill_loads: false,
                        show_reflection: false,
                        errors: 'generic',
                        show_run_trace: false,
                        show_trace_actions: false,
                        show_browser_previews: false,
                        show_files_panel: false,
                        allow_cancel: false,
                        allow_voice: false,
                    },
                },
            ],
        },
    ],
};

function conversationOf(host: TestEl): HTMLElement {
    const block = blockElement(host, 'conversation');
    if (!(block instanceof HTMLElement)) throw new Error('conversation block required');
    const element = block.querySelector('flow-ui-conversation');
    if (!(element instanceof HTMLElement) || element.shadowRoot === null) throw new Error('conversation required');
    return element;
}

function sendButton(root: HTMLElement): HTMLButtonElement {
    const button = shadow(root).querySelector('button.icon-btn.send');
    if (!(button instanceof HTMLButtonElement)) throw new Error('send button required');
    return button;
}

function composerField(root: HTMLElement): HTMLTextAreaElement {
    const field = shadow(root).querySelector('textarea[data-canon="composer"]');
    if (!(field instanceof HTMLTextAreaElement)) throw new Error('composer field required');
    return field;
}

function composerCard(root: HTMLElement): HTMLElement {
    const card = shadow(root).querySelector('.composer');
    if (!(card instanceof HTMLElement)) throw new Error('composer card required');
    return card;
}

async function shoot(card: HTMLElement, path: string): Promise<void> {
    const box = card.getBoundingClientRect();
    if (box.width < 240 || box.height < 48 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`composer clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

function typeComposer(field: HTMLTextAreaElement, value: string): void {
    field.value = value;
    field.dispatchEvent(new InputEvent('input', { bubbles: true }));
}

describe('conversation send disabled opacity', function () {
    this.timeout(20_000);
    let restoreFetch = (): void => {};

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        const realFetch = window.fetch.bind(window);
        window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
            const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
            if (url.includes('/interface')) {
                return new Response(JSON.stringify({
                    flow_id: 'flow-1',
                    branch_id: 'default',
                    document: CHAT_DOCUMENT,
                    viewer: { can_edit_flow: false, can_interact: true, can_share: false, auth_mode: 'platform' },
                    look: null,
                    capabilities: { cancel: false, files: false, voice: false, model_selection: true },
                    flow_identity: { title: 'Лара', image_url: null },
                }), { status: 200, headers: { 'Content-Type': 'application/json' } });
            }
            return realFetch(input, init);
        };
        restoreFetch = () => {
            window.fetch = realFetch;
        };
        await setViewport({ width: 1100, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        restoreFetch();
        fixtureCleanup();
    });

    it('объединяет перемещения ассистента за кадр и откатывает отменённый жест', async () => {
        const drawer = await fixture<TestEl>(html`
            <flow-ui-drawer .config=${{ flowId: 'flow-1', baseUrl: '/flows', profile: 'embed_public' }}></flow-ui-drawer>
        `);
        drawer.setPointerCapture = () => {};
        const launcher = qs(shadow(drawer), '.launcher');
        const drag = (type: string, x: number) =>
            launcher.dispatchEvent(new PointerEvent(type, { pointerId: 17, clientX: x, clientY: 800, bubbles: true, composed: true }));
        const frame = () => new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
        const initial = launcher.style.left;
        drag('pointerdown', 1000);
        await elementUpdated(drawer);
        drag('pointermove', 980);
        drag('pointermove', 920);
        expect(drawer.isUpdatePending).to.equal(false);
        await frame();
        expect(parseFloat(launcher.style.left)).to.equal(parseFloat(initial) - 80);
        drag('pointermove', 900);
        drag('pointercancel', 900);
        await frame();
        expect(launcher.style.left).to.equal(initial);
        expect(drawer.open).to.equal(false);
        drag('pointerdown', 1000);
        drag('pointermove', 960);
        drag('pointerup', 940);
        await frame();
        expect(parseFloat(launcher.style.left)).to.equal(parseFloat(initial) - 60);
        drag('pointerdown', 940);
        drag('pointercancel', 940);
        await elementUpdated(drawer);
        expect(drawer.open).to.equal(false);
    });

    it('на телефоне клавиатура и launcher не закрывают отправку, закрытие остаётся сверху', async () => {
        await setViewport({ width: 402, height: 795 });
        const drawer = await fixture<TestEl>(html`
            <flow-ui-drawer open .config=${{ flowId: 'flow-1', baseUrl: '/flows', profile: 'embed_public' }}></flow-ui-drawer>
        `);
        const host = qs(shadow(drawer), 'platform-flow-ui');
        await waitUntil(() => host._status === 'ready' && !!blockElement(host, 'conversation')?.querySelector('flow-ui-conversation'), 'composer');
        const root = conversationOf(host);
        const field = composerField(root);
        field.focus();
        const shortcut = qs<HTMLButtonElement>(shadow(root), '.fu-prompts button');
        let sent = false;
        host.sendText = async () => { sent = true; };
        typeComposer(field, 'Мой вопрос');
        await elementUpdated(root);
        shortcut.click();
        expect(sent).to.equal(false);
        expect(field.value).to.equal('Мой вопрос');
        const viewport = window.visualViewport;
        if (!viewport) throw new Error('visual viewport required');
        try {
            Object.defineProperties(viewport, {
                height: { configurable: true, value: 460 },
                offsetTop: { configurable: true, value: 30 },
            });
            viewport.dispatchEvent(new Event('resize'));
            const launcher = qs(shadow(drawer), '.launcher');
            expect(getComputedStyle(launcher).display).to.equal('none');
            const send = sendButton(root);
            const rect = send.getBoundingClientRect();
            expect(rect.bottom).to.be.within(420, 490);
            expect(rect.width).to.be.at.least(44);
            const target = shadow(root).elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
            expect(target?.closest('button')).to.equal(send);
            expect(parseFloat(getComputedStyle(field).fontSize)).to.be.at.least(16);
            const controls = qs(shadow(host), 'flow-ui-drawer-controls');
            const close = qs(shadow(controls), 'button:not([aria-pressed])');
            expect(close.getBoundingClientRect().top).to.be.within(30, 60);
            Object.defineProperty(viewport, 'height', { configurable: true, value: -8 });
            viewport.dispatchEvent(new Event('resize'));
            expect(getComputedStyle(composerCard(root)).order).to.equal('-1');
            const compactSend = send.getBoundingClientRect();
            expect(compactSend.top).to.be.below(12);
            expect(compactSend.right).to.be.at.most(close.getBoundingClientRect().left);
            expect(field.value).to.equal('Мой вопрос');
            Object.defineProperty(viewport, 'height', { configurable: true, value: 460 });
            viewport.dispatchEvent(new Event('resize'));
            expect(getComputedStyle(composerCard(root)).order).to.equal('0');
            close.click();
            await elementUpdated(drawer);
            expect(drawer.open).to.equal(false);
            expect(getComputedStyle(launcher).display).to.equal('grid');
        } finally {
            Reflect.deleteProperty(viewport, 'height');
            Reflect.deleteProperty(viewport, 'offsetTop');
            viewport.dispatchEvent(new Event('resize'));
        }
    });

    it('на узком экране обычный ввод занимает одну строку и сжимается после очистки', async () => {
        await setViewport({ width: 320, height: 600 });
        const doc = structuredClone(CHAT_DOCUMENT);
        const settings = doc.pages[0]?.blocks.find(block => block.block_id === 'conversation')?.settings;
        if (!settings) throw new Error('conversation settings required');
        settings.placeholder = '';
        const host = await fixture<TestEl>(html`
            <platform-flow-ui locale="ru" flow-id="flow-1" base-url="/flows" .initialDocument=${doc}></platform-flow-ui>
        `);
        await waitUntil(() => host._status === 'ready' && !!blockElement(host, 'conversation')?.querySelector('flow-ui-conversation'), 'composer');
        const root = conversationOf(host);
        const field = composerField(root);
        const card = composerCard(root);
        const initial = card.offsetHeight;
        expect(initial).to.be.at.most(60);
        expect(field.getBoundingClientRect().right).to.be.at.most(sendButton(root).getBoundingClientRect().left);
        typeComposer(field, 'Проверка длинного сообщения. '.repeat(24));
        await elementUpdated(root);
        expect(card.offsetHeight).to.be.above(initial);
        expect(field.scrollHeight).to.be.above(field.clientHeight);
        expect(card.scrollWidth).to.equal(card.clientWidth);
        typeComposer(field, '');
        await elementUpdated(root);
        expect(card.offsetHeight).to.equal(initial);
    });

    it('offers setup with only Auto and refreshes the same draft on return', async () => {
        const serve = window.fetch;
        let requests = 0;
        window.fetch = async (input, init) => {
            if (!String(input).includes('/providers/values')) return serve(input, init);
            const items = ++requests <= 2 ? [] : [{ provider: { value: 'custom:lab', label: 'Lab' }, models: ['nova'] }];
            return Response.json({ items });
        };
        const host = await fixture<TestEl>(html`
            <platform-flow-ui model-picker locale="ru" flow-id="flow-1" base-url="/flows" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>
        `);
        await waitUntil(() => host._status === 'ready' && !!blockElement(host, 'conversation')?.querySelector('flow-ui-conversation'));
        const root = conversationOf(host);
        typeComposer(composerField(root), 'текст до подключения');
        const picker = qs(shadow(root), 'flow-ui-model-picker');
        qs(shadow(picker), '.trigger').click();
        await elementUpdated(picker);
        const link = qs(shadow(qs(shadow(picker), 'provider-settings-link')), 'a');
        link.addEventListener('click', event => event.preventDefault(), { once: true });
        link.click();
        window.dispatchEvent(new Event('focus'));
        await waitUntil(() => shadow(picker).textContent?.includes('nova') === true);
        expect(requests).to.equal(3);
        expect(composerField(root).value).to.equal('текст до подключения');
        expect(host.llmSelection).to.equal(null);
    });

    it('оставляет текст при блокировке модели и разрешает отправку после смены', async () => {
        const host = await fixture<TestEl>(html`
            <platform-flow-ui locale="ru" flow-id="flow-1" base-url="/flows" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>
        `);
        await waitUntil(() => host._status === 'ready' && !!blockElement(host, 'conversation')?.querySelector('flow-ui-conversation'), 'composer');
        const root = conversationOf(host);
        const field = composerField(root);
        const selection = { provider: 'openai', model: 'old' };
        host.llmSelection = selection;
        host.modelOptions = [{ selection, label: 'Archive', unavailableReason: 'disabled' }];
        let sent = false;
        host.sendText = async () => { sent = true; };
        typeComposer(field, 'Мой вопрос');
        await elementUpdated(root);
        expect(qs(shadow(root), '.attachment-note').textContent).to.include('Модель отключена');
        expect(sendButton(root).disabled).to.equal(true);
        field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        expect(sent).to.equal(false);
        expect(field.value).to.equal('Мой вопрос');
        host.modelOptions = [];
        host.store.emitChange();
        await elementUpdated(root);
        expect(sendButton(root).disabled).to.equal(true);
        field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        expect(sent).to.equal(false);
        expect(field.value).to.equal('Мой вопрос');
        expect(host.llmSelection).to.deep.equal(selection);
        host.llmSelection = null;
        host.store.emitChange();
        await waitUntil(() => !sendButton(root).disabled);
        sendButton(root).click();
        expect(sent).to.equal(true);
    });

    it('сохраняет неотправленный черновик и не затирает новую реплику', async () => {
        const host = await fixture<TestEl>(html`
            <platform-flow-ui locale="ru" flow-id="flow-1" base-url="/flows" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>
        `);
        await waitUntil(() => host._status === 'ready' && !!blockElement(host, 'conversation')?.querySelector('flow-ui-conversation'), 'composer');
        const root = conversationOf(host);
        const field = composerField(root);
        const send = sendButton(root);
        host.sendText = async () => { throw new Error('offline'); };
        typeComposer(field, 'Мой вопрос');
        await elementUpdated(root);
        send.click();
        await waitUntil(() => !!shadow(root).querySelector('[role="alert"]'), 'missing delivery error');
        expect(field.value).to.equal('Мой вопрос');
        host.sendText = async () => {
            await elementUpdated(root);
            typeComposer(field, 'Следующий вопрос');
            throw new Error('offline');
        };
        send.click();
        await elementUpdated(root);
        await waitUntil(() => !!shadow(root).querySelector('[role="alert"]'), 'missing retry error');
        expect(field.value).to.equal('Следующий вопрос');
    });

    it('пустая отправка берёт общую непрозрачность и не уходит', async () => {
        const muted = document.createElement('span');
        muted.id = 'muted';
        muted.style.display = 'none';
        muted.style.opacity = 'var(--opacity-disabled)';
        document.body.appendChild(muted);
        const host = await fixture<TestEl>(html`
            <platform-flow-ui locale="ru" flow-id="flow-1" base-url="/flows" style="display:block;width:640px;height:560px;" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>
        `);
        await waitUntil(() => host._status === 'ready', 'flow ui ready', { timeout: 5000 });
        await waitUntil(
            () => {
                const block = blockElement(host, 'conversation');
                if (!(block instanceof HTMLElement)) return false;
                const element = block.querySelector('flow-ui-conversation');
                return element instanceof HTMLElement && element.shadowRoot?.querySelector('button.icon-btn.send') instanceof HTMLButtonElement;
            },
            'conversation composer',
            { timeout: 5000 },
        );

        const mutedOpacity = getComputedStyle(muted).opacity;
        const root = conversationOf(host);
        const send = sendButton(root);
        const field = composerField(root);
        const card = composerCard(root);
        await waitUntil(() => getComputedStyle(send).opacity === mutedOpacity, 'send faded', { timeout: 1000 });

        expect(send.disabled).to.equal(true);
        expect(send.getAttribute('aria-label')).to.equal('Отправить');
        expect(getComputedStyle(send).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(send).cursor).to.equal('default');
        const actionHeight = getComputedStyle(document.documentElement).getPropertyValue('--flow-ui-action-height').trim();
        expect(getComputedStyle(send).width).to.equal(actionHeight);
        expect(getComputedStyle(send).height).to.equal(actionHeight);
        expect(field.placeholder).to.equal('Напишите сообщение');
        expect(field.readOnly).to.equal(false);
        expect(shadow(root).querySelector('button.composer-voice-session')).to.equal(null);
        expect(shadow(root).querySelector('input[type=file]')).to.equal(null);
        const prompt = shadow(root).querySelector('.fu-prompts button');
        if (!(prompt instanceof HTMLButtonElement)) throw new Error('suggested prompt required');
        expect(prompt.disabled).to.equal(false);
        expect(prompt.textContent).to.equal('Что умеешь?');
        expect(getComputedStyle(card).paddingTop).to.equal('10px');
        expect(getComputedStyle(card).paddingRight).to.equal('12px');
        expect(getComputedStyle(card).paddingBottom).to.equal('10px');
        expect(getComputedStyle(card).paddingLeft).to.equal('16px');
        expect(shadow(root).querySelector('.greeting-title')?.textContent).to.equal('Лара');

        await shoot(card, DISABLED_SHOT);

        send.click();
        field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        expect(field.value).to.equal('');
        expect(send.disabled).to.equal(true);

        typeComposer(field, '   ');
        await elementUpdated(root);
        expect(sendButton(root).disabled).to.equal(true);
        expect(getComputedStyle(sendButton(root)).opacity).to.equal(mutedOpacity);

        typeComposer(field, 'Привет');
        await elementUpdated(root);
        await waitUntil(() => getComputedStyle(sendButton(root)).opacity === '1', 'send enabled', { timeout: 1000 });
        const enabled = sendButton(root);
        expect(enabled.disabled).to.equal(false);
        expect(getComputedStyle(enabled).opacity).to.equal('1');
        expect(composerField(root).value).to.equal('Привет');
        await shoot(composerCard(root), ENABLED_SHOT);

        typeComposer(field, '');
        await elementUpdated(root);
        await waitUntil(() => getComputedStyle(sendButton(root)).opacity === mutedOpacity, 'send faded again', { timeout: 1000 });
        expect(sendButton(root).disabled).to.equal(true);

        host.editing = true;
        await elementUpdated(host);
        await waitUntil(() => {
            const block = blockElement(host, 'conversation');
            return block instanceof HTMLElement && block.querySelector('flow-ui-conversation') instanceof HTMLElement;
        }, 'editing conversation', { timeout: 3000 });
        const editingRoot = conversationOf(host);
        typeComposer(composerField(editingRoot), 'Привет');
        await elementUpdated(editingRoot);
        const editingSend = sendButton(editingRoot);
        expect(editingSend.disabled).to.equal(true);
        expect(getComputedStyle(editingSend).opacity).to.equal(mutedOpacity);
        editingSend.click();
        expect(composerField(editingRoot).value).to.equal('Привет');
    });
});
