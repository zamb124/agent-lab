import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { PLATFORM_LOCALE_STORAGE_KEY } from '@platform/lib/utils/i18n-initial-locale.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import '@platform/lib/flow-ui/components/flow-ui-files-panel.js';
import '../../../../apps/flows/ui/components/evaluation/flows-evaluation-trace-panel.js';

describe('Боковые панели Flows', () => {
    const initialLocale = localStorage.getItem(PLATFORM_LOCALE_STORAGE_KEY);
    beforeEach(async () => {
        localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, 'ru');
        resetPlatformState();
        setDefaultI18nNamespace('flows');
        const bus = bootstrapTestBus();
        await waitUntil(() => Boolean(bus.getState().i18n.translations.ru?.flows), 'Загрузка словаря Flows');
        await ensureTokensLoaded();
    });
    afterEach(() => {
        if (initialLocale === null) localStorage.removeItem(PLATFORM_LOCALE_STORAGE_KEY);
        else localStorage.setItem(PLATFORM_LOCALE_STORAGE_KEY, initialLocale);
        fixtureCleanup();
        resetPlatformState();
    });

    it('открывает и сворачивает вложения с длинным названием в узком окне', async () => {
        await setViewport({ width: 390, height: 320 });
        const filename = 'Ведомость поставок на центральный склад за первый квартал.pdf';
        const panel = await fixture<HTMLElement>(html`<flow-ui-files-panel .files=${[
            { file_id: 'report', original_name: filename, file_size: 31500 },
            { file_id: 'photo', filename: 'Упаковка.jpg', file_size: 124000 },
        ]}></flow-ui-files-panel>`);
        const root = shadow(panel);
        const button = qs(root, '.trigger');
        button.click();
        await elementUpdated(panel);
        expect(button.getAttribute('aria-expanded')).to.equal('true');
        expect(root.querySelectorAll('.file-row')).to.have.length(2);
        expect(root.querySelectorAll('.thumb img[src*="/static/core/assets/icons/files_icons/"]')).to.have.length(2);
        expect(root.querySelector('platform-icon')).to.equal(null);
        expect(qs(root, '.file-row').title).to.equal(filename);
        expect(qs(root, '.file-row:last-child').title).to.equal('Упаковка.jpg');
        const tray = qs(root, '.tray');
        expect(tray.getBoundingClientRect().left).to.be.at.least(0);
        expect(tray.scrollWidth).to.equal(tray.clientWidth);
        await executeServerCommand('review-screenshot', { path: '/tmp/linnex-flow-files.png' });
        button.click();
        await elementUpdated(panel);
        expect(button.getAttribute('aria-expanded')).to.equal('false');
        expect(root.querySelector('.tray')).to.equal(null);
    });

    it('показывает операцию, длительность и аннотацию трассировки на двух ширинах', async () => {
        const panel = await fixture<HTMLElement>(html`<flows-evaluation-trace-panel style="height:580px"
            .caseRun=${{ case_run_id: 'case', trace_id: 'trace_delivery' }}
            .trace=${{ spans: [{ operation_name: 'Расчёт доставки', duration_ms: 180, service_name: 'Shop', status: 'ok' }],
                workflow_records: [{ step: 'Доставка' }], state_history: [{ region: 'Москва' }] }}
            .annotations=${[{ annotation_type: 'Проверка', comment: 'Адрес найден' }]}
        ></flows-evaluation-trace-panel>`);
        const root = shadow(panel);
        expect(qs(root, '.title').textContent).to.include('Трассировка');
        expect(qs(root, '.span-row').textContent).to.include('180ms');
        expect(qs(root, '.annotation-row').textContent).to.include('Адрес найден');
        for (const width of [980, 390]) {
            await setViewport({ width, height: 610 });
            const body = qs(root, '.body');
            expect(body.scrollWidth).to.equal(body.clientWidth);
            await executeServerCommand('review-screenshot', {
                path: width === 390 ? '/tmp/linnex-trace-mobile.png' : '/tmp/linnex-trace-desktop.png',
            });
        }
    });
});
