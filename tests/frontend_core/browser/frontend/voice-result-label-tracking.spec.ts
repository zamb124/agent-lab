/**
 * Подписи результата проверки произношения на общем трекинге.
 * Текст меняется, не меняется, пустой и длинный без пробелов.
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

const SHOT_CHANGED = '/tmp/voice-test-result-changed.png';
const SHOT_SAME = '/tmp/voice-test-result-same.png';
const SHOT_EMPTY = '/tmp/voice-test-result-empty.png';

const LONG_TOKEN = 'Хуманитик' + 'автоматизация'.repeat(12);

type VoicePage = HTMLElement & {
    _activeTab: string;
    _testText: string;
    _testResult: { original: string; transformed: string; changed: boolean } | null;
    requestUpdate: () => Promise<unknown>;
};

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

function page(): VoicePage {
    const el = document.querySelector('frontend-company-voice-providers-page');
    if (!(el instanceof HTMLElement)) throw new Error('voice providers page required');
    return el as VoicePage;
}

function resultCard(): HTMLElement {
    const el = page().shadowRoot?.querySelector('.test-result');
    if (!(el instanceof HTMLElement)) throw new Error('pronunciation result required');
    return el;
}

async function shoot(path: string) {
    const card = resultCard();
    const top = card.getBoundingClientRect().top;
    if (top < 8 || top > 40) {
        window.scrollTo(0, window.scrollY + top - 16);
        await elementUpdated(page());
    }
    const box = card.getBoundingClientRect();
    if (box.width < 200 || box.height < 40 || box.top < 0 || box.bottom > window.innerHeight) {
        throw new Error(`voice result clip ${box.width}x${box.height} at ${box.top}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('voice pronunciation result labels', function () {
    this.timeout(30_000);

    const realFetch = window.fetch;
    beforeEach(async () => {
        window.fetch = voiceSettingsFetch(realFetch);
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
        await setViewport({ width: 1100, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        window.fetch = realFetch;
        fixtureCleanup();
    });

    it('подписи результата на общем трекинге, пустой и длинный текст остаются в карточке', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="width:760px;">
                <span id="probe" style="display:none;font-size:var(--text-xs);font-weight:var(--font-semibold);letter-spacing:var(--tracking-wide);"></span>
                <span id="success" style="display:none;border-color:var(--success);"></span>
                <frontend-company-voice-providers-page></frontend-company-voice-providers-page>
            </div>
        `);
        const probe = document.querySelector('#probe');
        const success = document.querySelector('#success');
        if (!(probe instanceof HTMLElement) || !(success instanceof HTMLElement)) {
            throw new Error('voice result probes required');
        }
        seedFrontend();
        await elementUpdated(page());
        await waitUntil(() => (page().shadowRoot?.textContent ?? '').includes('Pronunciation'), 'voice tabs ready', { timeout: 4000 });
        const tab = [...page().shadowRoot!.querySelectorAll('button')].find((el) => el.textContent?.includes('Pronunciation'));
        if (!(tab instanceof HTMLButtonElement)) throw new Error('pronunciation tab required');
        tab.click();
        await elementUpdated(page());

        const testButton = () => {
            const button = [...page().shadowRoot!.querySelectorAll('glass-button')]
                .find((el) => el.textContent?.includes('Test'));
            if (!(button instanceof HTMLElement)) throw new Error('test button required');
            return button;
        };
        expect(testButton().hasAttribute('disabled')).to.equal(true);
        page()._testText = '   ';
        await page().requestUpdate();
        await elementUpdated(page());
        expect(testButton().hasAttribute('disabled')).to.equal(false);

        page()._testResult = {
            original: 'Хуманитик',
            transformed: LONG_TOKEN,
            changed: true,
        };
        await page().requestUpdate();
        await elementUpdated(page());
        await waitUntil(() => (page().shadowRoot?.textContent ?? '').includes('Original'), 'result labels ready', { timeout: 4000 });

        const labels = [...resultCard().querySelectorAll('.result-label')];
        expect(labels.map((el) => el.textContent?.trim())).to.deep.equal(['Original', 'After rules applied']);
        for (const label of labels) {
            if (!(label instanceof HTMLElement)) throw new Error('result label required');
            expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);
            expect(getComputedStyle(label).fontSize).to.equal(getComputedStyle(probe).fontSize);
            expect(getComputedStyle(label).fontWeight).to.equal(getComputedStyle(probe).fontWeight);
        }
        expect(resultCard().classList.contains('result-changed')).to.equal(true);
        expect(getComputedStyle(resultCard()).borderTopColor).to.equal(getComputedStyle(success).borderTopColor);
        expect(resultCard().querySelector('.no-change-note')).to.equal(null);
        const transformed = resultCard().querySelectorAll('.result-code')[1];
        if (!(transformed instanceof HTMLElement)) throw new Error('transformed text required');
        expect(transformed.textContent).to.equal(LONG_TOKEN);
        expect(transformed.scrollWidth).to.be.at.most(transformed.clientWidth + 1);
        await shoot(SHOT_CHANGED);

        page()._testResult = {
            original: 'Хуманитик',
            transformed: 'Хуманитик',
            changed: false,
        };
        await page().requestUpdate();
        await elementUpdated(page());
        expect(resultCard().classList.contains('result-changed')).to.equal(false);
        const note = resultCard().querySelector('.no-change-note');
        if (!(note instanceof HTMLElement)) throw new Error('unchanged note required');
        expect(note.textContent).to.contain('Text unchanged — no rules matched');
        await shoot(SHOT_SAME);

        page()._testResult = { original: '', transformed: '', changed: false };
        await page().requestUpdate();
        await elementUpdated(page());
        const codes = [...resultCard().querySelectorAll('.result-code')];
        expect(codes.map((el) => el.textContent)).to.deep.equal(['', '']);
        expect(resultCard().querySelectorAll('.result-label').length).to.equal(2);
        await shoot(SHOT_EMPTY);

        const input = [...page().shadowRoot!.querySelectorAll('platform-field')]
            .find((el) => el.getAttribute('label') === 'Text to test');
        if (!(input instanceof HTMLElement)) throw new Error('test input required');
        input.dispatchEvent(new CustomEvent('change', { detail: { value: 'другое' }, bubbles: true, composed: true }));
        await elementUpdated(page());
        expect(page().shadowRoot?.querySelector('.test-result')).to.equal(null);
        expect(page()._testText).to.equal('другое');
        void stage;
    });
});
