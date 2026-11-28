/**
 * Заголовок страницы на острове. Один размер, вес и трекинг
 * у page-header и у шапки витрины.
 */

import { css } from 'lit';

export const pageTitleStyles = css`
    .title {
        margin: 0;
        font-size: var(--text-3xl);
        font-weight: var(--font-bold);
        color: var(--text-primary);
        letter-spacing: var(--tracking-tight);
    }
`;
