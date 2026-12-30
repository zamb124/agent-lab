/**
 * Подпись секции поддержки на общем трекинге.
 * Пустая форма, кривой адрес, слишком длинное письмо и пустой ящик поддержки.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { setPlatformBrandBootstrap } from '@platform/lib/utils/platform-brand.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { accountDeletionOp } from '@platform/lib/events/resources/account-deletion.resource.js';
import { publicSiteBundleOp } from '../../../../apps/frontend/ui/events/resources/public-site.resource.js';
import { cookieConsentSlice } from '../../../../apps/frontend/ui/events/resources/cookie-consent.resource.js';
import '../../../../apps/frontend/ui/pages/support-page.js';

const SHOT_SECTIONS = '/tmp/support-section-labels.png';
const SHOT_SUBJECT = '/tmp/support-section-subject-error.png';
const SHOT_EMPTY_MAIL = '/tmp/support-section-empty-mail.png';

type SupportPageEl = HTMLElement & { requestUpdate: () => Promise<unknown> };

function seedFrontend() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, frontend: frontendEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'frontend' },
        { source: 'system' },
    );
}

function page(): SupportPageEl {
    const el = document.querySelector('support-page');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('support page required');
    }
    return el as SupportPageEl;
}

function labels(): HTMLElement[] {
    return [...page().shadowRoot!.querySelectorAll('.marketing-content-section-label')]
        .filter((el): el is HTMLElement => el instanceof HTMLElement);
}

function fields(): HTMLElement[] {
    return [...page().shadowRoot!.querySelectorAll('platform-field')]
        .filter((el): el is HTMLElement => el instanceof HTMLElement);
}

function setField(index: number, value: string) {
    const field = fields()[index];
    if (field === undefined) throw new Error(`support field ${index} required`);
    field.dispatchEvent(new CustomEvent('change', { detail: { value }, bubbles: true, composed: true }));
}

function form(): HTMLFormElement {
    const el = page().shadowRoot?.querySelector('form');
    if (!(el instanceof HTMLFormElement)) throw new Error('support form required');
    return el;
}

function status(): HTMLElement {
    const el = page().shadowRoot?.querySelector('.marketing-form-status');
    if (!(el instanceof HTMLElement)) throw new Error('support status required');
    return el;
}

function mailLink(): HTMLAnchorElement {
    const el = page().shadowRoot?.querySelector('.marketing-contact-link');
    if (!(el instanceof HTMLAnchorElement)) throw new Error('support mail link required');
    return el;
}

async function shoot(path: string, target: HTMLElement) {
    const top = target.getBoundingClientRect().top;
    if (top < 0 || top > window.innerHeight - 120) {
        window.scrollTo(0, window.scrollY + top - 24);
        await elementUpdated(page());
    }
    const box = target.getBoundingClientRect();
    if (box.width < 200 || box.height < 40 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`support clip ${box.width}x${box.height} at ${box.top}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: Math.min(box.width, 860),
        height: box.height,
    });
}

describe('support section label tracking', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [publicSiteBundleOp, cookieConsentSlice, accountDeletionOp] });
        setDefaultI18nNamespace('frontend');
        seedFrontend();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 1600 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    it('keeps the complete draft selectable when email or clipboard access is unavailable', async () => {
        await fixture<TestEl>(html`<support-page></support-page>`);
        seedFrontend();
        await elementUpdated(page());
        await waitUntil(() => page().shadowRoot?.textContent?.includes('Draft an email') === true);
        const root = page().shadowRoot!;
        const copies: unknown[] = [];
        getPlatformBus().subscribeAny(event => {
            if (event.type === CoreEvents.UI_CLIPBOARD_COPY_REQUESTED) copies.push(event.payload);
        });
        expect(root.querySelector('.manual')).to.equal(null);
        const long = 'Длинное обращение '.repeat(60).trim();
        setField(0, 'reply@example.test');
        setField(1, 'Support & details');
        setField(2, long);
        form().requestSubmit();
        await elementUpdated(page());
        expect(status().classList.contains('is-error')).to.equal(true);
        const preview = root.querySelector<HTMLDetailsElement>('.manual')!;
        preview.querySelector('summary')!.click();
        const draft = preview.querySelector('pre')!;
        expect(preview.open).to.equal(true);
        expect(getComputedStyle(draft).userSelect).to.equal('text');
        const text = `Support & details\n\nReply-To contact: reply@example.test\n\n${long}`;
        expect(draft.textContent).to.equal(text);
        const copy = root.querySelector('.copy-draft')?.shadowRoot?.querySelector('button');
        if (!(copy instanceof HTMLButtonElement)) throw new Error('copy button missing');
        expect(copy.getAttribute('aria-label')).to.equal(frontendEn.support_page.copy_draft);
        expect(copy.disabled).to.equal(false);
        copy.click();
        await elementUpdated(page());
        expect(copies[0]).to.include({text, error_i18n_key:'support_page.copy_failed'});
        expect(draft.textContent).to.equal(text);
        setField(0, '');
        setField(2, '<b>Retry</b>');
        await elementUpdated(page());
        expect(status().textContent?.trim()).to.equal('');
        expect(draft.querySelector('b')).to.equal(null);
        copy.click();
        expect(copies[1]).to.include({text:'Support & details\n\n<b>Retry</b>'});
        setField(2, '');
        await elementUpdated(page());
        expect(root.querySelector('.manual')).to.equal(null);
        expect(copy.disabled).to.equal(true);
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('подписи секций на общем трекинге, форма честно отказывает', async () => {
        const stage = await fixture<TestEl>(html`
            <div>
                <span id="probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);"></span>
                <support-page></support-page>
            </div>
        `);
        const probe = document.querySelector('#probe');
        if (!(probe instanceof HTMLElement)) throw new Error('support probe required');
        seedFrontend();
        await elementUpdated(page());
        await waitUntil(
            () => page().shadowRoot?.textContent?.includes('Email') === true
                && page().shadowRoot?.textContent?.includes('Draft an email') === true
                && page().shadowRoot?.textContent?.includes('support@linnex.io') === true,
            'support page rendered',
            { timeout: 4000 },
        );

        const sectionLabels = labels();
        expect(sectionLabels.map((el) => el.textContent?.trim())).to.deep.equal(['Email', 'Draft an email']);
        for (const label of sectionLabels) {
            expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
            expect(getComputedStyle(label).fontSize).to.equal(getComputedStyle(probe).fontSize);
            expect(getComputedStyle(label).fontWeight).to.equal(getComputedStyle(probe).fontWeight);
        }
        expect(mailLink().getAttribute('href')).to.equal('mailto:support@linnex.io');
        expect(page().shadowRoot?.textContent).to.include('Open draft in email app');
        const guides = [...(page().shadowRoot?.querySelectorAll<HTMLAnchorElement>('.marketing-content-aside-link') ?? [])];
        expect(guides.map(link => link.pathname + link.hash)).to.include.members([
            '/documentation/en/scenarios/flows/create-first-agent/', '/en/#costs',
        ]);
        const emailPanel = sectionLabels[0]?.closest('section');
        if (!(emailPanel instanceof HTMLElement)) throw new Error('email panel required');
        await shoot(SHOT_SECTIONS, emailPanel);

        setField(1, '   ');
        setField(2, '   ');
        const chat = page().shadowRoot?.querySelector<HTMLAnchorElement>('a.support-chat');
        expect(chat?.pathname).to.equal('/sync/support');
        expect(chat?.rel).to.equal('noopener noreferrer');
        expect(chat?.target).to.equal('_blank');
        expect(chat?.getAttribute('aria-label')).to.equal('Sign in to chat with support');
        const open = page().shadowRoot?.querySelector('.open-draft')?.shadowRoot?.querySelector('button');
        if (!(open instanceof HTMLButtonElement)) throw new Error('open draft button required');
        open.click();
        await elementUpdated(page());
        expect(status().textContent?.trim()).to.equal('Please enter a subject.');
        expect(status().classList.contains('is-error')).to.equal(true);

        setField(1, 'Printer is down');
        form().requestSubmit();
        await elementUpdated(page());
        expect(status().textContent?.trim()).to.equal('Please enter a message.');

        setField(2, 'The kitchen printer stopped after lunch.');
        setField(0, 'not-an-email');
        form().requestSubmit();
        await elementUpdated(page());
        expect(status().textContent?.trim()).to.equal('Enter a valid email or leave the field empty.');

        setField(0, '');
        setField(2, 'Длинное обращение '.repeat(60));
        form().requestSubmit();
        await elementUpdated(page());
        expect(status().textContent?.trim()).to.equal(frontendEn.support_page.err_too_long);
        expect(status().classList.contains('is-error')).to.equal(true);

        setField(1, '');
        setField(2, 'The kitchen printer stopped after lunch.');
        form().requestSubmit();
        await elementUpdated(page());
        expect(status().textContent?.trim()).to.equal('Please enter a subject.');
        const formPanel = sectionLabels[1]?.closest('section');
        if (!(formPanel instanceof HTMLElement)) throw new Error('form panel required');
        await shoot(SHOT_SUBJECT, formPanel);

        setPlatformBrandBootstrap({
            isProduction: false,
            baseDomain: 'localhost',
            portSuffix: ':8002',
            protocol: 'http',
            platformName: 'Linnex',
            supportEmail: '',
            logoPath: '/static/core/assets/service_logos/frontend_logo.svg',
            apexOrigin: 'http://localhost:8002/',
            supportedDomains: ['localhost'],
            modelsProductName: 'Linnex Local Models',
            voiceProductName: 'Linnex Voice',
            llmsDisplayLabel: 'Linnex LLMs',
            flowsProductLabel: 'Linnex Flows',
        });
        await page().requestUpdate();
        await elementUpdated(page());
        expect(page().shadowRoot?.querySelector('a[href^="mailto:"]')).to.equal(null);
        expect(page().shadowRoot?.textContent).to.include('No support address is configured.');
        form().requestSubmit();
        await elementUpdated(page());
        expect(status().textContent).to.include('No support address is configured.');
        const emptyPanel = labels()[0]?.closest('section');
        if (!(emptyPanel instanceof HTMLElement)) throw new Error('empty mail panel required');
        await shoot(SHOT_EMPTY_MAIL, emptyPanel);
        void stage;
    });
});
