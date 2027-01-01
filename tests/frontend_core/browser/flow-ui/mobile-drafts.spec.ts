import { elementUpdated, expect, fixture, fixtureCleanup, html } from '../helpers/render.js';
import theme from '../../../../core/frontend/static/lib/flow-ui/shell/tokens.css?standalone';
import { qs, shadow } from '../helpers/dom.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import type { FlowUIConversation } from '@platform/lib/flow-ui/components/flow-ui-conversation.js';
import { storageGet } from '@platform/lib/utils/platform-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { clearMobileDrafts, MobileDrafts } from '@platform/lib/utils/mobile-drafts.js';

describe('текст мобильного диалога в хранилище браузера', () => {
    const owner = 'company/user/agent/branch';
    const key = JSON.stringify(['case', 'message']);
    const message = (text: string, missingFiles = 0) => ({ text, files: [], missingFiles });

    beforeEach(clearMobileDrafts);
    afterEach(clearMobileDrafts);
    afterEach(fixtureCleanup);

    it('возвращает текст только в исходную беседу и оставляет файл в исходном окне', () => {
        const first = new MobileDrafts(owner);
        const file = new File(['текст'], 'письмо.txt');
        first.set(key, { ...message('Мой ответ'), files: [file] });
        expect(first.get(key)?.files[0]).to.equal(file);
        for (const scope of ['other/user/agent/branch', 'company/other/agent/branch',
            'company/user/other/branch', 'company/user/agent/other']) {
            expect(new MobileDrafts(scope).get(key)).to.equal(undefined);
        }
        const restored = new MobileDrafts(owner);
        expect(restored.get(JSON.stringify(['other', 'message']))).to.equal(undefined);
        expect(restored.get(JSON.stringify(['case', 'other']))).to.equal(undefined);
        expect(restored.get(key)).to.deep.equal(message('Мой ответ', 1));
        restored.delete(key);
        expect(first.get(key)).to.equal(undefined);
    });

    it('сохраняет напоминание даже без текста, не записывает имя, содержимое и тип файла', () => {
        const first = new MobileDrafts(owner);
        const file = new File(['secret-body'], 'private.txt', { type: 'text/plain' });
        first.set(key, { ...message(''), files: [file] });
        expect(new MobileDrafts(owner).get(key)).to.deep.equal(message('', 1));
        const raw = storageGet(platformStorageKey('core', 'flow_ui.mobile_drafts'));
        expect(raw).to.be.a('string');
        for (const value of [file.name, file.type, 'secret-body']) expect(raw).not.to.contain(value);
        clearMobileDrafts();
        expect(first.get(key)).to.equal(undefined);
        expect(new MobileDrafts(owner).get(key)).to.equal(undefined);
    });

    it('не возвращает старый файл после замены в другом окне с тем же текстом и количеством', () => {
        const first = new MobileDrafts(owner);
        const second = new MobileDrafts(owner);
        const draft = message('Чек');
        first.set(key, { ...draft, files: [new File(['a'], 'receipt.pdf')] });
        second.set(key, { ...draft, files: [new File(['b'], 'receipt.pdf')] });
        expect(first.get(key)).to.deep.equal(message('Чек', 1));
        expect(second.get(key)?.files).to.have.length(1);
    });

    async function openChat(locale: string, files = true) {
        const host = new PlatformFlowUI();
        host.locale = locale;
        host.conversationDrafts = new MobileDrafts(owner);
        host.store.setInterface({
            document: { start_page_id: 'main', pages: [{ page_id: 'main', blocks: [] }] },
            capabilities: { files, voice: false, cancel: false },
        });
        host.store.resetContext('case');
        const chat = await fixture<FlowUIConversation>(html`<flow-ui-conversation .host=${host}
            .blockId=${'message'}></flow-ui-conversation>`);
        const root = shadow(chat);
        const field = qs<HTMLTextAreaElement>(root, 'textarea');
        const send = qs<HTMLButtonElement>(root, 'button.send');
        const pick = async (...files: File[]) => {
            const input = qs<HTMLInputElement>(root, 'input[type=file]');
            const transfer = new DataTransfer();
            for (const file of files) transfer.items.add(file);
            input.files = transfer.files;
            input.dispatchEvent(new Event('change'));
            await elementUpdated(chat);
            expect(input.files).to.have.length(0);
        };
        return { host, chat, root, field, send, pick };
    }

    it('сохраняет размер файла и кнопку удаления в узком редакторе', async () => {
        const { root, chat, pick } = await openChat('ru');
        // Standalone embed on a page with conflicting variables and no Linnex stylesheet.
        const sheet = new CSSStyleSheet();
        sheet.replaceSync(theme);
        root.adoptedStyleSheets = [sheet, ...root.adoptedStyleSheets];
        chat.parentElement!.style.cssText = '--radius-full: 1px; --inline-action-size: 4px;';
        chat.style.width = '280px';
        const name = 'Соглашение_о_сотрудничестве_с_приложениями_финальная_версия.pdf';
        await pick(new File(['pdf'], name));
        const chip = qs(root, '.composer-file-chip');
        const label = qs(chip, '.file-name');
        const size = qs(chip, '.file-size');
        const remove = qs(chip, 'button');
        const touch = matchMedia('(pointer: coarse), (hover: none)').matches;
        expect(getComputedStyle(chip).borderRadius).to.equal('9999px');
        expect(chip.scrollWidth).to.equal(chip.clientWidth);
        expect(chip.offsetHeight).to.equal(touch ? 50 : 36);
        expect(label.title).to.equal(name);
        expect(label.scrollWidth).to.be.greaterThan(label.clientWidth);
        expect(size.offsetWidth).to.be.greaterThan(0);
        expect(remove.getBoundingClientRect().left - size.getBoundingClientRect().right).to.be.at.least(4);
        expect(remove.offsetWidth).to.equal(touch ? 48 : 24);
        expect(remove.offsetHeight).to.equal(remove.offsetWidth);
        remove.click();
        await elementUpdated(chat);
        expect(root.querySelector('.composer-file-chip')).to.equal(null);
    });

    it('при отправке снимает фокус только с открытой экранной клавиатурой', async () => {
        const { host, root, field, chat, send } = await openChat('ru');
        const sent: string[] = [];
        host.sendText = async text => { sent.push(text); };
        const page = document.documentElement;
        try {
            for (const keyboard of [false, true]) {
                if (keyboard) page.dataset.keyboardVisual = '1';
                field.focus();
                field.value = keyboard ? 'Телефон' : 'Ноутбук';
                field.dispatchEvent(new InputEvent('input'));
                await elementUpdated(chat);
                send.click();
                await elementUpdated(chat);
                expect(root.activeElement).to.equal(keyboard ? null : field);
            }
            expect(sent).to.deep.equal(['Ноутбук', 'Телефон']);
        } finally {
            delete page.dataset.keyboardVisual;
        }
    });

    it('без текста и сети сохраняет предупреждение, отказ очищает черновик без отправки', async () => {
        const first = await openChat('ru');
        await first.pick(new File(['one'], 'a.txt'));
        first.chat.remove();
        const { host, chat, root, field, send } = await openChat('ru');
        host.store.setOffline(true);
        await elementUpdated(chat);
        expect(root.querySelector('.offline-note')).to.equal(null);
        expect(qs(root, '#missing-files').textContent).to.contain('1');
        expect(send.disabled).to.equal(true);
        qs<HTMLButtonElement>(root, '.attachment-note button').click();
        await elementUpdated(chat);
        expect(root.activeElement).to.equal(field);
        expect(root.querySelector('#missing-files')).to.equal(null);
        expect(new MobileDrafts(owner).get(key)).to.equal(undefined);
        host.store.setOffline(false);
        await elementUpdated(chat);
        expect(send.disabled).to.equal(true);
        expect(host.store.pending).to.equal(null);
        expect(host.store.error).to.equal(null);
    });

    it('смена компании в открытом чате не переносит текст, локальный файл и напоминание', async () => {
        const { host, chat, root, field, send, pick } = await openChat('ru');
        field.value = 'Аванс';
        field.dispatchEvent(new InputEvent('input'));
        await pick(new File(['a'], 'private.txt'));
        host.conversationDrafts = new MobileDrafts('other/user/agent/branch');
        host.store.resetContext('case');
        await elementUpdated(chat);
        expect(field.value).to.equal('');
        expect(root.querySelector('.composer-file-chip, #missing-files')).to.equal(null);
        expect(send.disabled).to.equal(true);
        host.conversationDrafts = new MobileDrafts(owner);
        host.store.resetContext('case');
        await elementUpdated(chat);
        expect(field.value).to.equal('Аванс');
        expect(root.querySelector('.composer-file-chip')).to.equal(null);
        expect(qs(root, '#missing-files').textContent).to.contain('1');
        expect(send.disabled).to.equal(true);
    });

    it('после открытия блокирует Enter и кнопку до выбора всех файлов или явного отказа', async () => {
        const first = await openChat('ru');
        first.field.value = 'Два чека';
        first.field.dispatchEvent(new InputEvent('input'));
        const file = new File(['receipt'], 'receipt.pdf');
        await first.pick(file, new File(['bill'], 'bill.pdf'));
        expect(first.send.disabled).to.equal(false);
        first.chat.remove();
        const { host, root, field, chat, send, pick } = await openChat('ru');
        expect(field.value).to.equal('Два чека');
        expect(send.disabled).to.equal(true);
        expect(qs(root, '#missing-files').textContent).to.contain('2');
        expect(field.getAttribute('aria-describedby')).to.equal('missing-files');
        field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
        await elementUpdated(chat);
        expect(field.value).to.equal('Два чека');
        expect(root.querySelector('[role=alert]')).to.equal(null);
        expect(host.store.pending).to.equal(null);
        expect(host.store.error).to.equal(null);
        await pick();
        expect(send.disabled).to.equal(true);
        await pick(file);
        expect(qs(root, '#missing-files').textContent).to.contain('1');
        expect(send.disabled).to.equal(true);
        expect(new MobileDrafts(owner).get(key)).to.deep.equal(message('Два чека', 2));
        await pick(new File(['bill'], 'bill.pdf'));
        expect(send.disabled).to.equal(false);
        expect(root.querySelector('#missing-files')).to.equal(null);
        expect(root.querySelectorAll('.composer-file-chip')).to.have.length(2);
    });

    it('оставляет явный выход без вложений даже когда агент больше не принимает файлы', async () => {
        new MobileDrafts(owner).set(key, { ...message('Reply'), files: [new File(['a'], 'a.txt')] });
        const { root, field, chat, send } = await openChat('en', false);
        expect(root.querySelector('input[type=file]')).to.equal(null);
        expect(qs(root, '#missing-files').textContent).to.contain('unavailable');
        field.value = 'Edited';
        field.dispatchEvent(new InputEvent('input'));
        await elementUpdated(chat);
        expect(new MobileDrafts(owner).get(key)).to.deep.equal(message('Edited', 1));
        qs<HTMLButtonElement>(root, '.attachment-note button').click();
        await elementUpdated(chat);
        expect(send.disabled).to.equal(false);
        expect(field.hasAttribute('aria-describedby')).to.equal(false);
        expect(new MobileDrafts(owner).get(key)).to.deep.equal(message('Edited'));
    });

    it('после возврата видит более свежий ввод из другого окна того же диалога', () => {
        const first = new MobileDrafts(owner);
        first.set(key, message('Первое сообщение'));
        const second = new MobileDrafts(owner);
        second.set(key, message('Продолжение'));
        expect(first.get(key)).to.deep.equal(message('Продолжение'));
    });

    it('выход отзывает старый доступ даже при запоздалом завершении отправки', () => {
        const previous = new MobileDrafts(owner);
        previous.set(key, message('До выхода'));
        clearMobileDrafts();
        expect(previous.get(key)).to.equal(undefined);
        previous.set(key, message('Поздний отказ'));
        const next = new MobileDrafts(owner);
        expect(next.get(key)).to.equal(undefined);
        next.set(key, message('После входа'));
        previous.delete(key);
        expect(next.get(key)).to.deep.equal(message('После входа'));
        expect(previous.get(key)).to.equal(undefined);
    });

    it('сохраняет последние 24 текста, удаление последнего не завершает сеанс', () => {
        const drafts = new MobileDrafts(owner);
        drafts.set(key, message('Первый'));
        drafts.delete(key);
        for (let i = 0; i < 25; i++) drafts.set(String(i), message(String(i)));
        expect(drafts.get('0')).to.equal(undefined);
        for (let i = 1; i < 25; i++) expect(new MobileDrafts(owner).get(String(i))).to.deep.equal(message(String(i)));
    });
});
