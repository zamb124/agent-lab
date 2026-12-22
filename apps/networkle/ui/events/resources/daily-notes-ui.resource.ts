/**
 * NETWORKLE Daily Notes UI — slice состояния только для UI экрана «ежедневник».
 *
 * Хранит выбранный диапазон дат `range: { from, to }` (ISO YYYY-MM-DD).
 *
 * Стартовый диапазон пересчитывает daily-notes-page по последним 50 заметкам.
 */

import { createSlice } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { calendarToday } from '@platform/lib/utils/format-platform-date.js';
import { isCalendarDay } from '@platform/lib/utils/instant.js';
import type { NetworkleDailyNotesUiSlice } from '../networkle.types.js';

function defaultRange() {
    const today = calendarToday();
    return Object.freeze({ from: today.toString(), to: today.add({ days: 1 }).toString() });
}

export const dailyNotesUiSlice = createSlice({
    name: 'networkle/daily_notes_ui',
    extraInitial: {
        range: defaultRange(),
    },
    extraEvents: {
        RANGE_UPDATED: 'range_updated',
    },
    actions: {
        setRange: 'range_updated',
    },
    extraReducer: (state: NetworkleDailyNotesUiSlice, event) => {
        switch (event.type) {
            case 'networkle/daily_notes_ui/range_updated': {
                const p = event.payload;
                if (!isPlainRecord(p) || !isCalendarDay(p.from) || !isCalendarDay(p.to)) {
                    throw new Error('daily notes: valid calendar days required');
                }
                const next = Object.freeze({ from: p.from, to: p.to });
                return { ...state, range: next };
            }
            default:
                return state;
        }
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/daily_notes_ui': typeof dailyNotesUiSlice;
    }
}
