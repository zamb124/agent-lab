/**
 * Лента conversation / hero / identity на холсте ``<platform-flow-ui editing>``.
 */

import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import '@platform/lib/flow-ui/components/platform-flow-ui.js';
import { blockElement, pageRenderRoot } from '@platform/lib/flow-ui/editor/selection.js';
import {q, qs, shadow, type TestEl} from '../helpers/dom.js';

const CHAT_DOCUMENT = {
    start_page_id: 'main',
    pages: [
        {
            page_id: 'main',
            title: 'Chat',
            blocks: [
                { block_id: 'agent-identity', type: 'agent_identity', visible_when: null, title: '', image_url: '' },
                {
                    block_id: 'conversation',
                    type: 'conversation',
                    visible_when: null,
                    settings: {
                        greeting: 'Hello! How can I help?',
                        suggested_prompts: ['What can you do?'],
                        placeholder: 'Ask anything…',
                        show_reasoning: false,
                        tool_calls: 'compact',
                        show_activity: true,
                        show_skill_loads: true,
                        show_reflection: true,
                        errors: 'generic',
                        show_run_trace: false,
                        show_trace_actions: false,
                        show_browser_previews: true,
                        show_files_panel: true,
                        allow_cancel: true,
                        allow_voice: true,
                    },
                },
            ],
        },
    ],
};

function conversationEl(host: TestEl) {
    return blockElement(host, 'conversation')?.querySelector('flow-ui-conversation') ?? null;
}

describe('flow-ui conversation surface', () => {
    afterEach(() => fixtureCleanup());

    it('explains an access refusal without exposing internal HTTP diagnostics', async () => {
        const error = Object.assign(new Error('flow-ui: interface HTTP 403'), { status: 403 });
        const boundary = await fixture<TestEl>(html`<flow-ui-error-boundary locale="ru" .error=${error}></flow-ui-error-boundary>`);
        const message = qs(shadow(boundary), '[role="alert"]').textContent;
        expect(message).to.include('владельца агента');
        expect(message).not.to.include('HTTP');
    });

    it('centers identity, greeting hero and composer on the editing canvas', async () => {
        const element = await fixture<TestEl>(html`<platform-flow-ui editing locale="en" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>`);
        await waitUntil(() => conversationEl(element)?.shadowRoot?.querySelector('.greeting') !== null, 'conversation did not render');
        element.store.setInterface({
            document: CHAT_DOCUMENT,
            flow_identity: { title: 'Lara', image_url: null },
            viewer: { can_edit_flow: true, can_interact: true, can_share: false, auth_mode: 'platform' },
            capabilities: { cancel: false, files: false, voice: false },
            look: null,
            flow_id: 'flow-1',
            branch_id: 'default',
        });
        await elementUpdated(element);
        await waitUntil(() => {
            const identity = blockElement(element, 'agent-identity');
            return identity?.querySelector('.fu-identity .title')?.textContent === 'Lara';
        }, 'identity title fallback did not render');

        const identity = blockElement(element, 'agent-identity');
        expect(qs(identity!, 'img').getAttribute('src')).to.contain('linnex_spinner_logo.png');
        const identityPad = parseFloat(getComputedStyle(identity!).paddingLeft);
        expect(identityPad).to.be.at.least(16);

        const page = qs(pageRenderRoot(element)!, '.page');
        expect(page.getAttribute('data-fill')).to.equal('true');

        const conversation = conversationEl(element);
        const root = shadow(conversation!);
        const greeting = qs(root!, '.greeting');
        expect(getComputedStyle(greeting).justifyItems).to.equal('center');
        expect(getComputedStyle(greeting).textAlign).to.equal('center');
        expect(qs(root!, '.greeting-mark').getAttribute('src')).to.contain('linnex_spinner_logo.png');
        expect(qs(root!, '.greeting-title').textContent).to.equal('Lara');
        expect(qs(greeting!, 'p').textContent).to.equal('Hello! How can I help?');
        expect(qs(root!, '.fu-prompts button').textContent).to.equal('What can you do?');
        expect(q(root!, 'textarea[data-canon="composer"]')).to.not.equal(null);
        expect(qs(root!, 'button.icon-btn.send').getAttribute('aria-label')).to.equal('Send');
        expect(q(root!, 'button.composer-voice-session')).to.not.equal(null);
        expect(conversation!.hasAttribute('editing')).to.equal(true);
        expect(getComputedStyle(qs(root!, '.task-feed')).overflow).to.equal('visible');
        expect(conversation!.scrollHeight).to.be.at.most(conversation!.clientHeight + 2);
        const convBox = conversation!.getBoundingClientRect();
        const markBox = qs(root!, '.greeting-mark').getBoundingClientRect();
        const composerBox = qs(root!, '.composer').getBoundingClientRect();
        expect(markBox.height).to.be.at.least(48);
        expect(markBox.top).to.be.at.least(convBox.top - 1);
        expect(markBox.bottom).to.be.at.most(convBox.bottom + 1);
        expect(composerBox.height).to.be.greaterThan(24);
        expect(composerBox.bottom).to.be.at.most(convBox.bottom + 1);
    });

    it('keeps video, identity and conversation stacked without clipping on the editing canvas', async () => {
        const document = {
            ...CHAT_DOCUMENT,
            pages: [{
                ...CHAT_DOCUMENT.pages[0]!,
                blocks: [
                    CHAT_DOCUMENT!.pages[0]!.blocks[0]!,
                    { block_id: 'intro', type: 'video', visible_when: null, url: 'https://example.com/intro.mp4' },
                    CHAT_DOCUMENT!.pages[0]!.blocks[1]!,
                ],
            }],
        };
        const element = await fixture<TestEl>(html`<platform-flow-ui editing locale="en" .initialDocument=${document}></platform-flow-ui>`);
        await waitUntil(() => conversationEl(element)?.shadowRoot?.querySelector('.composer') !== null, 'conversation did not render');
        const identity = blockElement(element, 'agent-identity');
        const video = blockElement(element, 'intro');
        const conversation = blockElement(element, 'conversation');
        expect(identity!.getBoundingClientRect().bottom).to.be.at.most(video!.getBoundingClientRect().top + 1);
        expect(video!.getBoundingClientRect().bottom).to.be.at.most(conversation!.getBoundingClientRect().top + 1);
        const feed = qs(shadow(conversationEl(element)!), '.task-feed');
        expect(getComputedStyle(feed).overflow).to.equal('visible');
        expect(conversation!.scrollHeight).to.be.at.most(conversation!.clientHeight + 2);
    });

    for (const summary of [
        { type: 'html', source: '<div style="height:1200px">Results</div>', height: 'auto', fields: [], field: 'result' },
        { type: 'text', markdown: 'Status\n\n'.repeat(90) },
    ]) it(`keeps a tall ${summary.type} result above a visible chat and scrolls it independently`, async () => {
        const [identity, conversation] = CHAT_DOCUMENT.pages[0]!.blocks;
        const page = {
            ...CHAT_DOCUMENT.pages[0]!,
            blocks: [
                identity,
                { block_id: 'result', visible_when: null, ...summary },
                conversation,
            ],
        };
        const host = await fixture<TestEl>(html`<platform-flow-ui editing locale="en" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>`);
        await waitUntil(() => conversationEl(host) !== null, 'chat did not load');
        const live = await fixture<TestEl>(html`<flow-ui-page style="height:600px" .host=${host} .page=${page}></flow-ui-page>`);
        const root = shadow(live);
        const result = qs(root, `[data-block-type="${summary.type}"]`);
        await waitUntil(() => result.scrollHeight > 1000, 'results did not resize');
        expect(qs(root, '.page').getAttribute('data-fill')).to.equal('true');
        expect(getComputedStyle(result).overflowY).to.equal('auto');
        expect(result.clientHeight).to.be.within(1, 240);
        expect(qs(root, '[data-block-type="conversation"]').clientHeight).to.be.greaterThan(300);
    });

    it('does not fill the viewport when an html block follows the conversation', async () => {
        const document = {
            ...CHAT_DOCUMENT,
            pages: [{
                ...CHAT_DOCUMENT.pages[0]!,
                blocks: [
                    ...CHAT_DOCUMENT!.pages[0]!.blocks,
                    { block_id: 'card', type: 'html', visible_when: null, source: '<p>hello</p>', height: 'auto', fields: [], field: 'card' },
                ],
            }],
        };
        const element = await fixture<TestEl>(html`<platform-flow-ui editing locale="en" .initialDocument=${document}></platform-flow-ui>`);
        await waitUntil(() => conversationEl(element) !== null && pageRenderRoot(element)?.querySelector('.page') !== null, 'page did not render');
        expect(qs(pageRenderRoot(element)!, '.page').getAttribute('data-fill')).to.equal('false');
        expect(blockElement(element, 'card')).to.not.equal(null);
    });

    it('keeps the user bubble on the right after a local pending turn', async () => {
        const element = await fixture<TestEl>(html`<platform-flow-ui editing locale="en" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>`);
        await waitUntil(() => conversationEl(element)?.shadowRoot?.querySelector('.task-feed') !== null, 'feed did not render');
        element.store.setPending({ text: 'pending-hello', files: [], messageId: 'pending-1' });
        const conversation = conversationEl(element);
        await waitUntil(() => q(shadow(conversation!), '.bubble.user') !== null, 'user bubble did not appear');
        const root = shadow(conversation!);
        const bubble = qs(root, '.bubble.user');
        expect(bubble.textContent).to.equal('pending-hello');
        const feed = qs<HTMLElement>(root, '.task-feed');
        const padding = getComputedStyle(feed);
        const innerLeft = feed.getBoundingClientRect().left + feed.clientLeft;
        const contentLeft = innerLeft + parseFloat(padding.paddingLeft);
        const contentRight = innerLeft + feed.clientWidth - parseFloat(padding.paddingRight);
        const box = bubble.getBoundingClientRect();
        expect(box.width).to.be.greaterThan(0);
        expect(box.left).to.be.greaterThan(contentLeft + 1);
        expect(box.right).to.be.closeTo(contentRight, 1);
        expect(q(root, '.greeting')).to.equal(null);
        expect(conversation!.hasAttribute('data-empty')).to.equal(false);
        expect(q(root, '.typing')).to.not.equal(null);
    });

    it('attaches a dropped file in the composer', async () => {
        const element = await fixture<TestEl>(html`<platform-flow-ui editing locale="en" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>`);
        await waitUntil(() => conversationEl(element)?.shadowRoot?.querySelector('.composer') !== null, 'composer did not render');
        const conversation = conversationEl(element)!;
        const root = shadow(conversation);
        const composer = qs(root!, '.composer');
        const transfer = new DataTransfer();
        transfer.items.add(new File(['menu'], 'menu.txt', { type: 'text/plain' }));
        composer.dispatchEvent(new DragEvent('dragenter', { bubbles: true, cancelable: true, dataTransfer: transfer }));
        await elementUpdated(conversation);
        expect(composer.hasAttribute('data-drop-active')).to.equal(true);
        expect(qs(root!, '.composer-drop-hint').textContent).to.equal('Drop files here or browse');
        composer.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: transfer }));
        await elementUpdated(conversation);
        expect(composer.hasAttribute('data-drop-active')).to.equal(false);
        expect(qs(root!, '.composer-file-chip').textContent).to.contain('menu.txt');
    });

    it('leaves text paste to the textarea and attaches each pasted file once', async () => {
        const element = await fixture<TestEl>(html`<platform-flow-ui editing locale="en" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>`);
        await waitUntil(() => !!conversationEl(element)?.shadowRoot?.querySelector('textarea'), 'composer');
        const conversation = conversationEl(element);
        if (!conversation) throw new Error('conversation missing');
        const root = shadow(conversation);
        const field = qs(root, 'textarea');
        const transfer = new DataTransfer();
        const paste = () => field.dispatchEvent(new ClipboardEvent('paste', { clipboardData: transfer, cancelable: true }));
        transfer.setData('text/plain', 'keep the text');
        expect(paste()).to.equal(true);
        transfer.items.add(new File(['one'], 'first.txt'));
        transfer.items.add(new File(['two'], 'second.txt'));
        expect(paste()).to.equal(false);
        await elementUpdated(conversation);
        const chips = root.querySelectorAll('.composer-file-chip');
        expect(chips.length).to.equal(2);
        expect(chips[0]?.textContent).to.contain('first.txt');
        expect(chips[1]?.textContent).to.contain('second.txt');
    });

    it('reveals a search hit above the latest turns and clears the target on context change', async () => {
        const element = await fixture<TestEl>(html`<platform-flow-ui editing locale="en" .initialDocument=${CHAT_DOCUMENT}></platform-flow-ui>`);
        await waitUntil(() => !!conversationEl(element)?.shadowRoot?.querySelector('.task-feed'), 'feed');
        const loadTurns = (contextId: string) => {
            for (let i = 0; i < 12; i++) {
                const id = 'turn-' + i;
                element.store.applyFrame({ result: { task: {
                    id, contextId, status: { state: 'TASK_STATE_COMPLETED' },
                    history: [{ role: 'ROLE_USER', taskId: id, parts: [{ text: 'Question ' + i }] }],
                    artifacts: [{ artifactId: 'response', name: 'response', parts: [{ text: 'Answer ' + i }] }],
                } } });
            }
        };
        element.store.resetContext('history');
        loadTurns('history');
        const feed = qs<HTMLElement>(shadow(conversationEl(element)!), '.task-feed');
        feed.style.maxHeight = '180px';
        feed.style.overflow = 'auto';
        await waitUntil(() => feed.scrollTop > 0, 'expected initial scroll to latest turn');
        feed.scrollTop -= 32;
        feed.style.maxHeight = '124px';
        // Delayed scroll notification for the previous size must not disable following.
        feed.dispatchEvent(new Event('scroll'));
        await waitUntil(() => feed.scrollHeight - feed.clientHeight - feed.scrollTop < 2, 'last action clipped after resize');
        feed.scrollTop -= 90;
        feed.dispatchEvent(new Event('scroll'));
        const reading = feed.scrollTop;
        feed.style.maxHeight = '100px';
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        expect(feed.scrollTop).to.equal(reading);
        element.store.revealTaskId = 'turn-0';
        element.store.emitChange();
        await waitUntil(() => element.store.revealTaskId === null && feed.scrollTop < 40, 'first turn not revealed');
        feed.style.maxHeight = '180px';
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        expect(feed.scrollTop).to.be.lessThan(40);
        element.store.revealTaskId = 'turn-2';
        element.store.resetContext('new');
        expect(element.store.revealTaskId).to.equal(null);
        // A switch can replace every turn without changing the layout.
        const height = feed.scrollHeight;
        loadTurns('new');
        await elementUpdated(conversationEl(element)!);
        expect(feed.scrollHeight).to.equal(height);
        expect(feed.scrollTop).to.be.greaterThan(0);
        expect(feed.scrollHeight - feed.clientHeight - feed.scrollTop).to.be.lessThan(2);
    });

    it('shows icon-only copy, tracing and logs actions on a settled assistant turn', async () => {
        const document = {
            ...CHAT_DOCUMENT,
            pages: [{
                ...CHAT_DOCUMENT.pages[0]!,
                blocks: [
                    CHAT_DOCUMENT!.pages[0]!.blocks[0]!,
                    {
                        ...CHAT_DOCUMENT!.pages[0]!.blocks[1]!,
                        settings: { ...CHAT_DOCUMENT!.pages[0]!.blocks[1]!.settings, show_trace_actions: true },
                    },
                ],
            }],
        };
        const element = await fixture<TestEl>(html`<platform-flow-ui editing locale="en" .initialDocument=${document}></platform-flow-ui>`);
        await waitUntil(() => conversationEl(element)?.shadowRoot?.querySelector('.task-feed') !== null, 'feed did not render');
        element.store.resetContext('c1');
        element.store.applyFrame({
            result: {
                task: {
                    id: 't1',
                    contextId: 'c1',
                    status: { state: 'TASK_STATE_COMPLETED' },
                    artifacts: [{ artifactId: 'response', name: 'response', parts: [{ text: 'Hello there' }] }],
                    history: [{ role: 'ROLE_USER', taskId: 't1', parts: [{ text: 'hi' }] }],
                },
            },
        });
        await elementUpdated(element);
        const root = shadow(conversationEl(element)!);
        const copy = qs(root!, '.copy-btn');
        const tracing = qs(root!, '.tracing-btn[data-kind="tracing"]');
        const logs = qs(root!, '.tracing-btn[data-kind="logs"]');
        expect(copy, 'copy action').to.exist;
        expect(copy.getAttribute('aria-label')).to.equal('Copy');
        expect(qs(copy!, 'svg.fu-glyph path, svg.fu-glyph rect'), 'copy stroke icon').to.exist;
        expect(copy.textContent.trim()).to.equal('');
        expect(tracing.getAttribute('aria-label')).to.equal('Tracing');
        expect(qs(tracing!, 'svg.fu-glyph path, svg.fu-glyph circle, svg.fu-glyph line'), 'tracing stroke icon').to.exist;
        expect(logs.getAttribute('aria-label')).to.equal('Logs');
        expect(qs(logs!, 'svg.fu-glyph path'), 'logs stroke icon').to.exist;
        const touch = matchMedia('(pointer: coarse), (max-width: 520px)').matches;
        for (const action of [copy, tracing, logs]) {
            const { width, height } = action.getBoundingClientRect();
            expect(width).to.equal(touch ? 48 : 32);
            expect(height).to.equal(width);
            const style = getComputedStyle(action);
            expect(style.borderRadius).to.equal(style.getPropertyValue('--flow-ui-radius-full').trim());
        }
    });
});
