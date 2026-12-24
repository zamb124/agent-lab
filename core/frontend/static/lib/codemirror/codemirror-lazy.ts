/**
 * codemirror-lazy — lazy-чанк CodeMirror для всех платформенных редакторов.
 * Динамический import этого модуля резолвится esbuild в отдельный чанк:
 * тяжёлый CodeMirror не грузится до первого редактора.
 *
 * Один модуль на всю платформу — так же, как prosemirror-lazy: несколько
 * копий @codemirror/state ломают StateField/ViewPlugin между редакторами.
 */
export { Compartment, EditorState, RangeSetBuilder, StateField } from '@codemirror/state';
export {
    Decoration,
    EditorView,
    MatchDecorator,
    ViewPlugin,
    WidgetType,
    highlightActiveLine,
    highlightActiveLineGutter,
    hoverTooltip,
    keymap,
    lineNumbers,
    placeholder,
    tooltips,
} from '@codemirror/view';
export {
    defaultKeymap,
    history,
    historyKeymap,
    indentLess,
    indentMore,
    indentWithTab,
} from '@codemirror/commands';
import { autocompletion } from '@codemirror/autocomplete';
export { autocompletion };
export { LSPClient } from '@codemirror/lsp-client';
import { keymap } from '@codemirror/view';
import {
    findReferencesKeymap, formatKeymap, hoverTooltips, jumpToDefinitionKeymap,
    renameKeymap, serverCompletionSource, serverDiagnostics, signatureHelp,
} from '@codemirror/lsp-client';

export function languageServerExtensions() {
    return [
        autocompletion({ override: [serverCompletionSource], interactionDelay: 0 }),
        hoverTooltips(),
        signatureHelp(),
        serverDiagnostics(),
        keymap.of([...formatKeymap, ...renameKeymap, ...jumpToDefinitionKeymap, ...findReferencesKeymap]),
    ];
}
export {
    StreamLanguage,
    bracketMatching,
    defaultHighlightStyle,
    foldGutter,
    indentOnInput,
    syntaxHighlighting,
} from '@codemirror/language';
export { oneDark } from '@codemirror/theme-one-dark';
export { python } from '@codemirror/lang-python';
export { json } from '@codemirror/lang-json';
export { javascript } from '@codemirror/lang-javascript';
export { go } from '@codemirror/lang-go';
export { html } from '@codemirror/lang-html';

import { StreamLanguage } from '@codemirror/language';
import { csharp as csharpMode } from '@codemirror/legacy-modes/mode/clike';

export function csharp() {
    return StreamLanguage.define(csharpMode);
}

import { Decoration, EditorView, lineNumbers } from '@codemirror/view';
import type { Text } from '@codemirror/state';

export function debugGutter(doc: Text, points: number[], active: number, toggle: (line: number) => void) {
    const decorations = active && active <= doc.lines
        ? [Decoration.line({ class: 'cm-debug-line' }).range(doc.line(active).from)] : [];
    return [
        lineNumbers({
            formatNumber: number => (active === number ? '▶ ' : points.includes(number) ? '● ' : '') + String(number),
            domEventHandlers: {
                mousedown(view, line) {
                    toggle(view.state.doc.lineAt(line.from).number);
                    return true;
                },
            },
        }),
        EditorView.decorations.of(Decoration.set(decorations)),
    ];
}

export function revealDebugLine(doc: Text, line: number) {
    return EditorView.scrollIntoView(doc.line(line).from, { y: 'nearest' });
}
