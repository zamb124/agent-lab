import { setViewport } from '@web/test-runner-commands';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import type { ThreadActivity } from '@platform/lib/events/wire/sync.gen.js';
import { elementUpdated, expect, fixture, html, waitUntil } from '../helpers/render.js';
import { qs, qsa, shadow, settleAnimations } from '../helpers/dom.js';
import { shot } from '../helpers/screenshot.js';
import { useChannel } from './channel-fixture.js';

const channelId = 'support';
const viewer = 'customer';
const sent_at = '2026-11-28T15:40:00Z';
const root = {
    message_id: 'question', channel_id: channelId, sender: {user_id: viewer, display_name: 'Алиса'},
    contents: [{type: 'text/plain', data: {body: 'Где скачать отчёт?'}, order: 0}],
    support_thread_id: 'ticket', support_state: 'open', sent_at,
};

function activity(reply_count: number, unread_count = 0, mention_count = 0): ThreadActivity {
    return {
        thread_id: 'ticket', sent_at: new Date().toISOString(), reply_count, unread_count, mention_count,
        unread_message_id: mention_count ? 'mention' : unread_count ? 'first' : null,
    };
}

for (const locale of ['ru', 'en'] as const) {
    describe(`Support thread activity · ${locale}`, () => {
        const channel = useChannel({channelId, locale, failure: 'offline', pending: 'read', unread: 0, messages: [root]});
        afterEach(() => { delete document.documentElement.dataset.theme; });

        for (const [width, theme] of [[320, 'light'], [390, 'dark'], [740, 'light']] as const) {
            it(`keeps questions readable and targets the first personal mention · ${width}px ${theme}`, async () => {
                document.documentElement.dataset.theme = theme;
                await setViewport({width, height: 900});
                const bus = getPlatformBus();
                const thread = (body: string, summary: ThreadActivity | null, state: string, own = true) => html`
                    <sync-message-bubble .message=${{
                        ...root, contents: [{type: 'text/plain', data: {body}, order: 0}],
                        support_state: state, thread_activity: summary,
                    }} .myUserId=${own ? viewer : 'colleague'}></sync-message-bubble>`;
                const stage = await fixture<HTMLElement>(html`
                    <section style="padding:16px;background:var(--bg-primary);display:grid;gap:12px;font-family:var(--font-sans)">
                        ${thread('Когда будет обновление?', null, 'open', false)}
                        ${thread('Где скачать отчёт?', activity(2), 'done')}
                        ${thread('Как пригласить коллег?', activity(11, 3), 'in_progress', false)}
                        ${thread('Нужна помощь с доступом', activity(21, 2, 1), 'in_progress')}
                    </section>`);
                const bubbles = qsa(stage, 'sync-message-bubble');
                await Promise.all(bubbles.map(bubble => elementUpdated(bubble)));
                await settleAnimations(stage);
                const buttons = bubbles.map(bubble => qs<HTMLButtonElement>(shadow(bubble), '.question-replies'));
                for (const button of buttons) {
                    const bubble = button.closest('.bubble');
                    expect(bubble, 'the reply action belongs to the message').to.exist;
                    expect(bubble!.querySelectorAll('.question-replies')).to.have.length(1);
                    expect(bubble!.querySelector('.tail-row .question-state')).to.exist;
                    expect(button.querySelector('.question-state')).to.equal(null);
                    expect(button.getBoundingClientRect().top).to.be.greaterThan(qs(bubble!, '.tail-row').getBoundingClientRect().bottom);
                    expect(button.getBoundingClientRect().bottom).to.be.at.most(bubble!.getBoundingClientRect().bottom);
                    expect(bubble!.getBoundingClientRect().left).to.be.at.least(0);
                    expect(button.scrollWidth).to.be.at.most(button.clientWidth + 1);
                    expect(button.getBoundingClientRect().height).to.be.at.least(44);
                    expect(button.getBoundingClientRect().right).to.be.at.most(width);
                }
                const [empty, read, unread, mention] = buttons;
                expect(empty!.querySelector('time')).to.equal(null);
                expect(read!.querySelector('.new-reply')).to.equal(null);
                expect(read!.textContent).to.contain(locale === 'ru' ? '2 ответа' : '2 replies');
                expect(qs(read!, 'time').title).to.contain(locale === 'ru' ? 'Последний ответ' : 'Last reply');
                expect(unread!.textContent).to.contain(locale === 'ru' ? '11 ответов' : '11 replies');
                expect(qs(unread!, '.new-reply').textContent).to.equal('3');
                expect(unread!.querySelector('.reply-mention')).to.equal(null);
                expect(mention!.textContent).to.contain(locale === 'ru' ? '21 ответ' : '21 replies');
                expect(mention!.getAttribute('aria-label')).to.contain(locale === 'ru' ? 'Вас упомянули' : 'You were mentioned');
                expect(qs(mention!, '.mention-mark').textContent).to.equal('@');
                expect(qs(mention!, '.reply-mention').textContent).to.contain(locale === 'ru' ? 'Вас упомянули' : 'You were mentioned');
                await shot(stage, `/tmp/sync-thread-${locale}-${theme}-${width}.png`);
                mention!.click();
                expect(bus.getState().syncThreads).to.include({selectedThreadId: 'ticket', selectedReplyId: 'mention'});
                unread!.click();
                expect(bus.getState().syncThreads).to.include({selectedReplyId: 'first'});
                read!.click();
                expect(bus.getState().syncThreads).to.include({selectedReplyId: null});
            });
        }

        it('shows the addressed reply in a long thread without acknowledging the unseen end', async () => {
            const bus = getPlatformBus();
            bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: viewer, company_id: 'acme', name: 'Alice'}});
            const receipts: unknown[] = [];
            const transport = platformWs.request;
            const items = Array.from({length: 40}, (_, i) => ({
                channel_id: channelId, message_id: i === 4 ? 'mention' : 'reply-' + i,
                thread_id: 'ticket', sent_at: `2026-11-28T15:41:${String(i).padStart(2, '0')}Z`,
                sender: {user_id: 'operator', display_name: 'Staff'},
                contents: [{type: 'text/plain', data: {body: i === 4 ? '@customer' : 'Reply ' + i}, order: 0}],
            }));
            platformWs.request = async command => {
                if (command.type === 'sync/messages/list_requested') return {
                    items: [{...root, thread_activity: activity(40, 40, 1)}], next_cursor: null, has_more: false,
                };
                if (command.type === 'sync/messages/list_thread_requested') return {items, total: items.length};
                if (command.type === 'sync/channels/mark_read_requested') {
                    if (isPlainRecord(command.payload) && command.payload.thread_id) receipts.push(command.payload);
                    return {};
                }
                return transport(command);
            };
            const { root: page, list } = await channel.mount();
            await waitUntil(() => !!shadow(list).querySelector('sync-message-bubble'));
            qs(shadow(qs(shadow(list), 'sync-message-bubble')), '.question-replies').click();
            const drawer = shadow(qs(page, 'sync-thread-drawer'));
            await waitUntil(() => !!drawer.querySelector('sync-message-list'));
            const replies = shadow(qs(drawer, 'sync-message-list'));
            await waitUntil(() => !!replies.querySelector('[data-id="mention"][data-flash]'));
            const scroll = qs(replies, '.scroll');
            const target = qs(replies, '[data-id="mention"]');
            await waitUntil(() => target.getBoundingClientRect().top >= scroll.getBoundingClientRect().top
                && target.getBoundingClientRect().bottom <= scroll.getBoundingClientRect().bottom);
            await settleAnimations(scroll);
            expect(receipts).to.be.empty;
            scroll.scrollTop = scroll.scrollHeight;
            await waitUntil(() => receipts.length === 1);
            expect(receipts[0]).to.include({thread_id: 'ticket', through_message_id: 'reply-39'});
        });

        it('offers the visible cross-company author and submits only the selected person once', async () => {
            const bus = getPlatformBus();
            bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'operator', company_id: 'system', name: 'Leo'}});
            const { root: page, list } = await channel.mount();
            await waitUntil(() => !!shadow(list).querySelector('sync-message-bubble'));
            const composer = shadow(qs(page, 'sync-message-composer'));
            const textarea = qs<HTMLTextAreaElement>(composer, 'textarea');
            const send: unknown[] = [];
            const transport = platformWs.request;
            platformWs.request = async command => {
                if (command.type === 'sync/channels/typing_requested') return {};
                if (command.type !== 'sync/messages/send_requested') return transport(command);
                send.push(command.payload);
                return {...root, message_id: 'answer', sender: {user_id: 'operator'}};
            };
            const type = (text: string) => {
                textarea.value = text;
                textarea.dispatchEvent(new Event('input', {bubbles: true}));
            };
            type('test@customer');
            await elementUpdated(composer.host);
            expect(composer.querySelector('.mention-popup')).to.equal(null);
            type('@Али');
            await waitUntil(() => !!composer.querySelector('.mention-popup .item'));
            qs(composer, '.mention-popup .item').click();
            await elementUpdated(composer.host);
            expect(textarea.value).to.contain('@customer');
            type(textarea.value + '@customer @operator @unknown');
            await elementUpdated(composer.host);
            qs(composer, '.send').click();
            await waitUntil(() => send.length === 1);
            expect(send[0]).to.have.nested.property('body.contents[0].data.mentions').deep.equal(['customer']);
        });
    });
}
