/**
 * Каноничный каркас страниц stock-админки: `.wrap` с фиксированной шириной
 * и паддингами, `.toolbar` (поиск + фильтры одной высоты и радиуса),
 * `.table-card` + `table`, секционные заголовки.
 *
 * Все страницы используют `page-header` + эти стили — разнородные `h1`,
 * `.head` и собственные табличные правила запрещены.
 */

import { css } from 'lit';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';

export const stockSplitPageStyles = css`
    :host { display: flex; flex-direction: column; height: 100%; overflow: hidden; }
    page-header { margin: var(--island-page-inset) var(--island-page-inset) 0; }
    platform-resizable-split { flex: 1; min-height: 0; height: auto; }
`;

export const stockPageStyles = css`
    :host { display: block; height: 100%; overflow-y: auto; }

    platform-resizable-split > .side, platform-resizable-split > .main {
        height: 100%;
        padding: var(--island-page-inset);
        overflow-y: auto;
        box-sizing: border-box;
    }
    platform-resizable-split > .side {
        display: flex;
        flex-direction: column;
        gap: var(--space-2);
    }
    .wrap, platform-resizable-split > .main {
        container-type: inline-size;
    }
    .wrap {
        max-width: 1100px;
        margin: 0 auto;
        padding: var(--island-page-inset);
        box-sizing: border-box;
    }

    /* Тулбар: все контролы — dense pill одной высоты (modal-search-field канон). */
    .toolbar {
        display: flex;
        gap: var(--space-2);
        align-items: center;
        flex-wrap: wrap;
        margin-bottom: var(--space-4);
    }
    .toolbar platform-searchable-combobox {
        min-width: 200px;
        max-width: 280px;
    }

    /* Карточка-остров под таблицу. */
    .table-card {
        border: 1px solid var(--glass-border-subtle);
        border-radius: var(--radius-lg);
        background: var(--glass-solid-subtle);
        overflow: hidden;
    }
    .table-card .scroll { overflow-x: auto; }
    .table-card platform-empty-state, .records-table-scroll platform-empty-state { margin: var(--space-6) 0; }

    table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
    th, td {
        padding: var(--space-2) var(--space-4);
        text-align: left;
        border-bottom: 1px solid var(--glass-border-subtle);
        color: var(--text-primary);
    }
    th {
        color: var(--text-tertiary);
        font-weight: var(--font-medium);
        font-size: var(--text-xs);
        text-transform: uppercase;
        letter-spacing: var(--tracking-wide);
    }
    tbody tr:last-child td { border-bottom: none; }
    td.num, th.num, .num { text-align: right; font-variant-numeric: tabular-nums; }
    tr.clickable { cursor: pointer; }
    tr.clickable:hover td { background: var(--bg-secondary); }

    ${responsiveTableStyles}

    /* Секция внутри страницы (вторая таблица под основной). */
    .section {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: var(--space-3);
        margin: var(--space-6) 0 var(--space-3);
    }
    .section h2 {
        margin: 0;
        font-size: var(--text-lg);
        font-weight: var(--font-semibold);
        color: var(--text-primary);
    }

    .icon-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 28px;
        height: 28px;
        border: none;
        border-radius: var(--radius-full);
        background: transparent;
        color: var(--text-tertiary);
        cursor: pointer;
        padding: 0;
    }
    .icon-btn:hover { background: var(--glass-tint-medium); color: var(--text-primary); }
    .icon-btn.danger:hover { color: var(--error); }

    /* --- Бейджи состояний (волны, партии, рефлекс-решения) --- */
    .lot-badge, .wave-state, .decision-status {
        display: inline-flex;
        align-items: center;
        padding: 2px 10px;
        border-radius: var(--radius-full);
        font-size: var(--text-xs);
        font-weight: var(--font-medium);
        white-space: nowrap;
    }
    .records-table :is(.badge, .lot-badge, .wave-state, .decision-status) { justify-self: start; }
    .lot-badge.ok { background: var(--success-bg); color: var(--success); }
    .lot-badge.soon, .date-soon { background: var(--warning-bg); color: var(--warning); }
    .lot-badge.expired, .lot-badge.blocked, .date-expired { background: var(--error-bg); color: var(--error); }
    .date-soon, .date-expired { padding: 2px 8px; border-radius: var(--radius-full); }
    .wave-state-draft { background: var(--bg-secondary); color: var(--text-secondary); }
    .wave-state-released { background: var(--accent-subtle); color: var(--accent); }
    .wave-state-done { background: var(--success-bg); color: var(--success); }
    .decision-suggested { background: var(--warning-bg); color: var(--warning); }
    .decision-applied { background: var(--success-bg); color: var(--success); }
    .decision-rejected { background: var(--bg-secondary); color: var(--text-tertiary); }

    /* Ряд «поле + действие»: dense-контролы — поле и кнопка одной
       высоты (36px) и одного pill-радиуса. */
    .control-row {
        display: flex;
        align-items: center;
        gap: var(--space-3);
        flex-wrap: wrap;
    }
    .control-row platform-field.grow { flex: 1 1 240px; max-width: 360px; }
    .control-row.wave-create-bar { margin-top: var(--space-3); }
    .control-row.decision-apply platform-field { min-width: 160px; }

    @container (max-width: 767px) {
        .section { flex-wrap: wrap; }
        .icon-btn {
            width: var(--platform-bottom-nav-tap-target);
            height: var(--platform-bottom-nav-tap-target);
        }
        .toolbar platform-searchable-combobox { max-width: none; flex: 1 1 100%; }
        .control-row.decision-apply { flex-direction: column; align-items: stretch; }
        .control-row platform-field.grow { max-width: none; }
    }
`;
