import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  timeout: 120_000,
  expect: { timeout: 20_000 },
  reporter: 'list',
  // One Electron window at a time: the app holds a single-instance lock.
  workers: 1,
  fullyParallel: false,
})
