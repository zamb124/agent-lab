/**
 * Палитра Источников: официальные иконки по catalog.icon.
 */

import { workspacePaletteStyles } from '@platform/lib/styles/shared/panel-shell.styles.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import flowsEn from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import { nodeTypesOp, resourceTypesOp } from '../../../../apps/flows/ui/events/resources/metadata.resource.js';
import { triggerRemoveOp, triggersListOp } from '../../../../apps/flows/ui/events/resources/triggers.resource.js';
import '../../../../apps/flows/ui/components/editor/flows-node-types-sidebar.js';
import {q, qs, shadow, type TestEl} from '../helpers/dom.js';

const NODE_TYPE_ITEMS = [
    {
        category: 'sources',
        node_type: 'datasource',
        connector_id: 'postgres',
        name: 'PostgreSQL',
        icon: 'postgres',
        description: 'SQL query/schema',
        color: '#14b8a6',
        inputs: 1,
        outputs: 1,
    },
    {
        category: 'sources',
        node_type: 'datasource',
        connector_id: 'mysql',
        name: 'MySQL',
        icon: 'mysql',
        description: 'SQL query/schema',
        color: '#14b8a6',
        inputs: 1,
        outputs: 1,
    },
    {
        category: 'sources',
        node_type: 'datasource',
        connector_id: 'clickhouse',
        name: 'ClickHouse',
        icon: 'clickhouse',
        description: 'SQL query/schema',
        color: '#14b8a6',
        inputs: 1,
        outputs: 1,
    },
];

describe('flows-node-types-sidebar datasource brand icons', () => {
    let originalWsRequest: typeof platformWs.request;

    beforeEach(() => {
        resetPlatformState();
        const bus = bootstrapTestBus({
            factories: [nodeTypesOp, resourceTypesOp, triggersListOp, triggerRemoveOp],
        });
        const locale = bus.getState().i18n.locale;
        const previous = bus.getState().i18n.translations[locale] || {};
        bus.dispatch(
            CoreEvents.I18N_LOCALE_LOADED,
            { locale, bundle: { ...previous, flows: flowsEn } },
            { source: 'system' },
        );
        originalWsRequest = platformWs.request;
        platformWs.request = async (opts) => {
            if (opts.type === 'flows/metadata/node_types_requested') {
                return { items: NODE_TYPE_ITEMS };
            }
            if (opts.type === 'flows/metadata/resource_types_requested') {
                return { items: [] };
            }
            if (opts.type === 'flows/triggers/list_requested') {
                return { items: [] };
            }
            throw new Error(`unexpected WS command ${opts.type}`);
        };
    });

    afterEach(() => {
        platformWs.request = originalWsRequest;
        fixtureCleanup();
    });

    it('keeps the full canvas width with the palette closed or open on a phone', async () => {
        const shell = await fixture<HTMLElement>(html`
            <div class="workspace-with-palette" style="position:relative;display:flex;width:390px;height:540px;--control-height:44px;--space-2:8px;--space-3:12px;--space-4:16px">
                <style>${workspacePaletteStyles.cssText}</style>
                <platform-button class="palette-toggle">Steps</platform-button>
                <flows-node-types-sidebar class="workspace-palette"></flows-node-types-sidebar>
                <div class="canvas" style="flex:1"></div>
            </div>`);
        const palette = qs(shell, '.workspace-palette');
        const toggle = qs(shell, '.palette-toggle');
        const canvas = qs(shell, '.canvas');
        expect(palette.offsetWidth).to.equal(0);
        expect(toggle.offsetWidth).to.be.greaterThan(0);
        expect(canvas.offsetWidth).to.equal(390);
        palette.setAttribute('data-expanded', '');
        expect(palette.offsetWidth).to.be.greaterThan(200);
        expect(palette.offsetWidth).to.be.lessThan(390);
        expect(canvas.offsetWidth).to.equal(390);
        shell.style.width = '1100px';
        expect(toggle.offsetWidth).to.equal(0);
        expect(palette.offsetWidth).to.be.greaterThan(0);
        expect(canvas.offsetWidth + palette.offsetWidth).to.equal(1100);
    });

    it('inserts the selected connector without requiring a drag', async () => {
        const el = await fixture<TestEl>(html`<flows-node-types-sidebar></flows-node-types-sidebar>`);
        const root = shadow(el);
        await waitUntil(() => !!q(root, '.node-item[aria-label="MySQL"]'), 'MySQL unavailable');
        const selections: unknown[] = [];
        el.addEventListener('palette-insert', (e: Event) => {
            if (e instanceof CustomEvent) selections.push(e.detail);
        });
        qs(shadow(qs(root, '.node-item[aria-label="MySQL"]')), 'button').click();
        expect(selections).to.deep.equal([{ nodeType: 'datasource', resourceType: '', connectorId: 'mysql' }]);
    });

    it('карточка PostgreSQL — platform-icon postgres colored', async () => {
        const el = await fixture<TestEl>(html`<flows-node-types-sidebar></flows-node-types-sidebar>`);
        await waitUntil(
            () => q(shadow(el), '.node-item[aria-label="PostgreSQL"]') !== null,
            'postgres palette card',
        );
        const icon = qs(shadow(el), '.node-item[aria-label="PostgreSQL"] platform-icon');
        expect(icon, 'postgres icon').to.exist;
        expect(icon.getAttribute('name')).to.equal('postgres');
        expect(icon.hasAttribute('colored')).to.equal(true);
        const mysqlIcon = qs(shadow(el), '.node-item[aria-label="MySQL"] platform-icon');
        expect(mysqlIcon.getAttribute('name')).to.equal('mysql');
        expect(mysqlIcon.hasAttribute('colored')).to.equal(true);
        const clickhouseIcon = qs(shadow(el), '.node-item[aria-label="ClickHouse"] platform-icon');
        expect(clickhouseIcon.getAttribute('name')).to.equal('clickhouse');
        expect(clickhouseIcon.hasAttribute('colored')).to.equal(true);
    });
});
