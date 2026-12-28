/** Данные: data_table, chart (SVG без библиотек), json_view, file_card, file_list. */

import { isPlainRecord } from '../../events/payload.js';
import { html, nothing, svg } from 'lit';
import { resolveFileIconBasename, resolveFileIconKey } from '../../utils/file-icons.js';
import { platformStaticSrc } from '../shell/brand-logo.js';
import { formatFileSize } from '../../utils/format-file-size.js';
import { shown, blockText as text, valueAtPath } from '../runtime/templating.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { openSessionFile } from '../../utils/open-platform-file.js';
import { flowUIText } from '../utils/text.js';
import type { FlowUiBlockRenderer, FlowUiRecord, FlowUiRenderContext } from '../runtime/flow-ui-store.js';

const PALETTE = ['var(--flow-ui-accent)', 'var(--flow-ui-success)', 'var(--flow-ui-warning)', 'var(--flow-ui-danger)', '#b197fc', '#4dd4ac', '#ffa94d', '#74c0fc'];

function tableRows(rows: unknown[]): FlowUiRecord[] {
    if (!rows.every(isPlainRecord)) throw new Error('flow-ui: data_table row must be an object');
    return rows;
}

function columnsOf(ctx: FlowUiRenderContext, raw: unknown, rows: FlowUiRecord[]) {
    if (raw != null && !Array.isArray(raw)) throw new Error('flow-ui: data_table columns must be a list');
    if (!raw?.length) return rows[0] ? Object.keys(rows[0]).map(key => ({ key, label: key })) : [];
    return raw.map(column => {
        if (!isPlainRecord(column)) throw new Error('flow-ui: data_table column must be an object');
        const { key, label } = column;
        if (typeof key !== 'string' || !key) throw new Error('flow-ui: data_table column.key must be a non-empty string');
        return { key, label: text(ctx, label) ?? key };
    });
}

function dataTable(rows: FlowUiRecord[], columns: { key: string; label: unknown }[], select?: (row: FlowUiRecord) => void) {
    return html`<div class="fu-table-wrap"><table class="fu-table">
        <thead><tr>${columns.map(column => html`<th scope="col">${column.label}</th>`)}</tr></thead>
        <tbody>${rows.map((row, index) => html`<tr data-row-index=${index} data-clickable=${select ? 'true' : nothing}
            @click=${select ? () => select(row) : nothing}>
            ${columns.map(({ key }) => html`<td>${cellText(row[key])}</td>`)}
        </tr>`)}</tbody>
    </table></div>`;
}

export function fileRecord(file: unknown): FlowUiRecord {
    if (!isPlainRecord(file) || typeof file.original_name !== 'string') throw new Error('flow-ui: expected FileRef with original_name');
    return file;
}

function cellText(value: unknown): string {
    if (value === null || value === undefined) return '';
    if (typeof value === 'object') return JSON.stringify(value);
    return String(value);
}

function sessionFile(ctx: FlowUiRenderContext, template: unknown) {
    const id = text(ctx, template);
    const files = ctx.state.files;
    if (!id || !Array.isArray(files)) return nothing;
    const match = files.find((file: unknown) => isPlainRecord(file) && file.file_id === id);
    return match ? fileCard(ctx, match) : nothing;
}

export function fileContent(file: FlowUiRecord, name: string, origin: string) {
    const icon = resolveFileIconKey(name, typeof file.content_type === 'string' ? file.content_type : '');
    return html`<span class="thumb"><img width="22" height="22" alt="" src=${platformStaticSrc(origin,
        `/static/core/assets/icons/files_icons/${resolveFileIconBasename(icon)}.svg`)}></span>
        <span class="file-meta"><span class="name" dir="auto">${name}</span>
            ${typeof file.file_size === 'number' && file.file_size > 0
                ? html`<span class="meta">${formatFileSize(file.file_size)}</span>` : nothing}
        </span>`;
}

export function fileCard(ctx: FlowUiRenderContext, candidate: unknown) {
    const file = fileRecord(candidate);
    const name = String(file.original_name);
    const content = fileContent(file, name, ctx.platformUiOrigin);
    const id = typeof file.file_id === 'string' && file.file_id.trim() ? file.file_id : nothing;
    const url = typeof file.url === 'string' ? file.url.trim() : '';
    if (id === nothing && !url) return html`<div class="fu-file">${content}</div>`;
    const active = id === ctx.store.currentDocument?.currentId;
    return html`<a aria-current=${active ? 'true' : nothing} class="fu-file" href=${url || '#'} data-file-id=${id} title=${name}
        aria-label=${flowUIText(ctx.locale, 'open_file', { name })}
        @click=${(event: Event) => { if (!event.currentTarget) return; event.preventDefault(); openSessionFile(event.currentTarget, file); }}>
        ${content}${flowUIGlyph(active ? 'check' : 'chevron-right', 17, ctx.platformUiOrigin)}
    </a>`;
}

function pieChart(points: FlowUiRecord[], x: string, y: string) {
    const total = points.reduce((sum, point) => sum + Number(point[y]), 0);
    if (!Number.isFinite(total) || !total || points.some(point => Number(point[y]) < 0)) return null;
    let offset = 0;
    const legend = points.map((point, index) => ({ label: cellText(point[x]), color: PALETTE[index % PALETTE.length], dashed: false }));
    const slices = legend.map(({ label, color }, index) => {
        const share = Number(points[index]?.[y]) / total * 100;
        const start = offset;
        offset += share;
        return svg`<circle cx="50" cy="50" r="31" pathLength="100" stroke-width="24" fill="none" transform="rotate(-90 50 50)"
            stroke=${color} stroke-dasharray=${`${share} 100`} stroke-dashoffset=${-start}>
            <title>${label}: ${cellText(points[index]?.[y])}</title></circle>`;
    });
    return { svg: html`<svg viewBox="0 0 100 100">${slices}</svg>`, legend };
}

function xyChart(kind: string, points: FlowUiRecord[], x: string, ys: string[], locale: string) {
    let low = 0, high = 0;
    for (const point of points) for (const key of ys) {
        low = Math.min(low, Number(point[key]));
        high = Math.max(high, Number(point[key]));
    }
    const range = high - low;
    const raw = (range || 1) / 4;
    const unit = 10 ** Math.floor(Math.log10(raw));
    const tick = Math.ceil(raw / unit) * unit;
    const bottom = Math.floor(low / tick), top = range ? Math.ceil(high / tick) : 4;
    if (!Number.isFinite(top - bottom)) return null;
    const format = new Intl.NumberFormat(locale, { notation: range >= 100000 ? 'compact' : range > 0 && range < .001 ? 'scientific' : 'standard', maximumSignificantDigits: 3 });
    const scale = (value: number) => 10 + (top - value / tick) * 122 / (top - bottom);
    const step = 334 / points.length, center = (i: number) => 56 + (i + .5) * step;
    const grid = Array.from({ length: top - bottom + 1 }, (_, i) => {
        const value = (bottom + i) * tick, y = scale(value);
        const label = format.format(value);
        return svg`<line x1="56" x2="390" y1=${y} y2=${y} stroke="currentColor" opacity=${value ? '.13' : '.38'}></line>
            <text x="49" y=${y + 3.5} text-anchor="end" lengthAdjust="spacingAndGlyphs" textLength=${label.length > 6 ? 47 : nothing}>${label}</text>`;
    });
    const stride = Math.ceil(points.length / 7);
    const limit = Math.max(3, Math.floor(Math.min(step * stride, step + 35) / 8));
    const labels = points.map((point, i) => {
        if (i % stride) return nothing;
        const label = cellText(point[x]);
        const pos = Math.min(385, center(i));
        return svg`<text x=${pos} y="151" text-anchor="middle">${label.length > limit ? label.slice(0, limit - 1) + '…' : label}</text>`;
    });
    const legend = ys.map((label, index) => ({ label, color: PALETTE[index % PALETTE.length],
        dashed: kind !== 'bar' && ys.length > 1 && index % 2 === 0 }));
    const series = legend.map(({ label: key, color, dashed }, j) => {
        const width = Math.min(32, step * .78 / ys.length);
        const marks = points.map((point, i) => {
            const y = scale(Number(point[key]));
            const tip = svg`<title>${cellText(point[x])} · ${key}: ${cellText(point[key])}</title>`;
            return kind === 'bar' ? svg`<rect x=${center(i) + (j - ys.length / 2) * width} width=${width * .94}
                y=${Math.min(y, scale(0))} height=${Math.abs(y - scale(0))} rx="2" fill=${color}>${tip}</rect>`
                : svg`<circle cx=${center(i)} cy=${y} r=${Math.min(3, step * .35)} fill=${color} stroke="var(--flow-ui-card)">${tip}</circle>`;
        });
        if (kind === 'bar') return marks;
        const line = points.map((point, i) => `${center(i)},${scale(Number(point[key]))}`).join(' ');
        return svg`${kind === 'area' ? svg`<polygon points=${`${center(0)},${scale(0)} ${line} ${center(points.length - 1)},${scale(0)}`} fill=${color} opacity=".13"></polygon>` : nothing}
            <polyline points=${line} fill="none" stroke=${color} stroke-dasharray=${dashed ? '5 3' : nothing} stroke-width="2" stroke-linejoin="round"></polyline>${marks}`;
    });
    return { svg: html`<svg viewBox="0 0 410 158" fill="currentColor" font-size="11">${grid}${labels}${series}</svg>`, legend };
}

export const DATA_BLOCKS: Readonly<Record<string, FlowUiBlockRenderer>> = Object.freeze({
    data_table(block, ctx) {
        if (block.rows === null) return sessionFile(ctx, block.file_id);
        const data = valueAtPath(ctx.state, block.rows);
        if (data == null) return nothing;
        if (!Array.isArray(data)) throw new Error(`flow-ui: data_table rows at ${block.rows} must be a list`);
        const rows = tableRows(data), columns = columnsOf(ctx, block.columns, rows);
        const action = block.row_action;
        if (action == null || ctx.readonly) return dataTable(rows, columns);
        if (!isPlainRecord(action)) throw new Error('flow-ui: data_table row_action must be an object');
        const { name, payload } = action;
        if (payload != null && !isPlainRecord(payload)) throw new Error('flow-ui: data_table row_action.payload must be an object');
        return dataTable(rows, columns, row => ctx.onAction(block, { name, payload: { ...payload, row } }));
    },

    chart(block, ctx) {
        const data = valueAtPath(ctx.state, block.data);
        if (data == null) return nothing;
        if (!Array.isArray(data)) throw new Error(`flow-ui: chart data at ${block.data} must be a list`);
        if (!data.length || typeof block.x !== 'string' || !Array.isArray(block.y) || !block.y.length) return nothing;
        const points = tableRows(data), x = block.x, ys = block.y.map(String);
        const title = shown(text(ctx, block.title)), label = flowUIText(ctx.locale, 'chart_data');
        const table = () => dataTable(points, [x, ...ys].map(key => ({ key, label: key })));
        const valid = points.every(point => ys.every(key => {
            const value = point[key];
            return (typeof value === 'number' || typeof value === 'string' && value.trim()) && Number.isFinite(Number(value));
        }));
        const chart = !valid || !ys[0] ? null : block.kind === 'pie' ? pieChart(points, x, ys[0]) : xyChart(String(block.kind), points, x, ys, ctx.locale);
        return html`<figure class="fu-chart" data-kind=${block.kind}>
            ${title ? html`<figcaption class="title">${title}</figcaption>` : nothing}
            ${chart ? html`<div role="img" aria-label=${title || label}>${chart.svg}</div>
                <div class="legend">${chart.legend.map(({ label, color, dashed }) => html`<span>
                    <svg aria-hidden="true" width="17" height="10"><path d="M0 5H17" stroke=${color}
                        stroke-width="3" stroke-dasharray=${dashed ? '4 3' : nothing}></path></svg>${label}</span>`)}</div>
                <details><summary>${label}</summary>${table()}</details>` : table()}
        </figure>`;
    },

    json_view(block, ctx) {
        const value = valueAtPath(ctx.state, block.path);
        if (value === undefined) return nothing;
        const title = shown(text(ctx, block.title));
        return html`<div class="fu-card">
            ${title !== '' ? html`<div class="head">${title}</div>` : ''}
            <pre class="fu-json">${JSON.stringify(value, null, 2)}</pre>
        </div>`;
    },

    file_card(block, ctx) {
        if (block.file !== null) {
            const file = valueAtPath(ctx.state, block.file);
            if (file === undefined || file === null) return nothing;
            return fileCard(ctx, file);
        }
        return sessionFile(ctx, block.file_id);
    },

    file_list(block, ctx) {
        const files = valueAtPath(ctx.state, block.files);
        if (files === undefined || files === null) return nothing;
        if (!Array.isArray(files)) throw new Error(`flow-ui: file_list at ${block.files} must be a list`);
        if (files.length === 0) return html`<div class="fu-empty"><strong>${flowUIText(ctx.locale, 'files_empty')}</strong></div>`;
        return html`<div class="fu-file-list">${files.map((file) => fileCard(ctx, file))}</div>`;
    },
});
