import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import stockTsdRu from '../../../../core/i18n/translations/ru/stock_tsd.json' with { type: 'json' };
import {
    stockScanStepOp,
    stockScanQuantityOp,
    stockScanLotOp,
    stockScanCommitOp,
    stockScanCountCommitOp,
    stockScanAdhocCommitOp,
    stockPutawaySuggestOp,
    stockMoveLinesReleaseOp,
    stockScanOpenOp,
    stockTsdSessionSlice,
    stockTsdContextSlice,
    stockTsdOutboxSlice,
} from '../../../../apps/stock/ui/events/resources/stock-tsd.resource.js';
import {
    stockProductsResource,
    stockLocationsResource,
    stockContainerMoveOp,
} from '../../../../apps/stock/ui/events/resources/stock.resource.js';
import '../../../../apps/stock/ui/pages/tsd/stock-tsd-run.js';

export type RunPage = HTMLElement & {
    updateComplete: Promise<boolean>;
};

function isRun(el: Element): el is RunPage {
    return el instanceof HTMLElement
        && 'updateComplete' in el
        && el.updateComplete instanceof Promise;
}

export function runPage(): RunPage {
    const el = document.querySelector('stock-tsd-run');
    if (el === null || !isRun(el)) throw new Error('tsd run required');
    return el;
}

export function seedTsd(): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.ru;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'ru', bundle: { ...previous, stock_tsd: stockTsdRu } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'ru', default_namespace: 'stock_tsd' },
        { source: 'system' },
    );
}

export function bootstrapTsdRun(tracking: 'lot' | 'none' = 'lot'): void {
    resetPlatformState();
    bootstrapTestBus({
        factories: [
            stockTsdSessionSlice,
            stockTsdContextSlice,
            stockTsdOutboxSlice,
            stockProductsResource,
            stockLocationsResource,
            stockScanStepOp,
            stockScanQuantityOp,
            stockScanLotOp,
            stockScanOpenOp,
            stockScanCommitOp,
            stockScanCountCommitOp,
            stockScanAdhocCommitOp,
            stockContainerMoveOp,
            stockMoveLinesReleaseOp,
            stockPutawaySuggestOp,
        ],
    });
    const bus = getPlatformBus();
    bus.dispatch(stockProductsResource.events.LIST_LOADED, {
        items: [{ product_id: 'prod-steel', name: 'Сталь корпуса', tracking }],
    });
    bus.dispatch(stockLocationsResource.events.LIST_LOADED, {
        items: [
            { location_id: 'loc-recv', name: 'Приёмка', complete_name: 'Северная верфь/Приёмка', usage: 'bin' },
            { location_id: 'loc-bin', name: 'А-01', complete_name: 'Северная верфь/А-01', usage: 'bin' },
        ],
    });
    setDefaultI18nNamespace('stock_tsd');
    seedTsd();
}
