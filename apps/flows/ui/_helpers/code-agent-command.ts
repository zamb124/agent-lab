/**
 * code-agent-command — человекочитаемая команда запуска ↔ argv (shlex-семантика).
 * Пользователь пишет `python main.py --flag "two words"`, в конфиг уходит argv-массив.
 */

export type CommandSplitResult =
    | { status: 'ok'; items: string[] }
    | { status: 'empty' }
    | { status: 'invalid'; reason: string };

/**
 * shlex-подобный разбор: одинарные/двойные кавычки, backslash-экранирование, whitespace-сплит.
 */
export function splitCommandLine(text: string): CommandSplitResult {
    const items: string[] = [];
    let current = '';
    let quote: 'single' | 'double' | null = null;
    let escape = false;
    let tokenStarted = false;
    for (const char of text) {
        if (escape) {
            current += char;
            escape = false;
            tokenStarted = true;
            continue;
        }
        if (char === '\\' && quote !== 'single') {
            escape = true;
            tokenStarted = true;
            continue;
        }
        if (quote === 'single') {
            if (char === "'") {
                quote = null;
            } else {
                current += char;
            }
            continue;
        }
        if (quote === 'double') {
            if (char === '"') {
                quote = null;
            } else {
                current += char;
            }
            continue;
        }
        if (char === "'") {
            quote = 'single';
            tokenStarted = true;
            continue;
        }
        if (char === '"') {
            quote = 'double';
            tokenStarted = true;
            continue;
        }
        if (char === ' ' || char === '\t' || char === '\n') {
            if (tokenStarted || current.length > 0) {
                items.push(current);
                current = '';
                tokenStarted = false;
            }
            continue;
        }
        current += char;
        tokenStarted = true;
    }
    if (escape) {
        return { status: 'invalid', reason: 'trailing escape' };
    }
    if (quote !== null) {
        return { status: 'invalid', reason: 'unclosed quote' };
    }
    if (tokenStarted || current.length > 0) {
        items.push(current);
    }
    if (items.length === 0) {
        return { status: 'empty' };
    }
    for (const item of items) {
        if (item.trim().length === 0) {
            return { status: 'invalid', reason: 'empty argv item' };
        }
    }
    return { status: 'ok', items };
}

function needsQuoting(item: string): boolean {
    if (item.length === 0) return true;
    return /[\s'"\\]/.test(item);
}

function quoteArgvItem(item: string): string {
    if (!needsQuoting(item)) return item;
    return `"${item.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`;
}

/** argv → человекочитаемая строка с кавычками там, где они нужны. */
export function joinArgv(items: readonly unknown[]): string {
    const parts: string[] = [];
    for (const item of items) {
        if (typeof item !== 'string') continue;
        parts.push(quoteArgvItem(item));
    }
    return parts.join(' ');
}
