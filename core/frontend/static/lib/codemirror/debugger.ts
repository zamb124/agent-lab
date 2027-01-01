import type { SyntaxNode, Tree } from '@lezer/common';
import { ensureSyntaxTree, syntaxTree } from '@codemirror/language';
import { type EditorState, type Range, type Text } from '@codemirror/state';
import {
    activateHover, closeHoverTooltips, Decoration, EditorView, hasHoverTooltips, hoverTooltip,
    keymap, lineNumbers, WidgetType,
} from '@codemirror/view';

export interface Inspection {
    hint(name: string): { text: string; changed: boolean } | null;
    inspect(path: (string | number)[], outside: boolean, local: boolean): HTMLElement | null;
}

const functionNodes = new Set([
    'FunctionDefinition', 'FunctionDeclaration', 'FunctionExpression', 'ArrowFunction',
    'MethodDeclaration', 'FunctionDecl', 'MethodDecl', 'FuncLiteral', 'LambdaExpression',
]);

// A parse tree is immutable and shared across step transactions. A reparse or
// language switch gets a new identity. No runtime values enter the index.
const indexes = new WeakMap<Tree, ReturnType<typeof bindings>>();
function bindings(state: EditorState, tree: Tree) {
    function declare(names: Map<number, Set<string>>, scope: number, name: string) {
        const locals = names.get(scope) ?? new Set<string>();
        locals.add(name);
        names.set(scope, locals);
    }
    const blocks = new Map<number, Set<string>>();
    const methods: number[] = [];
    const assignments: {node: SyntaxNode; name: string; end: number}[] = [];
    tree.iterate({
        enter(ref) {
            if (/^(?:VariableName|VariableDefinition|DefName|variableName(?:\.definition)?)$/.test(ref.name)) {
                const row = state.doc.lineAt(ref.from);
                const tail = state.sliceDoc(ref.to, row.to);
                if (/^\s*(?:(?::\s*[\w.[\]<>?, |]+)?\s*(?:[:+*/%&|-]?=(?!=|>))|\+\+|--)/.test(tail)
                    && !/\.\s*$/.test(state.sliceDoc(row.from, ref.from))) {
                    assignments.push({node: ref.node, name: state.sliceDoc(ref.from, ref.to), end: row.to});
                }
            }
            // StreamLanguage (C#) emits a flat token stream, including method definitions.
            if (ref.name === 'variableName.definition' && /^\s*\(/.test(state.sliceDoc(ref.to, ref.to + 32))) {
                methods.push(ref.from);
            }
            if (ref.name !== 'VariableDefinition' && ref.name !== 'DefName') return;
            let block = ref.node.parent;
            while (block && block.name !== 'Block') {
                if (functionNodes.has(block.name)) return;
                block = block.parent;
            }
            if (!block) return;
            declare(blocks, block.from, state.sliceDoc(ref.from, ref.to));
        },
    });
    methods.reverse();
    const binding = (node: SyntaxNode, symbol: string) => {
        for (let cursor: SyntaxNode | null = node; cursor; cursor = cursor.parent) {
            if (functionNodes.has(cursor.name)) return cursor.from;
            if (cursor.name === 'Block' && blocks.get(cursor.from)?.has(symbol)) return cursor.from;
        }
        return methods.find(start => start <= node.from) ?? -1;
    };
    const declarations = new Map<number, Set<string>>();
    for (const {node, name} of assignments) {
        declare(declarations, binding(node, name), name);
    }
    return {binding, declarations, assignments: assignments.reverse()};
}

const identifier = /[$_\p{ID_Start}][$\p{ID_Continue}]*/u;
const segment = /(?:\?\.|\.)\s*([$_\p{ID_Start}][$\p{ID_Continue}]*)|(?:\?\.?)?\[\s*(?:(-?\d+)|"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')\s*\]/uy;

function keyText(text: string): string {
    return text.replace(/\\(['"\\])/g, '$1');
}

// Only member names and literal keys are data paths. Never evaluate an expression.
export function debugPath(state: EditorState, pos: number, side: -1 | 1) {
    const line = state.doc.lineAt(pos);
    const offset = pos - line.from;
    const tree = syntaxTree(state);
    const node = tree.resolveInner(pos, side);
    if (/comment/i.test(node.name)) return null;
    const inString = /string/i.test(node.name);
    const words = new RegExp(identifier, 'gu');
    for (const word of line.text.matchAll(words)) {
        const first = word.index;
        if (first > offset) break;
        if (/[.$\p{ID_Continue}]/u.test(line.text[first - 1] ?? '')) continue;
        // The entire apparent expression may itself be quoted text, e.g.
        // a log message containing data["key"]. Only its root must be code.
        if (inString && /string|comment/i.test(tree.resolveInner(line.from + first, 1).name)) continue;
        const path: (string | number)[] = [word[0]];
        let start = first, end = first + word[0].length;
        while (end <= line.length) {
            if (start <= offset && offset <= end && (!inString || line.text[start] === '[')) {
                if (/^\s*\(/.test(line.text.slice(end)) && path.length > 1) return null;
                return { from: line.from + start, to: line.from + end, path, node };
            }
            // Match a literal lookup before consuming ".get" as a member.
            if (inString && line.text.startsWith('.get(', end)) {
                const key = /^\.get\(\s*(['"])([^'"]*)\1/.exec(line.text.slice(end));
                if (key && key[2] !== undefined && offset >= end + 5 && offset <= end + key[0].length) {
                    return { from: line.from + end + 5, to: line.from + end + key[0].length, path: [...path, key[2]], node };
                }
            }
            segment.lastIndex = end;
            const member = segment.exec(line.text);
            if (!member) break;
            start = end;
            end = segment.lastIndex;
            if (member[1] !== undefined) {
                start = end - member[1].length;
                path.push(member[1]);
            } else {
                if (line.text[start] === '?') start += line.text[start + 1] === '.' ? 2 : 1;
                path.push(member[2] === undefined ? keyText(member[3] ?? member[4] ?? '') : Number(member[2]));
            }
        }
    }
    return null;
}

class ValueHint extends WidgetType {
    constructor(readonly label: string, readonly changed: boolean) { super(); }

    override eq(other: ValueHint) {
        return this.label === other.label && this.changed === other.changed;
    }

    override toDOM() {
        const dom = document.createElement('span');
        dom.className = 'cm-debug-hint' + (this.changed ? ' cm-debug-changed' : '');
        dom.textContent = this.label;
        return dom;
    }
}

function inspectAtPause(state: EditorState, active: number, data: Inspection, ranges: Range<Decoration>[]) {
    const line = state.doc.line(active);
    const tree = ensureSyntaxTree(state, line.to, 40) ?? syntaxTree(state);
    let index = indexes.get(tree);
    if (!index) {
        index = bindings(state, tree);
        indexes.set(tree, index);
    }
    const {binding, declarations, assignments} = index;
    const current = tree.resolveInner(line.from + Math.max(0, line.text.search(/\S/)), 1);
    const visible = (node: SyntaxNode, name: string) => binding(node, name) === binding(current, name);
    const hints = new Map<string, Range<Decoration>>();
    for (const {node, name, end} of assignments) {
        if (end >= line.from || hints.has(name)) continue;
        const hint = data.hint(name);
        if (!hint || !visible(node, name)) continue;
        const widget = new ValueHint(name + ' = ' + hint.text, hint.changed);
        hints.set(name, Decoration.widget({widget, side: 1}).range(end));
    }
    ranges.push(...hints.values());

    const hover = hoverTooltip((view, pos, side) => {
        const token = debugPath(view.state, pos, side);
        if (!token) return null;
        const name = String(token.path[0]);
        const scope = binding(token.node, name);
        const dom = data.inspect(token.path, scope !== binding(current, name), Boolean(declarations.get(scope)?.has(name)));
        if (!dom) return null;
        return {
            pos: token.from, end: token.to, above: true,
            create: () => ({
                dom,
                positioned() {
                    // CM merges diagnostics and live values in one host. Keep its bottom
                    // edge fixed while it grows, until CM measures the new height.
                    const host = dom.parentElement;
                    if (host) host.style.setProperty('--debug-anchor-height', host.offsetHeight + 'px');
                },
            }),
        };
    }, {hoverTime: 180, hideOnChange: true});
    function show(view: EditorView, pos: number) {
        activateHover(view, pos, 1, {until: tr => tr.docChanged || Boolean(tr.selection)});
        return true;
    }
    return [
        hover,
        EditorView.decorations.from(hover.active, tips => Decoration.set(tips.flatMap(tip =>
            tip.end && tip.end > tip.pos ? [Decoration.mark({class: 'cm-debug-symbol'}).range(tip.pos, tip.end)] : []))),
        keymap.of([{key: 'Mod-k', run: view => show(view, view.state.selection.main.head)}]),
        EditorView.domEventHandlers({
            pointerup(event, view) {
                if (event.pointerType === 'mouse') return false;
                const pos = view.posAtCoords({x: event.clientX, y: event.clientY});
                if (pos !== null) show(view, pos);
                return false;
            },
        }),
    ];
}

export function dismissHover(view: EditorView) {
    if (!hasHoverTooltips(view.state)) return false;
    view.dispatch({effects: closeHoverTooltips});
    return true;
}

interface SourceMark {
    line: number;
    column?: number | undefined;
    end?: number[] | undefined;
}

function sourceOffset(doc: Text, line: number, column = 1) {
    if (!Number.isInteger(line) || line < 1 || line > doc.lines) return null;
    const row = doc.line(line);
    if (!Number.isInteger(column) || column < 1 || column > row.length + 1) return null;
    return row.from + column - 1;
}

function markSource(doc: Text, mark: SourceMark | undefined, ranges: Range<Decoration>[], style: string) {
    if (!mark) return;
    const from = sourceOffset(doc, mark.line, mark.column);
    if (from === null) return;
    const to = mark.end ? sourceOffset(doc, mark.end[0]!, mark.end[1]) : null;
    if (mark.end && (to === null || to <= from)) return;
    ranges.push(Decoration.line({class: style}).range(doc.line(mark.line).from));
    if (to !== null) ranges.push(Decoration.mark({class: style + '-range'}).range(from, to));
    return mark.line;
}

export function debugGutter(state: EditorState, points: number[], active: number, toggle: (line: number) => void,
    data?: Inspection, origin?: SourceMark, selected?: SourceMark) {
    const ranges: Range<Decoration>[] = [];
    const failure = markSource(state.doc, origin, ranges, 'cm-exception-line');
    if (selected?.line !== failure) markSource(state.doc, selected, ranges, 'cm-caller-line');
    const paused = active > 0 && active <= state.doc.lines;
    if (paused) ranges.push(Decoration.line({class: 'cm-debug-line'}).range(state.doc.line(active).from));
    const inspect = paused && data ? inspectAtPause(state, active, data, ranges) : [];
    return [
        lineNumbers({
            formatNumber: number => (failure === number ? '⊗ ' : active === number ? '▶ ' : points.includes(number) ? '● ' : '') + String(number),
            domEventHandlers: {
                mousedown(view, line) {
                    toggle(view.state.doc.lineAt(line.from).number);
                    return true;
                },
            },
        }),
        inspect,
        EditorView.decorations.of(Decoration.set(ranges, true)),
    ];
}

export function revealDebugLine(doc: Text, line: number, column?: number) {
    const pos = sourceOffset(doc, line, column);
    return pos === null ? null : EditorView.scrollIntoView(pos, { y: column ? 'center' : 'nearest' });
}
