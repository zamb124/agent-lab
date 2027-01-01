import { regularIconAction } from '@platform/lib/styles/shared/button.styles.js';
import { chipLabel, chipRemove, removableChip } from '@platform/lib/styles/shared/chip.styles.js';
import { css, html, nothing } from 'lit';
import { createRef } from 'lit/directives/ref.js';
import { renderFileInput } from '@platform/lib/components/file-input.js';
import { formatFileSize } from '@platform/lib/utils/format-file-size.js';
import { resolveFileIconKey } from '@platform/lib/utils/file-icons.js';
import { fileListToPublicSearchFiles } from '../_helpers/public-search-files.js';
import '@platform/lib/components/platform-icon.js';

import { SEARCH_MODES, SEARCH_QUERY_LIMIT, type PublicSearchMode } from '../_helpers/public-search-route.js';

export const publicSearchStyles = css`
    .search-line {
        display: grid;
        grid-template-columns: var(--control-height) minmax(0, 1fr) repeat(2, var(--regular-action-size));
        align-items: center;
        column-gap: var(--toolbar-action-gap);
    }
    @media (max-width: 400px) {
        .search-shell .search-icon { display: none; }
        .search-line { grid-template-columns: minmax(0, 1fr) repeat(2, var(--regular-action-size)); }
    }
    .send-button, .icon-tool { ${regularIconAction} }
    .search-shell .mode-chip { min-height: var(--regular-action-size); }
    .file-list {
        display: flex;
        min-width: 0;
        gap: var(--space-2);
        overflow: auto;
    }
    .file-chip { ${removableChip} }
    .file-label {
        min-width: 0;
        display: inline-flex;
        align-items: baseline;
        gap: var(--space-1);
    }
    .file-name { ${chipLabel} max-width: 16rem; font-size: var(--text-sm); }
    .file-size { flex: none; color: var(--text-tertiary); }
    .file-remove { ${chipRemove} }
    .search-shell:focus-within {
        outline: var(--focus-outline);
    }
    input[type='search'] {
        min-width: 0;
        text-overflow: ellipsis;
        height: 54px;
        border: 0;
        outline: none;
        background: transparent;
        font: 500 20px/1.25 var(--font-sans);
        letter-spacing: 0;
    }
    @media (max-width: 768px) {
        .search-shell .tool-row {
            display: grid;
            grid-template-columns: minmax(0, 1fr);
            align-items: center;
            gap: var(--space-1);
            padding-top: var(--space-1);
        }
        .search-shell .mode-group {
            display: grid;
            grid-template-columns: auto minmax(min-content, 1.4fr) minmax(min-content, 1fr);
            gap: var(--space-1);
        }
        .search-shell .mode-chip {
            justify-content: center;
            font-family: var(--font-sans);
            font-size: var(--text-sm);
            text-transform: none;
            letter-spacing: var(--tracking-normal);
            height: auto;
            white-space: normal;
            line-height: var(--leading-tight);
            padding: var(--space-1);
            min-width: var(--control-height);
            overflow-wrap: normal;
        }
        .mode-chip platform-icon { display: none; }
        .search-shell .file-name { max-width: 11rem; }
    }
    @media (max-width: 360px) {
        .search-shell .mode-chip { padding-inline: calc(var(--space-1) / 2); }
    }
`;

interface SearchForm {
    query: string;
    mode: PublicSearchMode;
    followup?: boolean;
    onEscape?: () => boolean;
    placeholder: string;
    files: File[];
    t: (key: string) => string;
    onInput: (query: string) => void;
    onMode: (mode: PublicSearchMode) => void;
    onFiles: (files: File[]) => void;
    onFileError: (message: string) => void;
    onSubmit: (event: Event) => void;
}

export function renderPublicSearchForm(props: SearchForm) {
    const { t } = props;
    const inputRef = createRef<HTMLInputElement>();
    function pickFiles(event: Event) {
        if (!(event.target instanceof HTMLInputElement)) return;
        try {
            const files = fileListToPublicSearchFiles(event.target.files);
            if (files.length > 0) props.onFiles([...props.files, ...files]);
        } catch (error) {
            props.onFileError(error instanceof Error ? error.message : String(error));
        } finally {
            event.target.value = '';
        }
    }
    const fileTool = html`
        <div class="side-tools" aria-label=${t('landing.search_page.tools_group')}>
            ${renderFileInput({
                dataRole: 'public-search-files', inputRef,
                multiple: true,
                onChange: pickFiles,
            })}
            <button
                class="icon-tool"
                type="button"
                title=${t('landing.search_page.files_tool')}
                aria-label=${t('landing.search_page.files_tool')}
                @click=${() => inputRef.value?.click()}
            >
                <platform-icon name="paperclip" size="17"></platform-icon>
            </button>
        </div>
    `;
    return html`
        <form class="search-shell" @submit=${props.onSubmit}>
            <div class="search-line">
                <span class="search-icon"><platform-icon name=${props.followup ? 'reply' : 'search'} size="22"></platform-icon></span>
                <input
                    type="search"
                    data-role="public-search-input"
                    autocomplete="off"
                    maxlength=${SEARCH_QUERY_LIMIT}
                    enterkeyhint="search"
                    spellcheck="true"
                    .value=${props.query}
                    placeholder=${props.placeholder}
                    aria-label=${props.followup ? t('landing.search_page.followup') : t('landing.search_page.input_aria')}
                    @keydown=${(event: KeyboardEvent) => {
                        if (event.key === 'Escape' && !event.isComposing && props.onEscape?.()) event.preventDefault();
                    }}
                    @input=${(event: Event) => { if (event.target instanceof HTMLInputElement) props.onInput(event.target.value); }}
                />
                ${fileTool}
                <button class="send-button" type="submit" aria-label=${props.followup ? t('landing.search_page.ask') : t('landing.search_page.submit')}>
                    <platform-icon name="send" size="18"></platform-icon>
                </button>
            </div>
            <div class="tool-row">
                <div class="mode-group" role="group" aria-label=${t('landing.search_page.mode_group')}>
                    ${SEARCH_MODES.map((mode) => html`
                        <button
                            class="mode-chip"
                            type="button"
                            aria-pressed=${String(mode.key === props.mode)}
                            @click=${() => props.onMode(mode.key)}
                        >
                            <platform-icon name=${mode.icon} size="15"></platform-icon>
                            <span>${t(mode.label)}</span>
                        </button>
                    `)}
                </div>
            </div>
            ${props.files.length === 0 ? nothing : html`
                <div class="file-list" role="list" aria-label=${t('landing.search_page.selected_files')}>
                    ${props.files.map((file, index) => html`
                        <div class="file-chip" role="listitem">
                            <platform-icon file-icon name=${resolveFileIconKey(file.name, file.type)} size="18"></platform-icon>
                            <span class="file-label">
                                <span class="file-name" title=${file.name}>${file.name}</span>
                                <span class="file-size">${formatFileSize(file.size)}</span>
                            </span>
                            <button
                                class="file-remove"
                                type="button"
                                title=${t('landing.search_page.remove_file')}
                                aria-label=${t('landing.search_page.remove_file') + ' ' + file.name}
                                @click=${() => props.onFiles(props.files.filter((_, i) => i !== index))}
                            >
                                <platform-icon name="close" size="14"></platform-icon>
                            </button>
                        </div>
                    `)}
                </div>
            `}
        </form>
    `;
}
