import sharedSpecs from './scripts/testing/touch-shared.json' with { type: 'json' };
import browserSuite, { launchUiBrowser } from './web-test-runner.config.ts';

export default {
    ...browserSuite,
    concurrentBrowsers: 2,
    files: [
        'tests/frontend_core/touch/**/*.spec.ts',
        ...sharedSpecs,
    ],
    browsers: [launchUiBrowser('chromium', 2), launchUiBrowser('webkit', 3)],
};
