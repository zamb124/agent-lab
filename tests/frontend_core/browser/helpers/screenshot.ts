import { executeServerCommand } from '@web/test-runner-commands';

export function shot(stage: Element, path: string) {
    const { x, y, width, height } = stage.getBoundingClientRect();
    return executeServerCommand('review-screenshot', { path, x, y, width, height });
}
