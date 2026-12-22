/**
 * Память агента на графе NetWorkle — mindmap пространства «Agent brain».
 *
 * Обычный пользователь открывает граф памяти и видит живую карту того, что агент
 * запомнил: в центре — ключевой факт о клиенте, вокруг — наблюдения, которые его
 * подтверждают или замещают, и ментальная модель поведения клиента. Каждый узел
 * подписан человеческим именем и несёт иконку своего типа: факт — булавка,
 * наблюдение — искра, ментальная модель — разум. Связи подписаны словами
 * «Supports»/«Supersedes», а не техническими кодами. Если у пользователя нет
 * доступа к узлу, он видит иконку «скрыто» (перечёркнутый глаз) вместо содержимого —
 * но сам узел в структуре карты остаётся, потому что граф честно показывает форму
 * памяти, не раскрывая чужие данные.
 *
 * Это тот же граф NetWorkle, что и для любого пространства компании: память агента
 * не имеет отдельной визуализации — она работает по тем же принципам.
 */

import { elementUpdated, fixture, fixtureCleanup, html, expect } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { executeServerCommand, sendKeys, sendMouse, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded } from '../helpers/dom.js';
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import '../../../../apps/networkle/ui/components/mindmap-canvas.js';

const SHOT = '/tmp/networkle-mindmap-agent-memory.png';

function seedI18n() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, networkle: networkleEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'networkle' },
        { source: 'system' },
    );
}

/**
 * Сценарий памяти агента после недели работы с клиентом Иваном:
 * агент вывел факт о предпочтениях Ивана, подтвердил его двумя наблюдениями,
 * одно наблюдение заместило устаревшее, а паттерн решений клиента вынесен
 * в ментальную модель. Один узел принадлежит другой компании — доступа нет.
 */
function memoryGraph() {
    const nodes = [
        {
            entity_id: 'fact-1',
            name: 'Ivan prefers concise Friday reports',
            entity_type: 'fact',
        },
        {
            entity_id: 'obs-supporting-1',
            name: 'Ivan asked to keep the report to one page',
            entity_type: 'observation',
        },
        {
            entity_id: 'obs-superseding-1',
            name: 'Quarterly target moved to 420 units',
            entity_type: 'observation',
        },
        {
            entity_id: 'obs-superseded-1',
            name: 'Quarterly target was 380 units',
            entity_type: 'observation',
        },
        {
            entity_id: 'mm-1',
            name: 'Ivan decides after written confirmation',
            entity_type: 'mental_model',
        },
        {
            entity_id: 'restricted-1',
            name: 'Hidden competitor analysis',
            entity_type: 'fact',
            access: false,
        },
    ];
    const edges = [
        { source_id: 'obs-supporting-1', target_id: 'fact-1', relationship_type: 'supports' },
        { source_id: 'obs-superseding-1', target_id: 'fact-1', relationship_type: 'supports' },
        { source_id: 'obs-superseding-1', target_id: 'obs-superseded-1', relationship_type: 'supersedes' },
        { source_id: 'mm-1', target_id: 'fact-1', relationship_type: 'supports' },
        { source_id: 'restricted-1', target_id: 'fact-1', relationship_type: 'supports' },
    ];
    return { nodes, edges };
}

describe('networkle mindmap — agent memory graph', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [] });
        seedI18n();
        await ensureTokensLoaded();
        await setViewport({ width: 1200, height: 900 });
        document.body.style.margin = '0';
        document.body.style.color = 'var(--text-primary)';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    async function singleNodeMap() {
        const node = { entity_id: 'company', name: '0749d7b6-7067-462c-8717-4f4c3105247c', entity_type: 'company' };
        const canvas = await fixture<HTMLElement>(html`
            <networkle-mindmap-canvas data-theme="light" style="width: 960px; height: 350px; background: var(--bg-primary)"
                .graphNodes=${[node]} .rootEntityId=${node.entity_id}
                @node-click=${(event: CustomEvent<{ node: { id: string } }>) => canvas.setAttribute('selected-node-id', event.detail.node.id)}
            ></networkle-mindmap-canvas>
        `);
        const hit = canvas.shadowRoot!.querySelector<SVGGElement>('.node-hit')!;
        const ring = hit.querySelector<SVGRectElement>('.node-ring')!;
        const face = hit.querySelector<SVGRectElement>('.node-face')!;
        return { canvas, hit, ring, face };
    }

    it('keeps a single rounded selection with a constant gap and weight when zooming', async function () {
        this.timeout(10_000); // Includes Playwright pointer events and screenshot encoding.
        const { canvas, hit, ring, face } = await singleNodeMap();
        const bounds = hit.getBoundingClientRect();
        await sendMouse({ type: 'click', position: [Math.round(bounds.x + bounds.width / 2), Math.round(bounds.y + bounds.height / 2)] });
        await elementUpdated(canvas);
        expect(hit.getAttribute('aria-pressed')).to.equal('true');
        expect(getComputedStyle(hit).outlineStyle).to.equal('none');
        const checkSelection = () => {
            expect(ring.getBoundingClientRect().toJSON()).to.deep.equal(face.getBoundingClientRect().toJSON());
            expect(getComputedStyle(ring).getPropertyValue('rx')).to.equal(getComputedStyle(face).getPropertyValue('rx'));
            expect(parseFloat(getComputedStyle(ring).getPropertyValue('rx'))).to.be.greaterThan(0);
            expect(getComputedStyle(ring).vectorEffect).to.equal('non-scaling-stroke');
            expect(getComputedStyle(face).vectorEffect).to.equal('non-scaling-stroke');
            const outer = parseFloat(getComputedStyle(ring).strokeWidth);
            const gap = parseFloat(getComputedStyle(face).strokeWidth);
            expect((outer - gap) / 2).to.equal(2);
            expect(gap / 2).to.equal(2);
        };
        checkSelection();
        for (let step = 0; step < 8; step++) {
            hit.dispatchEvent(new WheelEvent('wheel', { deltaY: -100, bubbles: true, cancelable: true }));
        }
        await elementUpdated(canvas);
        const zoomed = hit.getBoundingClientRect();
        expect(zoomed.width).to.be.greaterThan(bounds.width * 1.5);
        checkSelection();
        await executeServerCommand('review-screenshot', {
            path: '/tmp/networkle-mindmap-selection.png',
            x: Math.floor(zoomed.x) - 32, y: Math.floor(zoomed.y) - 32,
            width: Math.ceil(zoomed.width) + 64, height: Math.ceil(zoomed.height) + 64,
        });
    });

    it('shows keyboard focus on the node and switches to a solid ring on selection', async () => {
        const { canvas, hit, ring } = await singleNodeMap();
        await sendKeys({ press: 'Tab' });
        expect(hit.matches(':focus-visible')).to.equal(true);
        expect(getComputedStyle(hit).outlineStyle).to.equal('none');
        expect(getComputedStyle(ring).stroke).to.not.equal('none');
        expect(getComputedStyle(ring).strokeDasharray).to.not.equal('none');
        await sendKeys({ press: 'Enter' });
        await elementUpdated(canvas);
        expect(hit.getAttribute('aria-pressed')).to.equal('true');
        expect(getComputedStyle(ring).strokeDasharray).to.equal('none');
    });

    it('граф памяти показывает факты, наблюдения и ментальную модель человеческими именами с иконками типов', async () => {
        const { nodes, edges } = memoryGraph();
        const canvas = await fixture<HTMLElement>(html`
            <networkle-mindmap-canvas
                style="width: 1100px; height: 780px; display: block;"
                .graphNodes=${nodes}
                .graphEdges=${edges}
                rootEntityId="fact-1"
                .entityTypeColors=${{ fact: '#4ade80', observation: '#fbbf24', mental_model: '#a855f7' }}
                .entityTypeIcons=${{ fact: 'pin', observation: 'sparkle', mental_model: 'ai' }}
                .relationshipTypeLabels=${{ supports: 'Supports', supersedes: 'Supersedes' }}
                defaultAccent="#99A6F9"
            ></networkle-mindmap-canvas>
        `);

        // Mindmap раскладывает дерево и рисует SVG-сцену
        const shadow = canvas.shadowRoot;
        expect(shadow, 'mindmap shadow root').to.not.equal(null);
        await new Promise((resolve) => setTimeout(resolve, 600));

        const sceneText = shadow!.textContent ?? '';
        // Человеческие имена всех доступных узлов видны на карте
        expect(sceneText).to.include('Ivan prefers concise Friday reports');
        expect(sceneText).to.include('Ivan asked to keep the report to one page');
        expect(sceneText).to.include('Quarterly target moved to 420 units');
        expect(sceneText).to.include('Quarterly target was 380 units');
        expect(sceneText).to.include('Ivan decides after written confirmation');
        // Подписи связей — словами, а не кодами
        expect(sceneText).to.include('Supports');
        expect(sceneText).to.include('Supersedes');

        // Иконки типов реально отрисовались (platform-icon с загруженным SVG),
        // включая eye-off на узле без доступа — не пустое место
        const icons = [...shadow!.querySelectorAll('platform-icon')];
        expect(icons.length).to.be.greaterThan(3, 'type icons rendered on nodes');
        const eyeOff = icons.find((ic) => ic.getAttribute('name') === 'eye-off');
        expect(eyeOff, 'no-access node carries eye-off icon').to.not.equal(undefined);

        const box = canvas.getBoundingClientRect();
        expect(box.height).to.be.greaterThan(200);
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: Math.max(0, box.x - 8),
            y: Math.max(0, box.y - 8),
            width: Math.min(box.width + 16, 1150),
            height: Math.min(box.height + 16, 850),
        });
    });
});
