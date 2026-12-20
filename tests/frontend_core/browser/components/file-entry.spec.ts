import { sendKeys } from '@web/test-runner-commands';
import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { TEAM_EVENTS } from '@platform/lib/events/reducers/team.js';
import '@platform/lib/components/platform-file-row.js';
import '@platform/lib/components/platform-file-card.js';

describe('Office and file picker actions', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    it('keeps the author profile separate from selection and opening a file', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { id: 'self', raw: {user_id: 'self'} } });
        bus.dispatch(TEAM_EVENTS.MEMBERS_LOADED, {items: [{user_id: 'a', name: 'Alice'}]});
        const commands: string[] = [];
        bus.subscribeType(CoreEvents.UI_MODAL_OPEN, () => { commands.push('profile'); });
        const row = await fixture<TestEl>(html`<platform-file-row file-name="A"
            author-user-id="a" @open=${() => commands.push('select')}
            @activate=${() => commands.push('open')}></platform-file-row>`);
        const author = qs(shadow(row), 'platform-user-chip');
        qs(shadow(author), 'button').click();
        author.dispatchEvent(new MouseEvent('dblclick', {bubbles:true}));
        expect(commands).to.deep.equal(['profile']);
    });

    for (const view of ['row', 'card']) {
        it(`${view}: selection, open, toolbar and folder drop stay independent`, async () => {
            const entry = await fixture<TestEl>(view === 'row' ? html`
                <platform-file-row action="browse" item-kind="catalog" size-label="3" file-name="Reports">
                    <button slot="actions">More</button>
                </platform-file-row>` : html`
                <platform-file-card action="browse" item-kind="catalog" size-label="3" file-name="Reports">
                    <button slot="actions">More</button>
                </platform-file-card>`);
            const root = shadow(entry);
            const events: string[] = [];
            for (const type of ['open','activate','row-dragover','row-drop']) {
                entry.addEventListener(type, () => events.push(type));
            }
            const more = qs(entry, 'button');
            more.click();
            more.dispatchEvent(new MouseEvent('dblclick', {bubbles:true}));
            expect(events).to.be.empty;
            const title = qs(root, 'button.file-name');
            title.focus();
            await sendKeys({press:'Space'});
            await sendKeys({press:'Enter'});
            expect(events).to.deep.equal(['open', 'activate']);
            entry.selected = true;
            await elementUpdated(entry);
            expect(root.activeElement).to.equal(title);
            expect(title.getAttribute('aria-pressed')).to.equal('true');
            const transfer = new DataTransfer();
            const drag = (type: string) => title.dispatchEvent(new DragEvent(type, {
                dataTransfer: transfer, bubbles:true, cancelable:true,
            }));
            expect(drag('dragover')).to.be.false;
            expect(entry.dropTarget).to.be.true;
            expect(drag('drop')).to.be.false;
            expect(entry.dropTarget).to.be.false;
            entry.itemKind = 'file';
            await elementUpdated(entry);
            expect(drag('dragover')).to.be.true;
            expect(events).to.deep.equal(['open', 'activate', 'row-dragover', 'row-drop']);
        });
    }

    it('keeps an upload preview static but the picker operable with Enter', async () => {
        const card = await fixture<TestEl>(html`<platform-file-card action="preview" file-name="Invoice.pdf"></platform-file-card>`);
        const root = shadow(card);
        let selections = 0;
        card.addEventListener('open', () => selections++);
        qs(root, '.card').click();
        expect(root.querySelector('button')).to.equal(null);
        expect(selections).to.equal(0);
        card.setAttribute('action', 'open');
        await elementUpdated(card);
        qs(root, 'button.file-name').focus();
        await sendKeys({press:'Enter'});
        expect(selections).to.equal(1);
    });
});
