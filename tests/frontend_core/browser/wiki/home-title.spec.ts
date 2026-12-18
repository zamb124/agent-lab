/**
 * Стартовый экран wiki: тот же заголовок и тот же отступ, что у острова.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import wikiRu from '../../../../core/i18n/translations/ru/wiki.json' with { type: 'json' };
import wikiEn from '../../../../core/i18n/translations/en/wiki.json' with { type: 'json' };
import { wikiPagesResource, wikiPageCreateOp } from '../../../../apps/wiki/ui/events/resources/pages.resource.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '../../../../apps/wiki/ui/pages/wiki-home-page.js';
import { inset, metrics, titleOf } from '../helpers/page-header.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/wiki-home-title.png';
const TITLE = 'Knowledge base';
const realRequest = platformWs.request;

function seedWiki(locale: 'en' | 'ru' = 'en') {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations[locale];
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale, bundle: { ...previous, wiki: locale === 'en' ? wikiEn : wikiRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale, default_namespace: 'wiki' },
        { source: 'system' },
    );
}

describe('wiki home title', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('wiki');
        platformWs.request = (opts) => {
            if (opts.type === 'wiki/pages/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 });
            }
            return Promise.reject(new Error(`unexpected command ${opts.type}`));
        };
        bootstrapTestBus({ factories: [wikiPagesResource, wikiPageCreateOp] });
        seedWiki();
        await ensureTokensLoaded();
        await setViewport({ width: 1400, height: 700 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        document.documentElement.removeAttribute('data-theme');
        fixtureCleanup();
    });

    for (const { width, locale, theme } of [
        { width: 390, locale: 'ru', theme: 'dark' },
        { width: 1440, locale: 'ru', theme: 'light' },
        { width: 320, locale: 'en', theme: 'light' },
        { width: 1024, locale: 'en', theme: 'dark' },
    ] as const) {
        it(`стартовая страница и примеры открываются без дублей при ширине ${width}`, async () => {
            await setViewport({ width, height: 844 });
            document.documentElement.dataset.theme = theme;
            seedWiki(locale);
            const titles = locale === 'ru'
                ? ['Добро пожаловать в «Север»', 'Первая неделя в команде', 'Паспорт проекта «Маяк»', 'Итоги встречи по запуску']
                : ['Welcome to Acme', 'Your first week', 'Project brief · Beacon', 'Meeting notes · Pilot launch'];
            const items = titles.map((title, index) => ({
                title, wiki_page_id: `wpg_${index}`, root_page_id: 'wpg_0', namespace: 'default',
                is_start_page: index === 0, parent_page_id: index === 0 ? null : 'wpg_0',
                updated_at: '2026-01-01T00:00:00Z', last_edited_by_user_id: 'owner',
            }));
            platformWs.request = () => Promise.resolve({ items, namespace: 'default' });
            const home = await fixture<TestEl>(html`<wiki-home-page style="height:640px"></wiki-home-page>`);
            home._pages.load();
            const root = shadow(home);
            await waitUntil(() => root.querySelectorAll('[data-wiki-home-page]').length === 4);
            const buttons = [...root.querySelectorAll('button[data-wiki-home-page]')];
            buttons.forEach((button, index) => expect(button.textContent).to.contain(titles[index]));
            expect(home.scrollWidth).to.equal(home.clientWidth);
            expect(root.querySelector('.recent')).to.equal(null);
            let opened = '';
            home.navigate = (route: string, params: { pageId: string }) => { opened = route + '/' + params.pageId; };
            qs<HTMLButtonElement>(root, '[data-wiki-home-page="wpg_2"]').click();
            expect(opened).to.equal('wiki_page/wpg_2');
            await executeServerCommand('review-screenshot', {
                path: `/tmp/wiki-start-${width}.png`, x: 0, y: 0, width, height: 640,
            });
        });
    }

    it('база знаний стоит тем же заголовком и с тем же отступом, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island id="island" style="display:block;width:520px;height:280px;">
                    <page-header id="header" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-island id="home-island" padding="none" style="display:block;width:520px;height:420px;">
                    <wiki-home-page id="home"></wiki-home-page>
                </platform-island>
            </div>
        `);
        seedWiki();
        await waitUntil(
            () => titleOf('#header').textContent === TITLE && titleOf('#home').textContent === TITLE,
            'titles ready',
            { timeout: 4000 },
        );
        seedWiki();

        const header = metrics(titleOf('#header'));
        const home = metrics(titleOf('#home'));
        expect(home.size).to.equal(header.size);
        expect(home.weight).to.equal(header.weight);
        expect(home.tracking).to.equal(header.tracking);
        expect(inset(titleOf('#home'), '#home-island')).to.equal(inset(titleOf('#header'), '#island'));
        expect(inset(titleOf('#home'), '#home-island')).to.be.greaterThan(0);

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
