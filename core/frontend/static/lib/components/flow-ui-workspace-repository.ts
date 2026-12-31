import { css, html, nothing, type LitElement } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { flowUIGlyph } from '../flow-ui/utils/glyph.js';
import { flowUIText } from '../flow-ui/utils/text.js';
import type { BranchOperation } from '../utils/desktop-ipc/BranchOperation.js';
import type { RepositoryAction } from '../utils/desktop-ipc/RepositoryAction.js';
import type { RepositoryReview } from '../utils/desktop-ipc/RepositoryReview.js';

const repositoryStyles = css`
    .repository { width: min(650px, 94vw); overflow: auto; overscroll-behavior: contain; }
    .repository .revision { display: flex; align-items: center; gap: var(--space-2); margin-top: var(--space-3); }
    .repository code { margin-inline-start: auto; color: var(--text-secondary); }
    .repository pre {
        max-height: 32dvh; margin: var(--space-2) 0; overflow: auto; background: var(--bg-secondary);
        padding: var(--space-3); border-radius: var(--radius-md); font: var(--text-sm)/1.55 var(--font-mono);
    }
    .repo-heading, .repo-tools, .repo-file summary { display: flex; align-items: center; gap: var(--space-2); }
    .repo-tools { gap: var(--space-1); }
    .repository button { flex: none; inline-size: 34px; block-size: 34px; padding: 0; justify-content: center; border-radius: var(--radius-full); }
    .repo-path { color: var(--text-secondary); flex: 1; min-width: 0; }
    .repository [data-action=repo-confirm], .repository [data-action=repo-change] {
        background: var(--accent-subtle); color: var(--accent);
    }
    .repository [data-action=repo-restore]:hover { background: color-mix(in srgb, var(--error) 12%, transparent); }
    .repo-confirm { display: flex; gap: var(--space-2); align-items: center;
        padding: var(--space-2); background: var(--bg-secondary); border-radius: var(--radius-md); }
    .repository :is(.repo-confirm,.repo-action) p { margin: 0; flex: 1; }
    .repo-heading { flex-wrap: wrap; color: var(--text-secondary); padding-block: var(--space-3); }
    .repo-heading > span:first-child { flex: 1; }
    .repo-totals { white-space: nowrap; font-variant-numeric: tabular-nums; }
    .repo-confirm, .repo-confirm .repo-tools { flex-wrap: wrap; }
    .repository .repo-confirm p { flex-basis: 100%; }
    .repo-confirm .repo-tools { margin-inline-start: auto; }
    .repo-confirm .repo-tools button {
        inline-size: auto; block-size: auto; min-height: var(--control-height-compact);
        max-width: 100%; padding: var(--space-2) var(--space-3);
    }
    .repo-file { position: relative; border-block-start: 1px solid var(--border-subtle); }
    .repo-file .file-tools { position: absolute; inset-inline-end: 0; top: 2px; }
    .repo-file summary { border-radius: var(--radius-md); min-height: 38px; padding-block: 0; color: var(--text-primary); font-weight: var(--font-medium); }
    .repo-file:has(.file-tools) summary { margin-inline-end: 40px; }
    .repo-file:has([data-action=repo-transfer]) summary { margin-inline-end: 80px; }
    @media (pointer: coarse), (max-width: 560px) {
        .repository .repo-tools button { min-height: var(--control-min-tap-target); }
        .repository button { inline-size: var(--platform-bottom-nav-tap-target); block-size: var(--platform-bottom-nav-tap-target); }
        .repo-file summary { min-height: 48px; }
        .repo-file:has(.file-tools) summary { margin-inline-end: 48px; }
        .repo-file:has([data-action=repo-transfer]) summary { margin-inline-end: 96px; }
    }
    .repo-file summary:hover { background: var(--bg-secondary); }
    .repo-file summary span:first-child { flex: 1; min-width: 0; }
    .repo-file summary span:not(:first-child) { font: var(--text-sm) var(--font-mono); }
    .repository .added, .repo-done { color: var(--success); }
    .repository .removed { color: var(--error); }
    .repo-file .hunk { color: var(--text-secondary); }
    .repo-file pre { padding-inline: 0; tab-size: 4; }
    .repo-file pre span { display: block; width: max-content; min-width: 100%; padding-inline: var(--space-3); }
    .repo-file pre :is(.added,.removed) { background: color-mix(in srgb, currentColor 9%, transparent); }
    .repo-bar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
        margin-top: var(--space-2); padding: var(--space-1); background: var(--bg-secondary); border-radius: var(--radius-md); }
    .hunk-block { background: var(--bg-secondary); margin-bottom: var(--space-2); border-radius: var(--radius-md); }
    .hunk-block pre { margin: 0; padding-top: 0; border-radius: 0 0 var(--radius-md) var(--radius-md); }
    .repo-tools.hunk-tools { flex-wrap: wrap; background: var(--bg-secondary); border-radius: var(--radius-md); }
    .repo-tools.hunk-tools button { inline-size: auto; gap: var(--space-1); padding-inline: var(--space-2); font-size: var(--text-sm); }
    .repo-tools.hunk-tools code { flex: 1; min-width: 0; padding-inline: var(--space-2); }
    @media (max-width: 520px) {
        .repo-tools.hunk-tools code { flex-basis: 100%; padding-block-start: var(--space-2); }
        .repo-tools.hunk-tools button { flex: 1; min-width: 0; block-size: auto; }
    }
    .repo-form { display: grid; gap: var(--space-2); padding-block: var(--space-3); }
    .repo-form platform-field, .repo-form p { min-width: 0; }
    .repo-form .repo-confirm { align-items: stretch; flex-direction: column; padding: var(--space-3); }
    .repo-form .repo-tools { justify-content: flex-end; }
    .repo-form small { line-height: 1.5; }
    .repository .repo-url { display: block; user-select: text; color: var(--accent); }
    .repo-action { display: flex; align-items: center; gap: var(--space-3); border-block-start: 1px solid var(--border-subtle); margin-top: var(--space-4); padding-top: var(--space-3); }
`;

export type ReviewRepository = (action: RepositoryAction) => Promise<RepositoryReview>;

type Edit = BranchOperation | Extract<RepositoryAction, { kind: 'restore' | 'transfer' | 'checkpoint' }>;

function changePreview(patch: string) {
    const lines = patch.replace(/\n$/, '').split('\n');
    const start = lines.findIndex(line => line.startsWith('@@ '));
    const body = start < 0 ? lines : lines.slice(start);
    let added = 0, removed = 0;
    const rows = body.map(line => {
        const tone = line.startsWith('+') ? 'added' : line.startsWith('-') ? 'removed'
            : line.startsWith('@@ ') ? 'hunk' : '';
        if (tone === 'added') added++;
        if (tone === 'removed') removed++;
        return html`<span class=${tone}>${line}${'\n'}</span>`;
    });
    return { added, removed, rows };
}

function totals(changes: { added: number; removed: number }[]) {
    return changes.reduce((sum, item) => ({ added: sum.added + item.added, removed: sum.removed + item.removed }),
        { added: 0, removed: 0 });
}

/** Only the host performs Git operations. No review content goes to chat or storage. */
export class WorkspaceRepository {
    private review: RepositoryReview | null = null;
    private pending: RepositoryAction['kind'] | null = null;
    private generation = 0;
    private failed = '';
    private choice: Edit | null = null;
    private completed: Edit['kind'] | null = null;

    constructor(private readonly host: LitElement) {
        const sheet = repositoryStyles.styleSheet;
        const root = host.shadowRoot;
        if (sheet && root) root.adoptedStyleSheets = [...root.adoptedStyleSheets, sheet];
    }

    reset() {
        this.generation++;
        this.pending = null;
        this.choice = null;
        this.completed = null;
        this.failed = '';
        this.review = null;
        this.host.requestUpdate();
    }

    private async run(request: ReviewRepository, action: RepositoryAction) {
        if (this.pending) return;
        const generation = ++this.generation;
        this.pending = action.kind;
        this.choice = null;
        this.completed = null;
        this.failed = '';
        this.host.requestUpdate();
        try {
            const review = await request(action);
            if (generation !== this.generation) return;
            this.review = review;
            if (action.kind === 'branch') this.completed = action.operation.kind;
            else if (action.kind === 'transfer' || action.kind === 'restore' || action.kind === 'checkpoint') {
                this.completed = action.kind;
            }
        } catch {
            if (generation === this.generation) {
                this.failed = action.kind === 'branch' ? 'repo_failed_' + action.operation.kind : 'repo_failed';
                this.review = null;
            }
        } finally {
            if (generation === this.generation) {
                this.pending = null;
                this.host.requestUpdate();
            }
        }
    }

    open(request: ReviewRepository) {
        this.host.renderRoot.querySelector<HTMLDialogElement>('.repository')?.showModal();
        void this.run(request, { kind: 'inspect' });
    }

    render(locale: string, request: ReviewRepository) {
        const label = (key: string) => flowUIText(locale, key);
        const dialog = () => this.host.renderRoot.querySelector<HTMLDialogElement>('.repository');
        const review = this.review;
        const files = review ? review.changes.map(file => {
            const parts = (file.hunks.length ? file.hunks : [file.header]).map(changePreview);
            return { file, parts, ...totals(parts) };
        }) : [];
        const sum = totals(files);
        const busy = this.pending !== null;
        const locked = busy && this.pending !== 'inspect';
        const inspect = () => void this.run(request, { kind: 'inspect' });
        const comparing = !!review && review.base !== review.head;
        const compare = () => review?.checkpoint && void this.run(request, { kind: 'compare', checkpoint: review.checkpoint });
        const refresh = () => comparing ? compare() : inspect();
        const choose = (action: Edit | null) => {
            this.choice = action;
            this.completed = null;
            this.host.requestUpdate();
        };
        const icon = (name: string, glyph: string, hint: string, click: (event: Event) => void, disabled = busy) =>
            html`<button type="button" data-action=${'repo-' + name} title=${label(hint)}
                aria-label=${label(hint)} ?disabled=${disabled} @click=${click}>${flowUIGlyph(glyph, 19)}
                ${name.endsWith('-hunk') || name === 'confirm' || name === 'cancel' ? label(hint) : nothing}</button>`;
        const renderConfirmation = (action: Exclude<Edit, BranchOperation>, detail: string) => {
            const operation = action.kind + ('hunk' in action && action.hunk !== null ? '_hunk' : '');
            return html`<div class="repo-confirm">
                <p role="alert">${label('repo_question_' + operation)} <strong dir="auto">${detail}</strong></p>
                <div class="repo-tools">
                    ${icon('cancel', 'close', 'project_cancel', () => choose(null))}
                    ${icon('confirm', 'check', 'repo_' + operation, () => this.run(request, action))}
                </div>
            </div>`;
        };
        const branches = review?.branches;
        const current = review?.workspace.git_branch;
        const targets = Object.keys(branches?.targets ?? {});
        const first = targets.find(name => name === 'main' || name === 'master') ?? targets[0] ?? '';
        const form = this.choice && (this.choice.kind === 'commit' || this.choice.kind === 'merge' || this.choice.kind === 'publish')
            ? this.choice : null;
        const field = (key: string, value: string, change: (next: string) => void, values?: string[]) =>
            html`<platform-field data-field=${key} type=${values ? 'enum' : 'string'} mode="edit" pill-density="compact"
                .label=${label('repo_' + key)} .value=${value}
                .config=${values ? { values: values.map(item => ({ value: item, label: item })) } : {}}
                @change=${(e: CustomEvent<{ value: string }>) => change(e.detail.value ?? '')}></platform-field>`;
        const branchEditor = (op: BranchOperation) => {
            if (!review || !branches || !current) return nothing;
            const ready = op.kind === 'merge' ? !!op.tip && !review.status
                : !!op.title.trim() && op.title.length <= 150 && (op.kind === 'commit' || (!!op.target && !!op.destination));
            const note = op.kind === 'publish'
                ? (op.destination.startsWith('github.com/') ? 'repo_github' : 'repo_gitverse')
                : op.kind === 'merge' && review.status ? 'repo_dirty' : 'repo_question_' + op.kind;
            return html`<div class="repo-form">
                <strong>${label('repo_' + op.kind)}</strong>
                ${op.kind === 'merge' ? field('source', op.source, source =>
                    choose({ ...op, source, tip: branches.targets[source] ?? '' }), targets) : nothing}
                ${op.kind === 'publish' ? html`
                    ${field('destination', op.destination, destination => choose({ ...op, destination }), branches.destinations)}
                    ${field('target', op.target, target => choose({ ...op, target }), targets)}` : nothing}
                ${op.kind !== 'merge' ? field('message', op.title, title => choose({ ...op, title })) : nothing}
                <div class="repo-confirm">
                    <p>${op.kind === 'commit' ? current : op.kind === 'merge'
                        ? `${op.source} → ${current}` : `${current} → ${op.target}`}<small>${label(note)}</small></p>
                    <div class="repo-tools">
                        ${icon('cancel', 'close', 'project_cancel', () => choose(null))}
                        ${icon('confirm', 'check', 'repo_' + op.kind, () => this.run(request,
                            { kind: 'branch', head: review.head, branch: current, operation: op }), !ready || busy)}
                    </div>
                </div>
            </div>`;
        };
        const title = label('repo_title');
        return html`<dialog class="access-panel repository" aria-labelledby="repo-title" aria-busy=${busy}
            @cancel=${(event: Event) => { if (locked) event.preventDefault(); }}
            @close=${() => this.reset()}>
            <div class="group">
                <h2 id="repo-title">${title}</h2>
                ${icon('refresh', 'refresh', 'repo_refresh', refresh)}
                ${icon('close', 'close', 'project_cancel', () => dialog()?.close(), locked)}
            </div>
            ${busy ? html`<p role="status">${label('repo_pending')}</p>` : nothing}
            ${this.failed ? html`<p role="alert">${label(this.failed)}</p>` : nothing}
            ${!review ? nothing : html`
                <div class="revision">${flowUIGlyph('git-branch', 16)}
                    <strong dir="auto">${review.workspace.git_branch}</strong>
                    <code title=${review.head}>${review.head.slice(0, 10)}</code>
                </div>
                <div class="repo-path" dir="auto">${review.workspace.workspace_folder}</div>
                ${form ? branchEditor(form) : html`<div class="repo-bar">
                <div class="repo-tools">
                    ${icon('checkpoint', 'save', 'repo_checkpoint', () =>
                        choose({ kind: 'checkpoint', head: review.head, previous: review.checkpoint }))}
                    ${review.checkpoint && review.checkpoint !== review.head
                        ? icon('compare', 'layers', comparing ? 'repo_head' : 'repo_compare', comparing ? inspect : compare)
                        : nothing}
                </div>
                ${current && current !== 'HEAD' && branches ? html`<div class="repo-tools branch-tools">
                    ${branches.digest ? icon('commit', 'git-commit', 'repo_commit', () =>
                        choose({ kind: 'commit', digest: branches.digest!, title: '' })) : nothing}
                    ${first ? icon('merge', 'git-merge', 'repo_merge', () =>
                        choose({ kind: 'merge', source: first, tip: branches.targets[first] ?? '' })) : nothing}
                    ${first && branches.destinations.length ? icon('publish', 'git-pull-request', 'repo_publish', () =>
                        choose({ kind: 'publish', target: first, destination: branches.destinations[0]!, title: branches.subject })) : nothing}
                </div>` : nothing}
                </div>`}
                ${review.published ? html`<code class="repo-url" dir="ltr">${review.published}</code>` : nothing}
                ${this.choice?.kind === 'checkpoint' ? renderConfirmation(this.choice, review.workspace.workspace_folder) : nothing}
                ${this.completed ? html`<p class="repo-done" role="status">${label('repo_done_' + this.completed)}</p>` : nothing}
                ${form ? nothing : html`${review.status ? html`<details class="repo-status">
                    <summary>${label('repo_status')}</summary><pre tabindex="0">${review.status}</pre>
                </details>` : html`<p>${label('repo_clean')}</p>`}
                ${review.changes.length ? html`<div class="repo-heading">
                    <span>${label(comparing ? 'repo_since' : 'repo_diff')} · ${review.changes.length}</span>
                    ${comparing ? html`<code>${review.base.slice(0, 10)}</code>` : nothing}
                    ${review.truncated ? nothing : html`<span class="repo-totals"><span class="added">+${sum.added}</span> <span class="removed">−${sum.removed}</span></span>`}
                </div>` : comparing ? html`<p>${label('repo_same')}</p>` : nothing}
                ${files.map(({ file, parts, added, removed }) => {
                    const choice = this.choice && 'id' in this.choice && this.choice.id === file.id ? this.choice : null;
                    const controls = (hunk: number | null) => {
                        const edit = (kind: 'restore' | 'transfer') => (event: Event) => {
                            const button = event.currentTarget;
                            if (button instanceof HTMLElement) button.closest('.repo-file')?.querySelector('details')?.setAttribute('open', '');
                            choose({ kind, base: review.base, id: file.id, hunk });
                        };
                        const suffix = hunk === null ? '' : '-hunk';
                        return html`<div class=${hunk === null ? 'repo-tools file-tools' : 'repo-tools hunk-tools'}
                            role="group" aria-label=${file.label}>
                            ${hunk === null ? nothing : html`<code>${file.hunks[hunk]?.split('\n', 1)[0]}</code>`}
                            ${icon('restore' + suffix, 'undo', hunk === null ? 'repo_restore' : 'repo_restore_hunk', edit('restore'))}
                            ${review.alternate ? icon('transfer' + suffix, 'forward',
                                hunk === null ? 'repo_transfer' : 'repo_transfer_hunk', edit('transfer')) : nothing}
                        </div>`;
                    };
                    const confirmation = (hunk: number | null) => choice && choice.hunk === hunk
                        ? renderConfirmation(choice, choice.kind === 'transfer' ? review.alternate ?? '' : file.label) : nothing;
                    return keyed(file.id, html`<article class="repo-file">
                        <details>
                            <summary><span dir="auto">${file.label}</span>
                                <span class="added">+${added}</span><span class="removed">−${removed}</span></summary>
                            ${confirmation(null)}
                            ${parts.map((part, index) => file.editable && parts.length > 1 ? html`
                                <div class="hunk-block">
                                    ${controls(index)}${confirmation(index)}
                                    <pre tabindex="0" dir="ltr">${part.rows.slice(1)}</pre>
                                </div>`
                                : html`<pre tabindex="0" dir="ltr">${part.rows}</pre>`)}
                            ${!file.editable ? html`<small>${label('repo_preview_only')}</small>` : nothing}
                        </details>
                        ${file.editable ? controls(null) : nothing}
                    </article>`);
                })}
                ${review.truncated ? html`<p role="status">${label('repo_clipped')}</p>` : nothing}
                <div class="repo-action">
                    <div><p>${label(review.alternate ? 'repo_switch_hint' : 'repo_hint')}</p>
                        ${review.alternate ? html`<strong dir="auto">${review.alternate}</strong>` : nothing}</div>
                    ${icon('change', review.alternate ? 'folder' : 'git-branch', review.alternate ? 'repo_switch' : 'repo_create',
                        () => this.run(request, review.alternate ? { kind: 'switch' } : { kind: 'isolate', base: review.head }))}
                </div>`}`}
        </dialog>`;
    }
}
