import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { FeedScroll } from '@platform/lib/utils/feed-scroll.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';

describe('Прокрутка ленты Flow UI', function () {
    this.timeout(20_000);
    beforeEach(async () => { await ensureTokensLoaded(); });
    afterEach(() => fixtureCleanup());

    async function scrollableChat(count = 1) {
        const host = new PlatformFlowUI();
        host.store.setInterface({
            flow_id: 'chat', branch_id: 'default', look: null,
            viewer: { can_edit_flow: false, can_interact: true, can_share: false, auth_mode: 'platform' },
            capabilities: { cancel: false, files: false, voice: false },
            document: { start_page_id: 'main', pages: [{ page_id: 'main', title: 'Чат', blocks: [] }] },
        });
        const root = await fixture<HTMLElement>(html`
            <flow-ui-conversation style="display:flex;width:min(100%,760px);height:480px" .host=${host}></flow-ui-conversation>
        `);
        const feed = qs<HTMLElement>(shadow(root), '.task-feed');
        const gap = () => feed.scrollHeight - feed.clientHeight - feed.scrollTop;
        const frame = () => new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
        const append = (id: string, lines = 1) => host.store.applyFrame({ result: { task: {
            id, contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
            history: [{ role: 'ROLE_USER', taskId: id, parts: [{ text: 'Вопрос ' + id }] }],
            artifacts: [{ artifactId: 'response', name: 'response', parts: [{ text: 'Строка ответа\n\n'.repeat(lines) }] }],
        } } });
        host.store.resetContext('chat');
        for (let i = 0; i < count; i++) append('history-' + i, count === 1 ? 32 : 1);
        await waitUntil(() => feed.scrollTop > 200 && gap() < 2, 'history must open at the latest message');
        let sent = 0;
        host.sendText = async (text: string) => {
            host.store.setPending({ createdTaskId: 'stream', messageId: String(++sent), text, files: [] });
        };
        const send = async () => {
            const field = qs<HTMLTextAreaElement>(shadow(root), 'textarea');
            field.value = 'Вопрос о проекте. '.repeat(24);
            field.dispatchEvent(new InputEvent('input', { bubbles: true }));
            await elementUpdated(root);
            field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
            await elementUpdated(root);
            expect(shadow(root).querySelector('[data-pending]')).not.to.equal(null);
        };
        return { host, feed, gap, frame, send, append };
    }

    it('плавно доводит отправленное сообщение и растущий ответ до нижнего края', async () => {
        const { host, feed, gap, frame, send, append } = await scrollableChat();
        const start = feed.scrollTop;
        const positions = new Set<number>();
        feed.addEventListener('scroll', () => positions.add(feed.scrollTop));
        await send();
        await waitUntil(() => feed.scrollTop > start && gap() < 2, 'submitted message not followed');
        if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
            expect([...positions].some(y => y > start && y < feed.scrollTop), 'missing intermediate scroll positions').to.equal(true);
        }
        host.store.setPending(null);
        for (let lines = 1; lines <= 12; lines++) {
            append('stream', lines);
            await frame();
        }
        await waitUntil(() => gap() < 2, 'last streamed line was clipped');
    });

    it('оставляет читателя на месте при отправке и возобновляет прокрутку только у конца', async () => {
        const { host, feed, gap, frame, send, append } = await scrollableChat();
        // Slow trackpad movement can deliver several single-pixel scrolls.
        for (let i = 0; i < 5; i++) {
            feed.scrollTop -= 1;
            await frame();
        }
        const reading = feed.scrollTop;
        await send();
        await frame();
        await frame();
        expect(feed.scrollTop).to.equal(reading);
        host.store.setPending(null);
        append('stream', 8);
        await frame();
        await frame();
        expect(feed.scrollTop).to.equal(reading);
        feed.scrollTop = feed.scrollHeight;
        await frame();
        append('stream', 15);
        await frame();
        await waitUntil(() => gap() < 2, 'following did not resume at the bottom');
    });

    it('держит последнюю строку ответа ниже отправленного вопроса после 512 ходов', async () => {
        const { host, feed, gap, frame, send } = await scrollableChat(512);
        const first = qs(feed, '.assistant-response');
        const historyParagraph = first.firstElementChild;
        const start = feed.scrollTop;
        await send();
        const pending = host.store.pending;
        if (!pending?.createdTaskId) throw new Error('expected a new pending turn');
        const { text, messageId, createdTaskId: taskId } = pending;
        const stream = (part: string) => host.store.applyFrame({ result: { artifactUpdate: {
            taskId, contextId: 'chat', append: true,
            artifact: { artifactId: 'response', name: 'response', parts: [{ text: part }] },
        } } });
        const samples: number[] = [];
        let answer = '';
        for (let i = 1; i <= 36; i++) {
            const chunk = i % 3 ? 'Продолжаю. ' : 'Строка ' + i + '\n\n';
            answer += chunk;
            stream(chunk);
            await frame();
            samples.push(feed.scrollTop);
        }
        const last = qs(feed, 'article[data-task-id="stream"]');
        const question = qs(last, '.bubble.user');
        const response = qs(last, '.assistant-response');
        expect(question.textContent).to.equal(text);
        expect(question.getBoundingClientRect().bottom).to.be.at.most(response.getBoundingClientRect().top);
        expect(feed.querySelectorAll('.bubble.user')).to.have.length(513);
        expect(samples.at(-1)).to.be.above(start);
        expect(samples.every((top, index) => !index || top >= samples[index - 1]! - 1), 'moved backwards').to.equal(true);
        host.store.applyFrame({ result: { task: {
            id: taskId, contextId: 'chat', status: { state: 'TASK_STATE_COMPLETED' },
            history: [{ role: 'ROLE_USER', taskId, messageId, parts: [{ text }] }],
            artifacts: [{ artifactId: 'response', name: 'response', parts: [{ text: answer + 'Готово.' }] }],
        } } });
        await frame();
        await waitUntil(() => gap() < 2, 'last line of a long reply not followed', { timeout: 3500 });
        expect(host.store.pending).to.equal(null);
        expect(feed.querySelectorAll('.bubble.user')).to.have.length(513);
        const final = qs(last, '.assistant-response');
        expect(final.textContent).to.contain('Готово.');
        expect(final.getBoundingClientRect().bottom).to.be.at.most(feed.getBoundingClientRect().bottom + 1);
        expect(first.firstElementChild).to.equal(historyParagraph);
    });

    it('точно открывает найденное сообщение вне экрана и сохраняет его при росте ответа', async () => {
        const { host, feed, frame, append } = await scrollableChat(192);
        const turn = qs(feed, 'article[data-task-id="history-35"]');
        const offset = () => turn.getBoundingClientRect().top - feed.getBoundingClientRect().top;
        const height = feed.scrollHeight;
        host.store.revealTaskId = 'history-35';
        host.store.emitChange();
        await frame();
        await frame();
        expect(offset()).to.be.closeTo(12, 1);
        expect(feed.scrollHeight).to.be.closeTo(height, 1);
        append('stream', 14);
        await frame();
        await frame();
        expect(offset()).to.be.closeTo(12, 1);
    });

    it('компенсирует временное сжатие ответа при замене разметки в WKWebView', async () => {
        const feed = await fixture<HTMLElement>(html`
            <div style="height:300px;overflow:auto"><div style="height:1900px"></div></div>
        `);
        const content = qs<HTMLElement>(feed, 'div');
        const scroll = new FeedScroll(feed, content);
        const replaceReply = (height: number) => {
            scroll.beforeRender();
            content.style.height = '600px';
            // Force the intermediate layout that native WebKit can perform
            // between removing the streamed Markdown and inserting the final HTML.
            expect(feed.scrollTop).to.equal(300);
            content.style.height = height + 'px';
            scroll.afterRender();
        };
        try {
            scroll.open(false);
            expect(feed.scrollTop).to.equal(1600);
            replaceReply(1960);
            expect(feed.scrollTop).to.be.at.least(1600);
            await waitUntil(() => feed.scrollTop === 1660, 'stuck at the question after replacement');
            feed.scrollTop = 850;
            feed.dispatchEvent(new Event('scroll'));
            replaceReply(2100);
            await new Promise(resolve => requestAnimationFrame(resolve));
            expect(feed.scrollTop).to.equal(850);
        } finally {
            scroll.disconnect();
        }
    });

    it('вверх во время движения останавливает автопрокрутку до возврата в конец', async () => {
        const { feed, gap, frame, append } = await scrollableChat();
        const start = feed.scrollTop;
        append('stream', 28);
        await waitUntil(() => feed.scrollTop > start + 5, 'scroll never started');
        feed.dispatchEvent(new WheelEvent('wheel', { deltaY: -10 }));
        feed.scrollTop -= 10;
        await frame();
        await frame();
        const reading = feed.scrollTop;
        for (let i = 0; i < 10; i++) {
            append('stream', 30 + i);
            await frame();
        }
        expect(feed.scrollTop).to.be.closeTo(reading, 1);
        expect(gap()).to.be.above(200);
    });
});
