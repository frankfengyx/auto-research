import { defineConfig } from '@playwright/test'
import { existsSync } from 'node:fs'

const localChrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  workers: 1,
  timeout: 45000,
  use: {
    baseURL: process.env.AUTORESEARCH_TEST_URL || 'http://127.0.0.1:5173',
    viewport: { width: 1440, height: 960 },
    launchOptions: { executablePath: process.env.CHROME_BIN || (existsSync(localChrome) ? localChrome : undefined) },
    screenshot: 'only-on-failure',
  },
})
