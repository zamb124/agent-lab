import type { PlatformElement } from '@platform/lib/platform-element/index.js';
import type { StockMoveState } from '@platform/lib/events/wire/stock.gen.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

/** Справочники склада. Внешние локации partner:* отображаем по исходному id. */
export function stockNames(rows: readonly unknown[], key: 'location_id' | 'product_id'): Map<string, string> {
    const names = new Map<string, string>();
    for (const row of rows) {
        if (!isPlainRecord(row)) continue;
        const id = row[key];
        if (typeof id === 'string' && typeof row.name === 'string') names.set(id, row.name);
    }
    return names;
}

export const stockMoveStates: readonly StockMoveState[] = [
    'draft', 'waiting', 'confirmed', 'partially_available', 'assigned', 'done', 'cancel',
];

/** Переводы используют подмножество состояний движений. */
export function stockStateLabel(host: Pick<PlatformElement, 't'>, state: unknown): string {
    if (typeof state !== 'string') return '';
    return stockMoveStates.some(value => value === state) ? host.t(`moves.state_${state}`) : state;
}
