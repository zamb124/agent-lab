/**
 * Заголовок страницы на острове. Один размер, вес и трекинг
 * у page-header и у шапки витрины.
 */

import { css } from 'lit';

export const pageTitleTypography = css`
    font-size: clamp(var(--text-2xl), 2.5vw, var(--text-3xl));
    line-height: var(--leading-tight);
    font-weight: var(--font-bold);
    letter-spacing: var(--tracking-tight);
`;

export const pageTitleStyles = css`
    .title {
        ${pageTitleTypography}
        margin: 0;
        text-wrap: balance;
        color: var(--text-primary);
        overflow-wrap: anywhere;
    }
`;
