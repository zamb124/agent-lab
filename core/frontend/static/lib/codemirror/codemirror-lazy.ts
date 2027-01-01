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
import { LSPClient } from '@codemirror/lsp-client';
import { StyleModule } from 'style-mod';
import DOMPurify from 'dompurify';
import { defaultHighlightStyle, type Language } from '@codemirror/language';
import { oneDarkHighlightStyle } from '@codemirror/theme-one-dark';
import { python } from '@codemirror/lang-python';
import { json } from '@codemirror/lang-json';
import { javascript } from '@codemirror/lang-javascript';
import { go } from '@codemirror/lang-go';
export { debugGutter, dismissHover, revealDebugLine } from './debugger.js';
import { keymap } from '@codemirror/view';
import {
    findReferencesKeymap, formatKeymap, hoverTooltips, jumpToDefinitionKeymap,
    renameKeymap, serverCompletionSource, serverDiagnostics, signatureHelp,
} from '@codemirror/lsp-client';

function languageServerExtensions() {
    return [
        autocompletion({ override: [serverCompletionSource], interactionDelay: 0 }),
        hoverTooltips({hoverTime: 280}),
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

// Reuse exactly the same parsers for documents and Markdown code fences.
const languages = {
    python: python(), javascript: javascript(), typescript: javascript({typescript: true}),
    go: go(), json: json(), csharp: csharp(),
};
const aliases: Record<string, string> = {py: 'python', js: 'javascript', ts: 'typescript', cs: 'csharp', 'c#': 'csharp', golang: 'go'};

export function codeLanguage(id: string) {
    const name = id.toLowerCase();
    const key = Object.hasOwn(aliases, name) ? aliases[name] : name;
    return key && Object.hasOwn(languages, key) ? languages[key as keyof typeof languages] : null;
}

function documentation(markup: string, overloads: string) {
    const content = DOMPurify.sanitize(markup, {
        RETURN_DOM_FRAGMENT: true,
        ALLOWED_TAGS: ['span', 'pre', 'code', 'em', 'strong', 'b', 'i', 'p', 'br', 'hr',
            'ul', 'ol', 'li', 'blockquote', 'h1', 'h2', 'h3', 'h4', 'table', 'thead', 'tbody', 'tr', 'th', 'td'],
        ALLOWED_ATTR: ['class'],
    });
    if (!content) return '';
    // Language servers often put all overloads into a single fenced signature.
    // Preserve the highlighted nodes and keep the first declaration in view.
    const code = content.querySelector('pre:first-child > code');
    // CSS sibling selectors skip text nodes. A line with unstyled parameters
    // between two breaks belongs to the same declaration.
    const separators = code ? [...code.querySelectorAll('br')].filter(br => br.previousSibling?.nodeName === 'BR') : [];
    const split = separators[0];
    if (code && split && /^(?:\(\w+\) )?(?:class |def |function |func |[\w.]+\()/u.test(code.textContent.trimStart())) {
        const extra = document.createElement('details');
        const summary = document.createElement('summary');
        summary.textContent = overloads + ' · ' + separators.length;
        const pre = document.createElement('pre');
        const tail = document.createElement('code');
        while (split.nextSibling) tail.append(split.nextSibling);
        split.previousSibling?.remove();
        split.remove();
        pre.append(tail);
        extra.append(summary, pre);
        code.parentElement?.after(extra);
    }
    const container = document.createElement('div');
    container.append(content);
    return container.innerHTML;
}

export function codeClient(rootUri: string, languageId: string, overloads: string) {
    // Tooltip content lives outside the editor's shadow root. Mount just the
    // generated token rules (not editor layout) in the portal document.
    for (const style of [defaultHighlightStyle, oneDarkHighlightStyle]) {
        if (style.module) StyleModule.mount(document, style.module);
    }
    return new LSPClient({
        rootUri, timeout: 20000, extensions: languageServerExtensions(),
        highlightLanguage(name): Language | null {
            const support = codeLanguage(name || languageId);
            return support && 'language' in support ? support.language : support;
        },
        sanitizeHTML: html => documentation(html, overloads),
    });
}
