/**
 * Общие THREE-хелперы для мини-графа и (при необходимости) основного канваса.
 */

import { isPlainRecord } from '@platform/lib/events/payload.js';

import { cssVar } from '@platform/lib/utils/css-var.js';
import { graphColors } from './graph-colors.js';

import type { Object3D } from 'three';
import type { ForceGraph3DInstance, LinkObject, NodeObject } from '3d-force-graph';

let three: typeof import('three');
// The vendor exports the default node shape even though graphData accepts custom rows.
type GraphConstructor = new <N extends NodeObject, L extends LinkObject<N>>(container: HTMLElement) => ForceGraph3DInstance<N, L>;
let Graph: GraphConstructor;

export async function loadGraph3D(): Promise<void> {
    const [library, graph] = await Promise.all([import('three'), import('3d-force-graph')]);
    three = library;
    Graph = graph.default as GraphConstructor;
}

export function createGraph3D<N extends NodeObject = NodeObject, L extends LinkObject<N> = LinkObject<N>>(container: HTMLElement) {
    // The WebGL adapter parses an explicit alpha channel and rejects CSS 'transparent'.
    return new Graph<N, L>(container).backgroundColor('rgba(0,0,0,0)').linkOpacity(0.75);
}

export function graphThree() {
    return three;
}

export function finiteOrZero(value: unknown): number {
    if (typeof value === 'number' && Number.isFinite(value)) return value;
    return 0;
}

export function firstGraphText(values: readonly unknown[]): string {
    for (const value of values) {
        if (typeof value === 'string' && value.length > 0) return value;
        if (typeof value === 'number' && Number.isFinite(value) && value !== 0) return String(value);
    }
    return '';
}

export function storedWeight(map: Map<string, number>, id: string): number {
    const current = map.get(id);
    return current === undefined ? 0 : current;
}

export interface GraphNodeSpriteOptions {
    title?: unknown;
    subtitle?: unknown;
    titleColor?: unknown;
    subtitleColor?: unknown;
    titleFontSize?: number;
    subtitleFontSize?: number;
    maxTitleLength?: number;
    maxSubtitleLength?: number;
}

interface MatteSphereNodeLike {
    size?: number;
    color?: unknown;
    name?: unknown;
    id?: unknown;
    graph_weight_subtitle?: unknown;
}

interface MatteSphereOptions {
    nodeRelSize?: unknown;
    labelColor?: unknown;
    labelFontSize?: unknown;
    subtitleColor?: unknown;
}

// Базовый промежуточный радиус (до умножения на nodeRelSize) для каждого уровня.
// Итоговый радиус = r * nodeRelSize * 0.5; r = base + ratio * BONUS.
// Хранится как r^3, чтобы Math.cbrt в canvas вернул ровно r.
export const GRAPH_NODE_BASE_RADIUS_ROOT = 1.5;
export const GRAPH_NODE_BASE_RADIUS_LEVEL = 1.0;
export const GRAPH_NODE_WEIGHT_BONUS_MAX = 2.5;

/**
 * Сумма весов инцидентных рёбер по id узла для текущего среза графа.
 * Петля (source === target) учитывает вес один раз.
 */
export function aggregateIncidentWeightsByNode(edges: unknown): Map<string, number> {
    const map = new Map<string, number>();
    if (!Array.isArray(edges)) {
        return map;
    }
    for (const raw of edges) {
        if (!isPlainRecord(raw)) continue;
        const sourceId = raw.source_id || raw.source_entity_id || raw.source;
        const targetId = raw.target_id || raw.target_entity_id || raw.target;
        if (typeof sourceId !== 'string' || typeof targetId !== 'string') {
            continue;
        }
        const edgeWeight = typeof raw.weight === 'number' && Number.isFinite(raw.weight) ? raw.weight : 1;
        if (sourceId === targetId) {
            map.set(sourceId, storedWeight(map, sourceId) + edgeWeight);
        } else {
            map.set(sourceId, storedWeight(map, sourceId) + edgeWeight);
            map.set(targetId, storedWeight(map, targetId) + edgeWeight);
        }
    }
    return map;
}

export function maxIncidentWeightOrOne(weightByNodeId: Map<string, number>): number {
    let max = 0;
    for (const v of weightByNodeId.values()) {
        if (v > max) {
            max = v;
        }
    }
    return Math.max(1, max);
}

export function computeGraphNodeDisplaySize(level: number, totalWeight: number, maxWeight: number): number {
    const baseR = level === 0 ? GRAPH_NODE_BASE_RADIUS_ROOT : GRAPH_NODE_BASE_RADIUS_LEVEL;
    const safeMax = maxWeight > 0 ? maxWeight : 1;
    const weightRatio = Math.min(1, totalWeight / safeMax);
    const r = baseR + weightRatio * GRAPH_NODE_WEIGHT_BONUS_MAX;
    // Возвращаем куб r, чтобы Math.cbrt(size) в canvas вернул ровно r.
    // Итоговый визуальный радиус = r * nodeRelSize * 0.5.
    return r * r * r;
}

export function createGraphTextSprite(text: unknown, color: string, fontSize = 16, maxLength = 20) {
    if (!three || typeof three.CanvasTexture !== 'function' || typeof three.Sprite !== 'function') {
        throw new Error('THREE.js is not available for text sprite rendering');
    }
    const baseText = typeof text === 'string' && text.trim().length > 0 ? text.trim() : 'entity';
    const labelText = baseText.length > maxLength ? `${baseText.slice(0, maxLength - 1)}\u2026` : baseText;
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    if (!context) {
        throw new Error('Cannot create 2d canvas context for text sprite');
    }
    context.font = `700 ${fontSize}px Inter, sans-serif`;
    const textWidth = Math.max(24, Math.ceil(context.measureText(labelText).width));
    canvas.width = textWidth + 18;
    canvas.height = fontSize + 12;
    context.font = `700 ${fontSize}px Inter, sans-serif`;
    context.fillStyle = color;
    context.textBaseline = 'middle';
    context.shadowColor = cssVar('--island-bg', 'transparent');
    context.shadowBlur = 6;
    context.lineWidth = 4;
    context.strokeStyle = context.shadowColor;
    context.strokeText(labelText, 8, canvas.height / 2);
    context.fillText(labelText, 8, canvas.height / 2);
    const texture = new three.CanvasTexture(canvas);
    texture.needsUpdate = true;
    const material = new three.SpriteMaterial({
        map: texture,
        transparent: true,
        depthTest: false,
        depthWrite: false,
    });
    const sprite = new three.Sprite(material);
    const scale = fontSize >= 20 ? 0.07 : 0.06;
    sprite.scale.set(canvas.width * scale, canvas.height * scale, 1);
    sprite.renderOrder = 999;
    return sprite;
}

/**
 * Плоскость с текстом вдоль ребра: локальный X — направление подписи, нормаль к камере в {@link positionGraphLinkLabelMesh}.
 */
export function createGraphLinkLabelPlane(text: unknown, color: string, fontSize = 13, maxLength = 22) {
    const THREE = three;
    if (!THREE || typeof THREE.CanvasTexture !== 'function' || typeof THREE.PlaneGeometry !== 'function') {
        throw new Error('THREE.js is not available for link label rendering');
    }
    const baseText = typeof text === 'string' && text.trim().length > 0 ? text.trim() : '';
    const labelText = baseText.length === 0
        ? '-'
        : (baseText.length > maxLength ? `${baseText.slice(0, maxLength - 1)}\u2026` : baseText);
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    if (!context) {
        throw new Error('Cannot create 2d canvas context for link label');
    }
    context.font = `600 ${fontSize}px Inter, sans-serif`;
    const textWidth = Math.max(28, Math.ceil(context.measureText(labelText).width));
    canvas.width = textWidth + 14;
    canvas.height = fontSize + 10;
    context.font = `600 ${fontSize}px Inter, sans-serif`;
    context.fillStyle = color;
    context.textBaseline = 'middle';
    context.shadowColor = cssVar('--island-bg', 'transparent');
    context.shadowBlur = 5;
    context.lineWidth = 3;
    context.strokeStyle = context.shadowColor;
    context.strokeText(labelText, 7, canvas.height / 2);
    context.fillText(labelText, 7, canvas.height / 2);
    const texture = new THREE.CanvasTexture(canvas);
    texture.needsUpdate = true;
    const scale = fontSize >= 18 ? 0.065 : 0.056;
    const planeW = canvas.width * scale;
    const planeH = canvas.height * scale;
    const geom = new THREE.PlaneGeometry(planeW, planeH);
    const material = new THREE.MeshBasicMaterial({
        map: texture,
        transparent: true,
        depthTest: false,
        depthWrite: false,
        side: THREE.DoubleSide,
    });
    const mesh = new THREE.Mesh(geom, material);
    mesh.renderOrder = 999;
    return mesh;
}

/**
 * Позиционирует подпись ребра: текст лежит в плоскости линии и направлен к камере.
 *
 * @param {*} mesh
 * @param {{ x: number, y: number, z: number }} start
 * @param {{ x: number, y: number, z: number }} end
 * @param {{ x: number, y: number, z: number } | null | undefined} cameraPosition
 */
export function positionGraphLinkLabelMesh(mesh: Object3D, start: { x: number; y: number; z: number }, end: { x: number; y: number; z: number }, cameraPosition: { x: number; y: number; z: number } | null | undefined): boolean {
    const THREE = three;
    if (!mesh || !THREE || !start || !end) {
        return false;
    }
    const dx = end.x - start.x;
    const dy = end.y - start.y;
    const dz = end.z - start.z;
    const len = Math.hypot(dx, dy, dz);
    if (len < 1e-7) {
        return false;
    }
    const dir = new THREE.Vector3(dx / len, dy / len, dz / len);
    const mid = new THREE.Vector3(
        (start.x + end.x) * 0.5,
        (start.y + end.y) * 0.5,
        (start.z + end.z) * 0.5,
    );
    const cam = cameraPosition && typeof cameraPosition.x === 'number'
        ? new THREE.Vector3(cameraPosition.x, cameraPosition.y, cameraPosition.z)
        : new THREE.Vector3(0, 0, 280);
    const viewDir = new THREE.Vector3().subVectors(cam, mid).normalize();
    let normal = new THREE.Vector3().crossVectors(dir, viewDir);
    if (normal.length() < 1e-3) {
        normal = new THREE.Vector3().crossVectors(dir, new THREE.Vector3(0, 0, 1));
        if (normal.length() < 1e-3) {
            normal = new THREE.Vector3().crossVectors(dir, new THREE.Vector3(0, 1, 0));
        }
    }
    normal.normalize();
    const planeUp = new THREE.Vector3().crossVectors(normal, dir).normalize();
    const lift = Math.min(14, len * 0.1);
    const pos = mid.clone().addScaledVector(normal, lift);
    const rotMat = new THREE.Matrix4().makeBasis(dir, planeUp, normal);
    mesh.quaternion.setFromRotationMatrix(rotMat);
    mesh.position.copy(pos);
    return true;
}

/**
 * Подпись узла: основная строка + опциональная вторая (например суммарный вес связей).
 */
export function createGraphNodeLabelSprite(options: GraphNodeSpriteOptions) {
    const {
        title,
        subtitle,
        titleColor,
        subtitleColor,
        titleFontSize = 24,
        subtitleFontSize = 14,
        maxTitleLength = 28,
        maxSubtitleLength = 32,
    } = options;
    const sub = typeof subtitle === 'string' && subtitle.trim().length > 0 ? subtitle.trim() : '';
    if (!sub) {
        return createGraphTextSprite(title, typeof titleColor === 'string' ? titleColor : graphColors.title, titleFontSize, maxTitleLength);
    }
    if (!three || typeof three.CanvasTexture !== 'function' || typeof three.Sprite !== 'function') {
        throw new Error('THREE.js is not available for text sprite rendering');
    }
    const baseTitle = typeof title === 'string' && title.trim().length > 0 ? title.trim() : 'entity';
    const line1 = baseTitle.length > maxTitleLength ? `${baseTitle.slice(0, maxTitleLength - 1)}\u2026` : baseTitle;
    const line2 = sub.length > maxSubtitleLength ? `${sub.slice(0, maxSubtitleLength - 1)}\u2026` : sub;

    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    if (!context) {
        throw new Error('Cannot create 2d canvas context for text sprite');
    }
    const padX = 8;
    const padY = 6;
    const gap = 2;
    context.font = `700 ${titleFontSize}px Inter, sans-serif`;
    const w1 = Math.ceil(context.measureText(line1).width);
    context.font = `600 ${subtitleFontSize}px Inter, sans-serif`;
    const w2 = Math.ceil(context.measureText(line2).width);
    const innerW = Math.max(24, w1, w2);
    canvas.width = innerW + padX * 2;
    canvas.height = padY + titleFontSize + gap + subtitleFontSize + padY;

    const strokeCol = cssVar('--island-bg', 'transparent');

    context.textBaseline = 'top';
    context.shadowColor = strokeCol;
    context.shadowBlur = 6;

    context.font = `700 ${titleFontSize}px Inter, sans-serif`;
    context.fillStyle = typeof titleColor === 'string' ? titleColor : graphColors.title;
    context.lineWidth = 4;
    context.strokeStyle = strokeCol;
    const y1 = padY;
    context.strokeText(line1, padX, y1);
    context.fillText(line1, padX, y1);

    const subCol = typeof subtitleColor === 'string' && subtitleColor.trim().length > 0
        ? subtitleColor.trim()
        : (typeof titleColor === 'string' ? titleColor : graphColors.title);
    context.font = `600 ${subtitleFontSize}px Inter, sans-serif`;
    context.fillStyle = subCol;
    context.lineWidth = 3;
    const y2 = padY + titleFontSize + gap;
    context.strokeText(line2, padX, y2);
    context.fillText(line2, padX, y2);

    const texture = new three.CanvasTexture(canvas);
    texture.needsUpdate = true;
    const material = new three.SpriteMaterial({
        map: texture,
        transparent: true,
        depthTest: false,
        depthWrite: false,
    });
    const sprite = new three.Sprite(material);
    const scale = titleFontSize >= 20 ? 0.07 : 0.06;
    sprite.scale.set(canvas.width * scale, canvas.height * scale, 1);
    sprite.renderOrder = 999;
    return sprite;
}

/**
 * Матовая сфера + подпись, как на основном graph-canvas.
 */
export function createMatteSphereNodeGroup(node: MatteSphereNodeLike, options: MatteSphereOptions) {
    const THREE = three;
    if (!THREE) {
        throw new Error('THREE.js is not available');
    }
    const nodeRelSize = typeof options.nodeRelSize === 'number' ? options.nodeRelSize : 4;
    const labelColor = typeof options.labelColor === 'string' ? options.labelColor : graphColors.title;
    const labelFontSize = typeof options.labelFontSize === 'number' ? options.labelFontSize : 16;
    const subtitleColor = typeof options.subtitleColor === 'string' ? options.subtitleColor : labelColor;
    const radius = Math.cbrt(node.size || 1) * nodeRelSize * 0.5;
    const geometry = new THREE.SphereGeometry(radius, 32, 24);
    const material = new THREE.MeshStandardMaterial({
        color: typeof node.color === 'string' && node.color || graphColors.node,
        roughness: 0.75,
        metalness: 0.05,
    });
    const sphere = new THREE.Mesh(geometry, material);
    const group = new THREE.Group();
    group.add(sphere);
    const subtitle = typeof node.graph_weight_subtitle === 'string' && node.graph_weight_subtitle.trim().length > 0
        ? node.graph_weight_subtitle.trim()
        : '';
    const sprite = subtitle
        ? createGraphNodeLabelSprite({
            title: firstGraphText([node.name, node.id]),
            subtitle,
            titleColor: labelColor,
            subtitleColor,
            titleFontSize: labelFontSize,
            subtitleFontSize: Math.max(11, Math.floor(labelFontSize * 0.58)),
            maxTitleLength: 20,
            maxSubtitleLength: 28,
        })
        : createGraphTextSprite(firstGraphText([node.name, node.id]), labelColor, labelFontSize, 20);
    sprite.position.set(0, radius + 3, 0);
    group.add(sprite);
    return group;
}
