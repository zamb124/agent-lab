/**
 * Единый расчёт viewBox для канваса редактора flow (fit / авто-центр при смене skill).
 */

import { asNumber, isPlainObject } from './flows-resolvers.js';
import { normalizedLlmToolsForCanvas, CHIPS_PER_ROW, MAX_CHIPS_SHOWN } from './flows-tool-visual.js';
import { FLOW_TERMINAL_EXTENT } from './flows-terminal-markers.js';

export const FLOW_NODE_W = 200;
export const FLOW_NODE_H = 72;

/** Высота одного ряда chip'ов (chip 28px + padding top 8px). */
export const CHIP_ROW_H = 36;

/**
 * Вычисляет высоту полосы инструментов в зависимости от количества чипов.
 *
 * @param {unknown[] | number} toolsOrCount — массив tools или их количество
 * @returns {number}
 */
export function getToolsStripH(toolsOrCount: readonly unknown[] | number) {
    const count = Array.isArray(toolsOrCount) ? toolsOrCount.length : (typeof toolsOrCount === 'number' ? toolsOrCount : 0);
    if (count === 0) return 0;
    const shown = Math.min(count, MAX_CHIPS_SHOWN);
    const rows = Math.ceil(shown / CHIPS_PER_ROW);
    return rows * CHIP_ROW_H;
}

/**
 * @param {unknown} node — нода из skillsData
 * @returns {number}
 */
export function getNodeCanvasHeight(node: unknown) {
    const tools = normalizedLlmToolsForCanvas(node);
    return FLOW_NODE_H + getToolsStripH(tools);
}

export const FIT_VIEW_PADDING = 80;

/** Множитель размера кадра по bbox (меньше 1 — сильнее «приближает» контент). */
export const FIT_VIEW_FRAME_FACTOR = 1;

/**
 * Нижняя граница размера viewBox в координатах канваса: при 1–2 нодах bbox маленький,
 * без минимума SVG растягивает ноду на весь экран.
 */
export const FIT_VIEW_MIN_W = 1100;
export const FIT_VIEW_MIN_H = 680;

export const FLOWS_EDITOR_DEFAULT_VIEWBOX = Object.freeze({ x: 0, y: 0, w: 1600, h: 1000 });

/**
 * Чувствительность ctrl/meta + wheel / pinch: экспонента по нормализованному deltaY.
 * Тачпад шлёт много мелких pixel-delta — множитель близок к 1; колесо мыши — крупнее шаг.
 */
export const WHEEL_ZOOM_SENSITIVITY = 0.0015;

/** Макс. |deltaY| (в pixel-эквиваленте) на одно wheel-событие → ~±12% к viewBox. */
export const WHEEL_ZOOM_DELTA_CLAMP = 80;

/**
 * Множитель размера viewBox для wheel/pinch zoom.
 * deltaY > 0 → отдаление (factor > 1), deltaY < 0 → приближение (factor < 1).
 *
 * @param {number} deltaY
 * @param {number} [deltaMode=0] — WheelEvent.deltaMode (0=pixel, 1=line, 2=page)
 * @returns {number}
 */
export function wheelZoomViewBoxFactor(deltaY: number, deltaMode = 0) {
    if (typeof deltaY !== 'number' || !Number.isFinite(deltaY) || deltaY === 0) {
        return 1;
    }
    let dy = deltaY;
    if (deltaMode === 1) {
        dy *= 16;
    } else if (deltaMode === 2) {
        dy *= 800;
    }
    const clamped = Math.max(-WHEEL_ZOOM_DELTA_CLAMP, Math.min(WHEEL_ZOOM_DELTA_CLAMP, dy));
    return Math.exp(clamped * WHEEL_ZOOM_SENSITIVITY);
}

/**
 * Масштабирует viewBox вокруг точки канваса (обычно курсор), сохраняя её на экране.
 *
 * @param {{ x: number, y: number, w: number, h: number }} viewBox
 * @param {number} factor — множитель w/h (>1 отдаляет)
 * @param {number} pivotX
 * @param {number} pivotY
 * @returns {{ x: number, y: number, w: number, h: number }}
 */
export function zoomViewBoxAroundPoint(viewBox: { x: number; y: number; w: number; h: number }, factor: number, pivotX: number, pivotY: number) {
    if (!(factor > 0) || !Number.isFinite(factor)) {
        throw new Error('zoomViewBoxAroundPoint: factor must be a positive finite number');
    }
    if (!(viewBox.w > 0) || !(viewBox.h > 0)) {
        throw new Error('zoomViewBoxAroundPoint: viewBox.w/h must be positive');
    }
    const zoomedW = viewBox.w * factor;
    const zoomedH = viewBox.h * factor;
    const rx = (pivotX - viewBox.x) / viewBox.w;
    const ry = (pivotY - viewBox.y) / viewBox.h;
    return {
        x: pivotX - rx * zoomedW,
        y: pivotY - ry * zoomedH,
        w: zoomedW,
        h: zoomedH,
    };
}

/**
 * @param {unknown[]} nodes — массив нод skillsData (pos_x, pos_y)
 * @returns {{ x: number, y: number, w: number, h: number } | null} null если нод нет
 */
export function computeFitViewBox(
    nodes: unknown[], frame?: { width: number; height: number; space: number; offset: number },
) {
    if (!Array.isArray(nodes) || nodes.length === 0) {
        return null;
    }
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const n of nodes) {
        if (!isPlainObject(n)) throw new Error('computeFitViewBox: node object required');
        const x = asNumber(n.pos_x);
        const y = asNumber(n.pos_y);
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        const nh = getNodeCanvasHeight(n);
        if (x + FLOW_NODE_W > maxX) maxX = x + FLOW_NODE_W;
        if (y + nh > maxY) maxY = y + nh;
    }
    minX -= FLOW_TERMINAL_EXTENT;
    maxX += FLOW_TERMINAL_EXTENT;
    const pad = FIT_VIEW_PADDING;
    const w0 = (maxX - minX) + pad * 2;
    const h0 = (maxY - minY) + pad * 2;
    const cx = minX - pad + w0 / 2;
    const cy = minY - pad + h0 / 2;
    let w = w0 * FIT_VIEW_FRAME_FACTOR;
    let h = h0 * FIT_VIEW_FRAME_FACTOR;
    if (w < FIT_VIEW_MIN_W) w = FIT_VIEW_MIN_W;
    if (h < FIT_VIEW_MIN_H) h = FIT_VIEW_MIN_H;
    if (frame && frame.space > 0 && frame.height > 0) {
        // The SVG still fills the canvas. Centre the selection in the unobstructed part.
        const unit = Math.max(w / frame.space, h / frame.height);
        return {
            x: cx - unit * (frame.offset + frame.space / 2), y: cy - unit * frame.height / 2,
            w: unit * frame.width, h: unit * frame.height,
        };
    }
    return {
        x: cx - w / 2,
        y: cy - h / 2,
        w,
        h,
    };
}
