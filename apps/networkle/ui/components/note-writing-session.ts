/** The same note can be reopened while a write is in flight. Keep only
 * unacknowledged edits, scoped to this platform session and workspace. */
type TextFields = { name: string; description: string };
type Write = (patch: Partial<TextFields>) => Promise<string | null>;
const pending = new WeakMap<object, Map<string, NoteWritingSession>>();

export class NoteWritingSession {
    private timer?: ReturnType<typeof setTimeout>;
    private saving: Promise<void> | undefined;
    private accepted: TextFields;
    current: TextFields;
    error = '';
    changed: (() => void) | undefined;

    static resume(bus: object, key: string): NoteWritingSession | undefined {
        return pending.get(bus)?.get(key);
    }

    constructor(private bus: object, readonly key: string, initial: TextFields, readonly entityId: string) {
        this.accepted = initial;
        this.current = initial;
    }

    get dirty(): boolean {
        return this.current.name !== this.accepted.name || this.current.description !== this.accepted.description;
    }

    get busy(): boolean { return Boolean(this.saving); }

    edit(fields: TextFields, write: Write): void {
        this.current = fields;
        clearTimeout(this.timer);
        if (!this.dirty && !this.busy) {
            this.error = '';
            pending.get(this.bus)?.delete(this.key);
            return;
        }
        let drafts = pending.get(this.bus);
        if (!drafts) {
            drafts = new Map();
            pending.set(this.bus, drafts);
        }
        drafts.set(this.key, this);
        if (!this.error) this.timer = setTimeout(() => void this.flush(write), 750);
    }

    async flush(write: Write): Promise<void> {
        clearTimeout(this.timer);
        if (this.saving) return this.saving;
        if (!this.dirty) return;
        this.error = '';
        this.saving = this.drain(write).finally(() => {
            this.saving = undefined;
            if (!this.dirty) {
                this.error = '';
                pending.get(this.bus)?.delete(this.key);
            }
            this.changed?.();
        });
        this.changed?.();
        return this.saving;
    }

    private async drain(write: Write): Promise<void> {
        while (this.dirty) {
            const snapshot = this.current;
            const patch: Partial<TextFields> = {};
            if (snapshot.name !== this.accepted.name) patch.name = snapshot.name;
            if (snapshot.description !== this.accepted.description) patch.description = snapshot.description;
            const error = await write(patch);
            if (error) {
                clearTimeout(this.timer);
                this.error = error;
                return;
            }
            this.accepted = snapshot;
        }
    }
}

/** Map rendered prose back to the Markdown source, including repeated text
 * and inline formatting. Clicking whitespace or using the keyboard appends. */
export function writingOffset(event: MouseEvent, root: ShadowRoot, source: string): number {
    const element = event.currentTarget;
    if (!(element instanceof HTMLElement) || !event.detail) return source.length;
    const caret = document.caretPositionFromPoint?.(event.clientX, event.clientY, { shadowRoots: [root] });
    if (!caret || !element.contains(caret.offsetNode)) return source.length;
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
    let offset = 0;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const text = node.textContent ?? '';
        if (!text.trim() && node !== caret.offsetNode) continue;
        const start = source.indexOf(text, offset);
        if (start < 0) continue;
        if (node === caret.offsetNode) return start + caret.offset;
        offset = start + text.length;
    }
    return source.length;
}
