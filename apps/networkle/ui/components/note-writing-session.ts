/** The same note can be reopened while a write is in flight. Keep only
 * unacknowledged edits, scoped to this platform session and workspace. */
type NoteFields = { name: string; description: string; note_date: string; tags: string[] };
type Write = (patch: Partial<NoteFields>) => Promise<string | null>;
const pending = new WeakMap<object, Map<string, NoteWritingSession>>();

export class NoteWritingSession {
    private timer?: ReturnType<typeof setTimeout>;
    private saving: Promise<void> | undefined;
    private accepted: NoteFields;
    current: NoteFields;
    textActive = false;
    error = '';
    changed: (() => void) | undefined;

    static resume(bus: object, key: string): NoteWritingSession | undefined {
        return pending.get(bus)?.get(key);
    }

    constructor(private bus: object, readonly key: string, initial: NoteFields, readonly entityId: string) {
        this.accepted = initial;
        this.current = initial;
    }

    private changes(): Partial<NoteFields> {
        const { name, description, note_date, tags } = this.current;
        const patch: Partial<NoteFields> = {};
        if (name !== this.accepted.name) patch.name = name;
        if (description !== this.accepted.description) patch.description = description;
        if (note_date !== this.accepted.note_date) patch.note_date = note_date;
        const previous = this.accepted.tags;
        if (tags.length !== previous.length || tags.some((tag, i) => tag !== previous[i])) patch.tags = tags;
        return patch;
    }

    get dirty(): boolean { return Object.keys(this.changes()).length > 0; }

    get busy(): boolean { return Boolean(this.saving); }

    edit(fields: NoteFields, write: Write): void {
        this.current = fields;
        clearTimeout(this.timer);
        if (!this.dirty && !this.busy) {
            this.error = '';
            pending.get(this.bus)?.delete(this.key);
            this.changed?.();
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
            const error = await write(this.changes());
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
