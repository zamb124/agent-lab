import browserSuite, { launchUiBrowser } from './web-test-runner.config.ts';

export default {
    ...browserSuite,
    concurrentBrowsers: 2,
    files: [
        'tests/frontend_core/touch/**/*.spec.ts',
        'tests/ui/design-system/components/platform-field-array/contract.spec.ts',
        'tests/frontend_core/browser/office/document-editor-stage.spec.ts',
        'tests/frontend_core/browser/stock/tsd-commit-opacity.spec.ts',
    ],
    browsers: [launchUiBrowser('chromium', 2), launchUiBrowser('webkit', 3)],
};
