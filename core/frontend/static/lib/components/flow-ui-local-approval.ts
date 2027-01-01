/** Common confirmation for a local action. The host supplies the decision channel. */
import { css, html, nothing } from 'lit';
import { keyed } from 'lit/directives/keyed.js';
import { changeLineStyles } from '../styles/shared/code.styles.js';
import { flowUIText } from '../flow-ui/utils/text.js';
import type { ApprovalRequest } from '../utils/desktop-ipc/ApprovalRequest.js';
import type { ApprovalDecision } from '../utils/desktop-ipc/ApprovalDecision.js';

export const localApprovalStyles = css`
        .approval {
            margin: auto; padding: 0; border: none; color: var(--text-primary);
            width: min(560px, calc(100% - 2 * var(--space-4))); max-height: 85dvh;
            background: var(--bg-elevated); border-radius: var(--radius-xl);
        }
        .approval::backdrop { background: color-mix(in srgb, var(--bg-primary) 70%, transparent); }
        .card {
            padding: var(--space-5); border-radius: inherit;
            border: 1px solid var(--border-default); overflow-wrap: anywhere;
        }
        .card summary { padding-block: var(--space-2); cursor: pointer; color: var(--text-secondary); }
        .card .target { font-size: var(--text-base); display: block; white-space: pre-wrap; overflow-wrap: anywhere; }
        .card .origin strong { display: block; }
        .card .origin details { margin-top: var(--space-1); }
        .card .origin small { margin-top: var(--space-1); }
        .card h3 { margin: 0 0 var(--space-2); font-size: var(--text-lg); }
        .card .origin {
            margin-block: var(--space-3); padding: var(--space-3); border-radius: var(--radius-md);
            background: var(--bg-secondary); overflow-wrap: anywhere; font-size: var(--text-sm);
        }
        .origin small { display: block; color: var(--text-secondary); }
        .card .tool { line-height: 1.5; margin-block: var(--space-2); font-size: var(--text-sm); color: var(--text-secondary); }
        .card button:focus-visible, .card summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
        .card :is(.deny, .stop-task, .always):hover { background: var(--bg-tertiary); }
        .card .allow:hover { background: var(--accent-hover); }
        .card .stop-task { flex-basis: 100%; color: var(--text-secondary); background: transparent; border-color: transparent; }
        .card .raw-patch { display: block; }
        .card pre, .card .raw-patch {
            margin: var(--space-3) 0 0; padding: var(--space-3); border-radius: var(--radius-md);
            max-height: 32dvh; overflow: auto; background: var(--bg-secondary); font-family: var(--font-mono); font-size: var(--text-xs);
            white-space: pre-wrap; overflow-wrap: anywhere;
        }
        .card .diff { padding-inline: 0; line-height: 1.55; }
        .card .diff .line {
            display: block; padding-inline: var(--space-3); border-inline-start: 3px solid transparent;
        }
        .card .diff .meta {
            font: var(--text-xs)/1.5 var(--font-sans); color: var(--text-secondary);
            padding-block: var(--space-1); white-space: normal;
        }
        ${changeLineStyles}
        .row { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-4); }
        .row button { flex: 1 1 120px; min-height: var(--control-min-tap-target); border-radius: var(--radius-full); padding: var(--space-2); cursor: pointer; }
        .allow { border: none; background: var(--accent); color: var(--text-on-accent); font-weight: var(--font-semibold); }
        .deny, .stop-task { border: 1px solid var(--border-default); background: var(--bg-secondary); color: var(--text-primary); }
        .always {
            min-height: var(--control-min-tap-target); width: 100%; margin-top: var(--space-2); padding: var(--space-2); cursor: pointer;
            border: 1px solid var(--border-default); border-radius: var(--radius-full); background: none;
            color: var(--text-secondary); font-size: var(--text-xs);
        }
`;

const titles = new Map([
    ['local_shell', 'approval_command'], ['local_edit', 'approval_edit'], ['local_write', 'approval_write'],
    ['local_upload_file', 'approval_share'], ['local_download_file', 'approval_download'],
    ['local_move', 'approval_move'], ['local_read', 'approval_read'], ['local_mkdir', 'approval_mkdir'],
    ['local_list_dir', 'approval_list'], ['local_glob', 'approval_search'], ['local_grep', 'approval_search'],
]);

/** Keep the device's exact patch in details. Only translate metadata outside file content. */
function localDiff(diff: string, locale: string) {
    const lines = diff.split(/(?<=\n)/);
    if (lines[0]?.startsWith('--- a/') && lines[1]?.startsWith('+++ b/') && lines[2]?.startsWith('@@ ')) {
        lines.splice(0, 2);
    }
    let inHunk = false;
    return html`<pre class="diff" dir="ltr" tabindex="0">${lines.map(line => {
        const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@\s*$/.exec(line);
        if (hunk) {
            inHunk = true;
            const start = hunk[2] === '0' ? hunk[1] : hunk[2];
            return html`<span class="line meta">${flowUIText(locale, 'approval_line', { line: start! })}</span>`;
        }
        if (inHunk && line.trimEnd() === '\\ No newline at end of file') {
            return html`<span class="line meta">${flowUIText(locale, 'approval_no_newline')}</span>`;
        }
        const kind = !inHunk ? 'same' : line.startsWith('+') ? 'added' : line.startsWith('-') ? 'removed' : 'same';
        return html`<span class="line" data-kind=${kind}>${line}</span>`;
    })}</pre>`;
}

export function renderLocalApproval(request: ApprovalRequest, locale: string, agent: string | undefined,
    decide: (decision: ApprovalDecision) => void, stopTask?: () => void) {
    const { arguments: args, name, preview, origin } = request;
    const upload = name === 'local_upload_file';
    const recycle = name === 'local_delete';
    const title = recycle ? (args.recursive ? 'approval_trash_tree' : 'approval_trash')
        : titles.get(name) ?? 'approval_title';
    const path = preview?.path ?? args.path ?? args.workdir;
    const target = name === 'local_move' ? html`<bdi>${args.from}</bdi> → <bdi>${args.to}</bdi>` : path;
    const content = args.command ?? args.pattern;
    const source = name === 'local_download_file' ? args.file_id : null;
    return keyed(request.approval_id, html`<dialog class="approval" aria-labelledby="local-approval-title"
        @cancel=${(event: Event) => { event.preventDefault(); decide('reject'); }}>
        <div class="card">
            <h3 id="local-approval-title">${flowUIText(locale, title)}</h3>
            ${target ? html`<strong class="target" dir="auto">${target}</strong>` : nothing}
            ${upload ? html`<div class="tool">${flowUIText(locale, 'approval_upload')}</div>` : nothing}
            ${name === 'local_shell' ? html`<div class="tool">${flowUIText(locale, 'approval_command_hint')}</div>` : nothing}
            ${preview?.unified_diff ? localDiff(preview.unified_diff, locale) : content ? html`<pre dir="ltr" tabindex="0">${content}</pre>` : nothing}
            <div class="origin">
                ${origin ? html`
                    <strong>${agent ? html`<bdi>${agent}</bdi> · ` : nothing}<bdi>${origin.server}</bdi></strong>
                    <span>${flowUIText(locale, 'approval_folder')} · <bdi>${origin.folder}</bdi></span>
                ` : nothing}
                <details>
                    <summary>${flowUIText(locale, 'approval_details')}</summary>
                    <small>${name} · ${origin?.flow_id}</small>
                    ${source ? html`<small>${flowUIText(locale, 'approval_source')} · <bdi>${source}</bdi></small>` : nothing}
                    ${origin ? html`<small>${flowUIText(locale, 'approval_project')} · ${origin.project_id ?? flowUIText(locale, 'approval_unassigned')}</small>
                        <small>${flowUIText(locale, 'approval_session')} · ${origin.session_id}</small>
                        <small>${flowUIText(locale, 'approval_task')} · ${origin.task_id}</small>` : nothing}
                    ${preview?.unified_diff ? html`<code class="raw-patch" dir="ltr">${preview.unified_diff}</code>` : nothing}
                </details>
            </div>
            <div class="row">
                <button class="allow" @click=${() => decide('approve')}>${flowUIText(locale, 'approval_allow')}</button>
                <button class="deny" @click=${() => decide('reject')}>${flowUIText(locale, 'approval_deny')}</button>
                ${stopTask ? html`<button class="stop-task" @click=${stopTask}>${flowUIText(locale, 'cancel_waiting')}</button>` : nothing}
            </div>
            ${request.one_time !== false ? nothing : html`<button class="always" title=${flowUIText(locale, 'approval_always_hint')}
                @click=${() => decide('approve_always')}>${flowUIText(locale, 'approval_allow_always')}</button>`}
        </div>
    </dialog>`);
}
