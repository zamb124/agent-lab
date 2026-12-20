import { elementUpdated, expect, fixture, fixtureCleanup, html, nextFrame, waitUntil } from '../helpers/render.js';
import { qs, shadow } from '../helpers/dom.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import type { FlowUIConversation } from '@platform/lib/flow-ui/components/flow-ui-conversation.js';

function operator(mode: string) {
    const host = new PlatformFlowUI();
    host.profile = 'operator_handoff';
    host.locale = 'ru';
    host.interactionPolicy = { mode, can_send: true };
    host.store.setInterface({
        document: { start_page_id: 'main', pages: [{ page_id: 'main', blocks: [] }] },
        capabilities: { files: true, voice: false, cancel: false },
    });
    host.store.resetContext('operator-task');
    return host;
}

describe('поле оператора с лентой и на отдельной странице', () => {
    afterEach(fixtureCleanup);

    it('отмечает только первое видимое доступное поле, даже после смены прав', async () => {
        const name = 'linnex.composer';
        performance.clearMarks(name);
        const marks = () => performance.getEntriesByName(name, 'mark');
        const host = operator('takeover');
        const chat = await fixture<FlowUIConversation>(html`<flow-ui-conversation
            style="display:none" composer-only .host=${host}></flow-ui-conversation>`);
        const root = shadow(chat);
        const input = qs<HTMLTextAreaElement>(root, 'textarea');
        await nextFrame();
        await nextFrame();
        expect(marks()).to.have.length(0);
        host.readonly = true;
        chat.requestUpdate();
        await elementUpdated(chat);
        expect(input.isConnected).to.equal(false);
        chat.style.removeProperty('display');
        await nextFrame();
        expect(marks()).to.have.length(0);
        host.readonly = false;
        chat.requestUpdate();
        await elementUpdated(chat);
        const field = qs<HTMLTextAreaElement>(root, 'textarea');
        expect(field.matches(':read-write')).to.equal(true);
        await waitUntil(() => marks().length === 1);
        expect((marks()[0] as PerformanceMark).detail).to.equal(null);
        field.value = 'private draft';
        field.dispatchEvent(new Event('input'));
        await elementUpdated(chat);
        chat.remove();
        document.body.append(chat);
        try {
            await elementUpdated(chat);
            await nextFrame();
            await nextFrame();
            expect(marks()).to.have.length(1);
        } finally {
            chat.remove();
            performance.clearMarks(name);
        }
    });

    for (const mode of ['single_reply', 'takeover']) {
        for (const standalone of [true, false]) {
            it(`${mode}, отдельное поле ${standalone}: сохраняет текст и файл, проверяет доступ и сеть`, async () => {
                const host = operator(mode);
                const chat = await fixture<FlowUIConversation>(html`<flow-ui-conversation
                    ?composer-only=${standalone} .host=${host}></flow-ui-conversation>`);
                const root = shadow(chat);
                expect(root.querySelectorAll('.task-feed')).to.have.length(standalone ? 0 : 1);
                const field = qs<HTMLTextAreaElement>(root, 'textarea');
                const send = qs<HTMLButtonElement>(root, 'button.send');
                const label = mode === 'single_reply' ? 'Ответить и завершить' : 'Отправить';
                expect(send.getAttribute('aria-label')).to.equal(label);
                if (mode === 'single_reply') expect(send.textContent?.trim()).to.equal(label);
                expect(send.disabled).to.equal(true);
                field.value = 'Ответ специалиста';
                field.dispatchEvent(new Event('input'));
                const input = qs<HTMLInputElement>(root, 'input[type=file]');
                const files = new DataTransfer();
                files.items.add(new File(['123'], 'чек.txt'));
                input.files = files.files;
                input.dispatchEvent(new Event('change'));
                await elementUpdated(chat);
                expect(send.disabled).to.equal(false);
                host.store.setOffline(true);
                await elementUpdated(chat);
                expect(send.disabled).to.equal(true);
                expect(field.readOnly).to.equal(false);
                expect(qs(root, '.offline-note[role=status]').textContent).to.contain('«' + label + '»');
                field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
                await elementUpdated(chat);
                host.store.setOffline(false);
                await elementUpdated(chat);
                expect(field.value).to.equal('Ответ специалиста');
                expect(qs(root, '.composer-file-chip').textContent).to.contain('чек.txt');
                expect(root.querySelector('.offline-note')).to.equal(null);
                expect(send.disabled).to.equal(false);
                host.store.setStreaming(true);
                await elementUpdated(chat);
                expect(send.disabled).to.equal(true);
                host.interactionPolicy = { mode, can_send: false };
                host.store.setStreaming(false);
                await elementUpdated(chat);
                expect(root.querySelector('.composer')).to.equal(null);
            });
        }
    }
});
