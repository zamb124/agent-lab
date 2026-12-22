/**
 * Мозг памяти Lara в шапке чата — общая память компании глазами пользователя.
 *
 * У Lara есть банк lara-memory — память всей компании: что сказал один пользователь,
 * знает ассистент в разговоре с другим. Мозг виден с первого экрана, пульсирует,
 * когда агент обращается к памяти, а по клику открывается живая панель: граф записей,
 * которые реально использовались в разговоре, лента активности и ссылка на полный
 * граф в NetWorkle — память не чёрный ящик, её можно рассмотреть и проверить.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import { emulateMedia, executeServerCommand, setViewport } from '@web/test-runner-commands';
import '../../../../core/frontend/static/lib/flow-ui/components/flow-ui-memory-brains.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT_CLUSTER = '/tmp/lara-memory-brain-cluster.png';
const SHOT_PANEL = '/tmp/lara-memory-brain-panel.png';

const BANKS = [
    { namespace: 'lara-memory', name: 'lara-memory' },
];

// Реальная форма memory-событий из A2A-стрима: recall сущностей банка при ответе
// пользователю и retain новой записи — то, что main-нода Lara пишет в durable-контур
const EVENTS = [
    {
        id: 'recall-1',
        kind: 'recall' as const,
        namespace: 'lara-memory',
        namespaces: ['lara-memory'],
        hitCount: 2,
        writtenCount: 0,
        entities: [
            { name: 'Главный поставщик — Ромашка', entityType: 'fact' },
            { name: 'Отчётность сдаётся до 5 числа', entityType: 'fact' },
        ],
        channels: ['facts'],
    },
    {
        id: 'retain-1',
        kind: 'retain' as const,
        namespace: 'lara-memory',
        namespaces: ['lara-memory'],
        hitCount: 0,
        writtenCount: 1,
        entities: [{ name: 'Новый контакт поставщика — Иван', entityType: 'fact' }],
        channels: [],
    },
];

describe('lara chat — memory brain', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        await ensureTokensLoaded();
        await setViewport({ width: 1400, height: 900 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary, #0f172a)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('мозг lara-memory в шапке: пульс активности, панель с графом, лентой и ссылкой в NetWorkle', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-4, 16px);display:flex;align-items:center;gap:12px;background:var(--bg-secondary, #1e293b);border-radius:12px;">
                <span style="font-weight:600;color:var(--text-primary, #e2e8f0);">Lara</span>
                <flow-ui-memory-brains
                    .banks=${BANKS}
                    .events=${EVENTS}
                    locale="ru"
                    .networkleHref=${(namespace: string) => `/networkle/${namespace}/entities`}
                ></flow-ui-memory-brains>
            </div>
        `);
        void stage;

        const brains = document.querySelector('flow-ui-memory-brains');
        if (!(brains instanceof HTMLElement) || !brains.shadowRoot) throw new Error('memory brains required');

        // Мозг банка виден в шапке — кнопка с title банка и бейджем активности
        await waitUntil(() => brains.shadowRoot!.querySelector('.brain-btn') instanceof HTMLElement, 'brain button rendered', { timeout: 8000 });
        const brainBtn = brains.shadowRoot!.querySelector('.brain-btn') as HTMLButtonElement;
        expect(brainBtn.getAttribute('aria-label')).to.equal('lara-memory');
        // recall + retain по этому банку — бейдж с числом обращений
        const badge = brains.shadowRoot!.querySelector('.badge');
        if (!(badge instanceof HTMLElement)) throw new Error('activity badge required');
        expect(badge.textContent?.trim()).to.equal('2');
        await emulateMedia({ reducedMotion: 'no-preference' });
        expect(getComputedStyle(badge).animationName).to.equal('brain-pulse');
        try {
            await emulateMedia({ reducedMotion: 'reduce' });
            expect(getComputedStyle(badge).animationName).to.equal('none');
            expect(badge.textContent?.trim()).to.equal('2');
        } finally {
            await emulateMedia({ reducedMotion: 'no-preference' });
        }
        expect(brainBtn.getAttribute('aria-expanded')).to.equal('false');

        // Кадр 1: кластер мозга в шапке чата
        const boxCluster = brains.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_CLUSTER,
            x: Math.max(0, boxCluster.x - 120),
            y: Math.max(0, boxCluster.y - 20),
            width: Math.min(boxCluster.width + 240, 500),
            height: Math.min(boxCluster.height + 60, 160),
        });

        // Клик — панель с живым графом памяти
        brainBtn.click();
        await waitUntil(() => brains.shadowRoot!.querySelector('.panel') instanceof HTMLElement, 'memory panel opened', { timeout: 8000 });

        expect(brainBtn.getAttribute('aria-expanded')).to.equal('true');

        const panel = brains.shadowRoot!.querySelector('.panel') as HTMLElement;
        const panelText = panel.textContent ?? '';
        // Заголовок — имя банка и человеческий подзаголовок
        expect(panelText).to.include('lara-memory');
        // Лента активности: recall с числом попаданий и retain записи
        expect(panelText).to.include('Главный поставщик — Ромашка');
        expect(panelText).to.include('Новый контакт поставщика — Иван');
        // Ссылка на полный граф в NetWorkle — память можно рассмотреть целиком
        const networkleLink = panel.querySelector('a.networkle-link') as HTMLAnchorElement;
        if (!(networkleLink instanceof HTMLAnchorElement)) throw new Error('NetWorkle link required');
        expect(networkleLink.href).to.include('/networkle/lara-memory/entities');

        // Граф памяти: пузыри сущностей, которые агент реально использовал
        await waitUntil(() => (panel.querySelector('.graph-zone svg') instanceof SVGElement), 'memory graph rendered', { timeout: 8000 });
        const graphText = panel.querySelector('.graph-zone')?.textContent ?? '';
        // лейблы пузырей обрезаются до 26 символов — проверяем значимый префикс
        expect(graphText).to.include('Главный поставщик');

        // Кадр 2: открытая панель — граф, лента, ссылка
        const boxPanel = panel.getBoundingClientRect();
        expect(boxPanel.height).to.be.greaterThan(100);
        // полная панель без обрезки — осмотр ленты и ссылки NetWorkle целиком
        await executeServerCommand('review-screenshot', {
            path: SHOT_PANEL,
            x: Math.max(0, boxPanel.x - 20),
            y: Math.max(0, boxPanel.y - 20),
            width: Math.min(boxPanel.width + 40, 800),
            height: boxPanel.height + 40,
        });
    });
});
