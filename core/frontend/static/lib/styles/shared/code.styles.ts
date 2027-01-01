import { css } from 'lit';

/** Контейнер кода. Тема, высота и режим переноса зависят от редактора. */
export const codeBlock = css`
    box-sizing: border-box;
    max-width: 100%;
    overflow-x: auto;
    border-radius: var(--radius-md);
    font-family: var(--font-mono);
`;

/** Короткая вставка в тексте. Для кода внутри pre оформление задаёт блок. */
export const inlineCode = css`
    border-radius: var(--radius-inset);
    padding: 0.1em 0.35em;
    font-family: var(--font-mono);
    font-size: 0.9em;
    overflow-wrap: anywhere;
`;

/** The editor and the local-file approval use the same insertion and removal cues. */
export const changeLineStyles = css`
    .diff .line[data-kind=added], .count[data-kind=added] { --change-tone: var(--success); }
    .diff .line[data-kind=removed], .count[data-kind=removed] { --change-tone: var(--error); }
    .diff .line:is([data-kind=added], [data-kind=removed]) {
        background: color-mix(in oklab, var(--change-tone) 10%, transparent);
        border-inline-start-color: var(--change-tone);
    }
`;
