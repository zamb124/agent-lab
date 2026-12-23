import sharedSpecs from './scripts/testing/touch-shared.json' with { type: 'json' };
import browserSuite, { launchUiBrowser } from './web-test-runner.config.ts';

const browsers = [launchUiBrowser('chromium', 2), launchUiBrowser('webkit', 3)];

export default {
    ...browserSuite,
    // WTR applies concurrency per engine. Split one page budget across both.
    browsers,
    concurrentBrowsers: browsers.length,
    concurrency: Math.max(1, Math.floor(browserSuite.concurrency / browsers.length)),
    files: [
        'tests/frontend_core/touch/**/*.spec.ts',
        ...sharedSpecs,
    ],
};
