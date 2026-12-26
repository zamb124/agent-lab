import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import '@platform/lib/components/platform-modal-stack.js';
import { StockEntityFormModal } from '../../../../apps/stock/ui/modals/stock-entity-form-modal.js';
import { stockReorderRuleCreateOp } from '../../../../apps/stock/ui/events/resources/stock.resource.js';
import stock from '../../../../core/i18n/translations/ru/stock.json' with { type: 'json' };
import form_modal from '../../../../core/i18n/translations/ru/form_modal.json' with { type: 'json' };
import platform from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };

type Result = { value: string; label: string }[] | null;

describe('Stock dependent fields', () => {
    afterEach(() => {
        fixtureCleanup();
        resetPlatformState();
    });

    it('uses the current warehouse even when a stale request completes after a retry', async () => {
        resetPlatformState();
        bootstrapTestBus({ factories: [stockReorderRuleCreateOp] });
        await ensureTokensLoaded();
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { stock, form_modal, platform } });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'stock' });
        const pending = new Map<string, (items: Result) => void>();
        const load = (id: string) => new Promise<Result>(resolve => pending.set(id, resolve));
        await fixture(html`<platform-modal-stack></platform-modal-stack>`);
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, {
            kind: StockEntityFormModal.modalKind,
            props: {
                modalTitle: 'Пополнение',
                submitOp: 'stock/reorder_rule_create',
                initialDraft: { warehouse: 'a' },
                fields: [
                    { key: 'warehouse', label: 'Склад' },
                    { key: 'operation', label: 'Тип операции', type: 'enum', required: true,
                        optionsFrom: { key: 'warehouse', load } },
                ],
            },
        });
        await waitUntil(() => pending.has('a'), 'loading initial warehouse');
        const modal = qs<StockEntityFormModal>(document, 'stock-entity-form-modal');
        await elementUpdated(modal);
        const root = shadow(modal);
        const field = (key: string) => qs(root, `[data-field="${key}"]`);
        const change = async (key: string, value: string) => {
            field(key).dispatchEvent(new CustomEvent('change', { detail: { value } }));
            await elementUpdated(modal);
        };
        const finish = async (id: string, options: Result) => {
            const resolve = pending.get(id);
            if (!resolve) throw new Error('Missing request for ' + id);
            pending.delete(id);
            resolve(options);
            await Promise.resolve();
            await elementUpdated(modal);
        };
        const submit = qs(root, '[data-form-submit]');
        expect(submit.hasAttribute('disabled')).to.be.true;
        await change('warehouse', 'b');
        await finish('b', null);
        qs(root, '.form-grid platform-button').click();
        await finish('b', [{ value: 'incoming', label: 'Приёмка' }]);
        await change('operation', 'incoming');
        expect(submit.hasAttribute('disabled')).to.be.false;
        await finish('a', [{ value: 'outgoing', label: 'Отгрузка' }]);
        expect(submit.hasAttribute('disabled')).to.be.false;
        await change('warehouse', 'c');
        expect(submit.hasAttribute('disabled')).to.be.true;
        await finish('c', [{ value: 'incoming', label: 'Приёмка' }]);
        expect(submit.hasAttribute('disabled')).to.be.true;
    });
});
