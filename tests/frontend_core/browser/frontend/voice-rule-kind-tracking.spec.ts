/**
 * Бейджи вида правила произношения: общий размер, три вида,
 * выключенное правило, длинный шаблон и пустой список.
 */

import { voiceSettingsFetch } from './voice-settings-fixture.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import frontendEn from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { companyVoiceProvidersCatalogLoadOp } from '@platform/lib/events/resources/voice-providers-catalog.resource.js';
import {
    companyVoiceProvidersLoadOp,
    companyVoiceProvidersUpsertOp,
    companyVoiceProvidersRemoveOp,
} from '@platform/lib/events/resources/voice-company-providers.resource.js';
import {
    companyPronunciationRulesLoadOp,
    companyPronunciationRuleCreateOp,
    companyPronunciationRuleUpdateOp,
    companyPronunciationRuleDeleteOp,
    companyPronunciationRuleTestOp,
} from '@platform/lib/events/resources/voice-company-pronunciation-rules.resource.js';
import '../../../../apps/frontend/ui/pages/company-voice-providers/company-voice-providers-page.js';

const SHOT_LIST = '/tmp/voice-rule-kinds.png';
const SHOT_EDIT = '/tmp/voice-rule-editing.png';
const SHOT_EMPTY = '/tmp/voice-rules-empty.png';
const SHOT_NARROW = '/tmp/voice-rule-narrow.png';

const LONG_PATTERN = '(?i)автоматизация'.repeat(8);

type RuleItem = {
    pronunciation_rule_id: string;
    kind: 'alias' | 'regex' | 'stress';
    pattern: string;
    replacement: string;
    language: string | null;
    enabled: boolean;
};

const RULES: RuleItem[] = [
    {
        pronunciation_rule_id: 'rule_alias',
        kind: 'alias',
        pattern: 'Хуманитик',
        replacement: 'Хьюманитик',
        language: 'ru',
        enabled: true,
    },
    {
        pronunciation_rule_id: 'rule_regex',
        kind: 'regex',
        pattern: LONG_PATTERN,
        replacement: 'платформа',
        language: null,
        enabled: true,
    },
    {
        pronunciation_rule_id: 'rule_stress',
        kind: 'stress',
        pattern: 'касса',
        replacement: 'ка+сса',
        language: 'en',
        enabled: false,
    },
];

const realFetch = window.fetch;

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

function seedCompany() {
    getPlatformBus().dispatch(
        CoreEvents.AUTH_LOGIN_SUCCEEDED,
        { user: { user_id: 'u-1', company_id: 'co_1', name: 'Анна Соколова' } },
        { source: 'local' },
    );
}

function stubRules(items: RuleItem[]) {
    const settings = voiceSettingsFetch(realFetch);
    window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
        if (url.includes('/pronunciation-rules') && !url.includes('/test')) {
            return new Response(JSON.stringify({ items }), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            });
        }
        return settings(input, init);
    };
}

function page(): HTMLElement {
    const el = document.querySelector('frontend-company-voice-providers-page');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('voice providers page required');
    }
    return el;
}

function ruleRow(pattern: string): HTMLElement {
    const row = [...page().shadowRoot!.querySelectorAll('.rule-item')].find((el) => el.textContent?.includes(pattern));
    if (!(row instanceof HTMLElement)) throw new Error(`rule row ${pattern} required`);
    return row;
}

async function shoot(path: string, target: HTMLElement) {
    const top = target.getBoundingClientRect().top;
    if (top < 8 || top > 48) {
        window.scrollTo(0, window.scrollY + top - 16);
        await elementUpdated(page());
    }
    const box = target.getBoundingClientRect();
    if (box.width < 180 || box.height < 40 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`rule clip ${box.width}x${box.height} at ${box.top}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

async function openPronunciation() {
    await waitUntil(
        () => (page().shadowRoot?.textContent ?? '').includes('Pronunciation'),
        'voice tabs ready',
        { timeout: 4000 },
    );
    const tab = [...page().shadowRoot!.querySelectorAll('button')].find((el) => el.textContent?.includes('Pronunciation'));
    if (!(tab instanceof HTMLButtonElement)) throw new Error('pronunciation tab required');
    tab.click();
    await elementUpdated(page());
}

describe('voice rule kind badges', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({
            factories: [
                companyVoiceProvidersCatalogLoadOp,
                companyVoiceProvidersLoadOp,
                companyVoiceProvidersUpsertOp,
                companyVoiceProvidersRemoveOp,
                companyPronunciationRulesLoadOp,
                companyPronunciationRuleCreateOp,
                companyPronunciationRuleUpdateOp,
                companyPronunciationRuleDeleteOp,
                companyPronunciationRuleTestOp,
            ],
        });
        setDefaultI18nNamespace('frontend');
        seedFrontend();
        seedCompany();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 980 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        window.fetch = realFetch;
        fixtureCleanup();
    });

    it('три вида, выключенное правило и длинный шаблон', async () => {
        stubRules(RULES);
        const stage = await fixture<TestEl>(html`
            <div style="width:760px;">
                <span id="size" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);"></span>
                <span id="pad" style="display:none;min-height:var(--badge-min-height);padding-inline:var(--space-2);"></span>
                <span id="info" style="display:none;color:var(--text-blue);background:var(--info-bg);"></span>
                <span id="warn" style="display:none;color:var(--warning);background:var(--warning-bg);"></span>
                <span id="ok" style="display:none;color:var(--success);background:var(--success-bg);"></span>
                <span id="accent" style="display:none;color:var(--accent);background:var(--accent-subtle);"></span>
                <span id="muted" style="display:none;opacity:var(--opacity-disabled);"></span>
                <frontend-company-voice-providers-page></frontend-company-voice-providers-page>
            </div>
        `);
        seedFrontend();
        await openPronunciation();
        await waitUntil(
            () => (page().shadowRoot?.textContent ?? '').includes('Хуманитик'),
            'rules rendered',
            { timeout: 4000 },
        );
        const size = document.querySelector('#size');
        const pad = document.querySelector('#pad');
        const info = document.querySelector('#info');
        const warn = document.querySelector('#warn');
        const ok = document.querySelector('#ok');
        const accent = document.querySelector('#accent');
        const muted = document.querySelector('#muted');
        if (!(size instanceof HTMLElement) || !(pad instanceof HTMLElement) || !(info instanceof HTMLElement)
            || !(warn instanceof HTMLElement) || !(ok instanceof HTMLElement) || !(accent instanceof HTMLElement)
            || !(muted instanceof HTMLElement)) {
            throw new Error('rule probes required');
        }

        const count = page().shadowRoot?.querySelector('.tab-count');
        if (!(count instanceof HTMLElement)) throw new Error('rule count required');
        expect(count.textContent?.trim()).to.equal('3');
        expect(getComputedStyle(count).fontSize).to.equal(getComputedStyle(size).fontSize);
        expect(getComputedStyle(count).color).to.equal(getComputedStyle(accent).color);
        expect(getComputedStyle(count).backgroundColor).to.equal(getComputedStyle(accent).backgroundColor);

        const alias = ruleRow('Хуманитик');
        const regex = ruleRow(LONG_PATTERN.slice(0, 12));
        const stress = ruleRow('касса');
        const badgeOf = (row: HTMLElement) => {
            const badge = row.querySelector('.kind-badge');
            if (!(badge instanceof HTMLElement)) throw new Error('kind badge required');
            return badge;
        };
        const aliasBadge = badgeOf(alias);
        const regexBadge = badgeOf(regex);
        const stressBadge = badgeOf(stress);
        expect(aliasBadge.textContent).to.contain('alias');
        expect(regexBadge.textContent).to.contain('regex');
        expect(stressBadge.textContent).to.contain('stress');
        for (const badge of [aliasBadge, regexBadge, stressBadge]) {
            expect(getComputedStyle(badge).fontSize).to.equal(getComputedStyle(size).fontSize);
            expect(getComputedStyle(badge).fontWeight).to.equal(getComputedStyle(size).fontWeight);
            expect(getComputedStyle(badge).minHeight).to.equal(getComputedStyle(pad).minHeight);
            expect(badge.offsetHeight).to.equal(count.offsetHeight);
            expect(badge.offsetHeight).to.equal(20);
            expect(getComputedStyle(badge).paddingLeft).to.equal(getComputedStyle(pad).paddingLeft);
        }
        expect(getComputedStyle(aliasBadge).color).to.equal(getComputedStyle(info).color);
        expect(getComputedStyle(aliasBadge).backgroundColor).to.equal(getComputedStyle(info).backgroundColor);
        expect(getComputedStyle(regexBadge).color).to.equal(getComputedStyle(warn).color);
        expect(getComputedStyle(stressBadge).color).to.equal(getComputedStyle(ok).color);
        expect(getComputedStyle(alias).opacity).to.equal('1');
        expect(getComputedStyle(stress).opacity).to.equal(getComputedStyle(muted).opacity);
        for (const row of [alias, stress]) {
            const language = row.querySelector<HTMLElement>('.rule-lang')!;
            expect(language.offsetHeight).to.equal(badgeOf(row).offsetHeight);
            expect(getComputedStyle(language).borderRadius).to.equal(getComputedStyle(badgeOf(row)).borderRadius);
        }
        expect(alias.querySelector('.rule-lang')?.textContent?.trim()).to.equal('ru');
        expect(regex.querySelector('.rule-lang')).to.equal(null);
        expect(stress.querySelector('.rule-lang')?.textContent?.trim()).to.equal('en');
        const longPattern = regex.querySelector('.rule-pattern');
        if (!(longPattern instanceof HTMLElement)) throw new Error('long pattern required');
        expect(getComputedStyle(longPattern).textOverflow).to.equal('ellipsis');
        expect(longPattern.scrollWidth).to.be.greaterThan(longPattern.clientWidth);
        expect(regex.getBoundingClientRect().width).to.be.at.most(760);

        const listCard = page().shadowRoot?.querySelector('.rules-list')?.closest('.pron-card');
        if (!(listCard instanceof HTMLElement)) throw new Error('rules card required');
        await shoot(SHOT_LIST, listCard);

        const edit = alias.querySelector('glass-button[title="Edit"]');
        if (!(edit instanceof HTMLElement)) throw new Error('edit button required');
        edit.click();
        await elementUpdated(page());
        expect(ruleRow('Хуманитик').classList.contains('rule-editing')).to.equal(true);
        const edits = [...page().shadowRoot!.querySelectorAll('glass-button[title="Edit"]')];
        expect(edits.length).to.equal(3);
        for (const button of edits) {
            expect(button.hasAttribute('disabled')).to.equal(true);
        }
        await shoot(SHOT_EDIT, listCard);
        void stage;
    });

    it('пустой список не рисует счётчик', async () => {
        stubRules([]);
        await fixture<TestEl>(html`
            <div style="width:760px;">
                <frontend-company-voice-providers-page></frontend-company-voice-providers-page>
            </div>
        `);
        seedFrontend();
        await openPronunciation();
        const emptySelector = '.pron-card platform-empty-state:not([loading])';
        await waitUntil(
            () => page().shadowRoot?.querySelector(emptySelector) instanceof HTMLElement,
            'empty rules ready',
            { timeout: 4000 },
        );
        expect(page().shadowRoot?.querySelector('.tab-count')).to.equal(null);
        expect(page().shadowRoot?.querySelector('.rule-item')).to.equal(null);
        const empty = page().shadowRoot?.querySelector(emptySelector);
        if (!(empty instanceof HTMLElement)) throw new Error('empty rules state required');
        expect(empty.getAttribute('title')).to.contain('No pronunciation rules');
        const card = empty.closest('.pron-card');
        if (!(card instanceof HTMLElement)) throw new Error('empty rules card required');
        await shoot(SHOT_EMPTY, card);
    });

    it('на узкой колонке длинный шаблон обрезается внутри строки', async () => {
        await setViewport({ width: 480, height: 900 });
        stubRules(RULES);
        await fixture<TestEl>(html`
            <div style="width:420px;">
                <frontend-company-voice-providers-page></frontend-company-voice-providers-page>
            </div>
        `);
        seedFrontend();
        await openPronunciation();
        await waitUntil(
            () => (page().shadowRoot?.textContent ?? '').includes('regex'),
            'narrow rules ready',
            { timeout: 4000 },
        );
        const regex = ruleRow('(?i)');
        const pattern = regex.querySelector('.rule-pattern');
        if (!(pattern instanceof HTMLElement)) throw new Error('narrow pattern required');
        expect(pattern.scrollWidth).to.be.greaterThan(pattern.clientWidth);
        expect(regex.getBoundingClientRect().width).to.be.at.most(420);
        const card = regex.closest('.pron-card');
        if (!(card instanceof HTMLElement)) throw new Error('narrow rules card required');
        await shoot(SHOT_NARROW, card);
    });
});
