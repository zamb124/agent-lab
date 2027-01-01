/**
 * Доступ к сущности: «Отозвать» на общей непрозрачности, пока отзыв идёт.
 * Без выбранного пользователя выдача не уходит. Без id окно не открывается.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, shadow, type TestEl } from '../helpers/dom.js';
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import { entitiesResource } from '../../../../apps/networkle/ui/events/resources/entities.resource.js';
import { grantsListOp, grantCreateOp, grantRevokeOp } from '../../../../apps/networkle/ui/events/resources/grants.resource.js';
import { teamSearchFacets } from '../../../../apps/networkle/ui/events/resources/team-search.resource.js';
import '@platform/lib/components/platform-modal-stack.js';
import '../../../../apps/networkle/ui/modals/share-modal.js';

const READY_SHOT = '/tmp/share-access-ready.png';
const BUSY_SHOT = '/tmp/share-access-revoke.png';
const GRANT_SHOT = '/tmp/share-access-grant.png';
const realRequest = platformWs.request;

type ShareModal = HTMLElement & {
    entityId: string;
    _subject: string;
    _companyId: string;
    connectedCallback: () => void;
    updateComplete: Promise<boolean>;
};

function isShare(el: Element): el is ShareModal {
    return el instanceof HTMLElement
        && 'entityId' in el
        && typeof el.entityId === 'string'
        && '_subject' in el
        && '_companyId' in el
        && 'connectedCallback' in el
        && typeof el.connectedCallback === 'function'
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

function modal(): ShareModal {
    const el = document.querySelector('networkle-share-modal');
    if (el === null || !isShare(el)) throw new Error('share modal required');
    return el;
}

function revokeButtons(root: ShareModal): HTMLButtonElement[] {
    return [...shadow(root).querySelectorAll('button.revoke-btn')].filter(
        (node): node is HTMLButtonElement => node instanceof HTMLButtonElement,
    );
}

function revokePair(root: ShareModal): [HTMLButtonElement, HTMLButtonElement] {
    const buttons = revokeButtons(root);
    const first = buttons[0];
    const second = buttons[1];
    if (first === undefined || second === undefined) throw new Error('two revoke buttons required');
    return [first, second];
}

function seedNetworkle(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, networkle: networkleRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

async function shoot(el: HTMLElement, path: string): Promise<void> {
    const box = el.getBoundingClientRect();
    const height = Math.min(box.height, window.innerHeight - box.top - 8);
    if (box.width < 280 || height < 160 || box.top < 0) {
        throw new Error(`share clip ${path} ${box.x},${box.y} ${box.width}x${box.height}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('share access opacity', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('networkle');
        bootstrapTestBus({
            factories: [entitiesResource, grantsListOp, grantCreateOp, grantRevokeOp, teamSearchFacets],
        });
        seedNetworkle();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 980 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('отзыв доступа гаснет общей непрозрачностью', async () => {
        let revokes = 0;
        let creates = 0;
        platformWs.request = (opts) => {
            if (opts.type === 'networkle/entities/item_requested') {
                return Promise.resolve({
                    entity_id: 'ent-yard',
                    name: 'Северная верфь',
                    namespace: 'yard',
                    entity_type: 'organization',
                });
            }
            if (opts.type === 'networkle/grants/list_requested') {
                return Promise.resolve({
                    items: [
                        { grant_id: 'grant-public', grant_type: 'public', role: 'viewer' },
                        { grant_id: 'grant-user', grant_type: 'user', role: 'editor', target_user_id: 'user-2' },
                    ],
                    total: 2,
                });
            }
            if (opts.type === 'networkle/grants/remove_requested') {
                revokes += 1;
                return new Promise(() => {});
            }
            if (opts.type === 'networkle/grants/create_requested') {
                creates += 1;
                const payload = opts.payload;
                if (typeof payload !== 'object' || payload === null || !('company_id' in payload) || payload.company_id !== 'cmp-partner') {
                    throw new Error('share create requires company cmp-partner');
                }
                return new Promise(() => {});
            }
            throw new Error(`unexpected share command ${opts.type}`);
        };
        const stack = await fixture<TestEl>(html`
            <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
            <platform-modal-stack></platform-modal-stack>
        `);
        const muted = document.querySelector('#muted');
        if (!(muted instanceof HTMLElement)) throw new Error('share opacity probe required');
        const mutedOpacity = getComputedStyle(muted).opacity;
        getPlatformBus().dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: 'networkle.share',
            props: { entityId: 'ent-yard', skipEnterMotion: true },
        });
        await elementUpdated(stack);
        const root = modal();
        seedNetworkle();
        await elementUpdated(root);
        await waitUntil(() => {
            const text = shadow(root).textContent;
            return text !== null
                && text.includes('Северная верфь')
                && text.includes('Публичный доступ')
                && text.includes('user-2');
        }, 'share grants', { timeout: 3000 });

        const content = shadow(root).querySelector('.modal-content');
        if (!(content instanceof HTMLElement)) throw new Error('share content required');
        expect(getComputedStyle(content).paddingTop).to.equal('16px');
        expect(getComputedStyle(content).paddingLeft).to.equal('16px');
        const ready = revokePair(root);
        expect(ready[0].disabled).to.equal(false);
        expect(ready[1].disabled).to.equal(false);
        expect(ready[0].textContent).to.contain('Отозвать');
        expect(getComputedStyle(ready[0]).opacity).to.equal('1');
        expect(getComputedStyle(ready[1]).opacity).to.equal('1');
        expect(shadow(root).textContent).to.contain('Чтение');
        expect(shadow(root).textContent).to.contain('Редактирование');
        const panel = shadow(root).querySelector('.modal');
        if (!(panel instanceof HTMLElement)) throw new Error('share panel required');
        await shoot(panel, READY_SHOT);
        const subjects = [...shadow(root).querySelectorAll<HTMLButtonElement>('.subject-card')];
        expect(subjects).to.have.length(3);
        expect(shadow(root).querySelector('.subject-cards')?.getAttribute('aria-label')).to.equal('Кому выдать');
        expect(shadow(root).querySelector('.grant-roles')?.getAttribute('aria-label')).to.equal('Роль');
        expect(subjects.map(button => button.getAttribute('aria-pressed'))).to.deep.equal(['false', 'true', 'false']);
        for (const button of subjects) {
            expect(getComputedStyle(button).borderRadius).to.equal('16px');
            expect(button.scrollWidth).to.be.at.most(button.clientWidth);
        }
        const roles = [...shadow(root).querySelectorAll<HTMLButtonElement>('.grant-roles button')];
        expect(roles).to.have.length(3);
        expect(new Set(roles.map(button => button.offsetHeight)).size).to.equal(1);
        roles[1]!.click();
        await elementUpdated(root);
        expect(roles.map(button => button.getAttribute('aria-pressed'))).to.deep.equal(['false', 'true', 'false']);
        roles[0]!.click();
        await elementUpdated(root);
        await setViewport({ width: 390, height: 1000 });
        await waitUntil(() => subjects[0]!.offsetWidth > 300, 'narrow recipient list');
        for (const button of [...subjects, ...roles]) {
            expect(button.scrollWidth).to.be.at.most(button.clientWidth);
            expect(button.getBoundingClientRect().right).to.be.at.most(window.innerWidth);
        }
        await shoot(panel, '/tmp/share-access-mobile.png');
        await setViewport({ width: 1100, height: 980 });
        await waitUntil(() => subjects[0]!.offsetWidth < 200, 'wide recipient list');

        ready[0].click();
        await waitUntil(() => {
            const [first, second] = revokePair(root);
            return first.disabled && second.disabled;
        }, 'revoke busy', { timeout: 3000 });
        const [faded, other] = revokePair(root);
        await waitUntil(() => getComputedStyle(faded).opacity === mutedOpacity, 'revoke fade', { timeout: 3000 });
        expect(revokes).to.equal(1);
        expect(getComputedStyle(faded).cursor).to.equal('not-allowed');
        expect(getComputedStyle(other).opacity).to.equal(mutedOpacity);
        other.click();
        expect(revokes).to.equal(1);
        const submit = shadow(root).querySelector('button.btn-primary');
        if (!(submit instanceof HTMLButtonElement)) throw new Error('share submit required');
        expect(submit.disabled).to.equal(false);
        expect(submit.textContent).to.contain('Выдать доступ');
        await shoot(panel, BUSY_SHOT);

        submit.click();
        await elementUpdated(root);
        expect(shadow(root).textContent).to.contain('Выберите пользователя из списка');
        expect(creates).to.equal(0);
        expect(revokes).to.equal(1);

        const company = [...shadow(root).querySelectorAll('button.subject-card')].find((node) => {
            return node instanceof HTMLButtonElement
                && node.textContent !== null
                && node.textContent.includes('Компания');
        });
        if (!(company instanceof HTMLButtonElement)) throw new Error('company subject required');
        const publicChip = [...shadow(root).querySelectorAll('button.subject-card')].find((node) => {
            return node instanceof HTMLButtonElement
                && node.textContent !== null
                && node.textContent.includes('Публично');
        });
        if (!(publicChip instanceof HTMLButtonElement)) throw new Error('public subject required');
        expect(publicChip.disabled).to.equal(true);
        expect(getComputedStyle(publicChip).opacity).to.equal(mutedOpacity);
        expect(getComputedStyle(publicChip).cursor).to.equal('not-allowed');
        publicChip.click();
        expect(root._subject).to.equal('user');
        company.click();
        await elementUpdated(root);
        expect(root._subject).to.equal('company');
        root._companyId = '   ';
        await elementUpdated(root);
        const issue = shadow(root).querySelector('button.btn-primary');
        if (!(issue instanceof HTMLButtonElement)) throw new Error('share submit required');
        issue.click();
        await elementUpdated(root);
        expect(creates).to.equal(0);
        expect(shadow(root).textContent).to.contain('Укажите ID компании');

        root._companyId = 'cmp-partner';
        await elementUpdated(root);
        const grant = shadow(root).querySelector('button.btn-primary');
        if (!(grant instanceof HTMLButtonElement)) throw new Error('share submit required');
        const ink = document.createElement('span');
        ink.style.display = 'none';
        ink.style.color = 'var(--platform-btn-primary-text)';
        document.body.appendChild(ink);
        expect(getComputedStyle(grant).color).to.equal(getComputedStyle(ink).color);
        expect(grant.disabled).to.equal(false);
        grant.click();
        await waitUntil(() => {
            const button = shadow(root).querySelector('button.btn-primary');
            return button instanceof HTMLButtonElement
                && button.disabled
                && button.textContent !== null
                && button.textContent.includes('Выдаём')
                && getComputedStyle(button).opacity === mutedOpacity;
        }, 'grant busy', { timeout: 3000 });
        expect(creates).to.equal(1);
        expect(getComputedStyle(grant).cursor).to.equal('not-allowed');
        grant.click();
        expect(creates).to.equal(1);
        await shoot(panel, GRANT_SHOT);

        const broken = document.createElement('networkle-share-modal');
        if (!isShare(broken)) throw new Error('share modal required');
        broken.entityId = '';
        let thrown: unknown = null;
        try {
            broken.connectedCallback();
        } catch (error) {
            thrown = error;
        }
        if (!(thrown instanceof Error) || !thrown.message.includes('entityId')) {
            throw new Error('missing entity must throw');
        }
    });
});
