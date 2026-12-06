import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'

type Item = {
  id: string; kind: string; status: string; label: string
  detail?: string; command?: string; exit_code?: number; started_at?: string; finished_at?: string
}
const runtime = { agent: 'codex', model: 'activity-fixture-model', provider: 'openai', effort: 'medium' }
const at = '2026-12-06T01:00:00Z'
const command = "python3 -c 'print(1)'"

// All API requests are intercepted. These are UI fixtures, never model runs.
async function fixture(page: Page, running = true) {
  const project = (id: string, name: string) => ({
    id, name, goal: 'UI activity fixture only.', status: running ? 'running' : 'completed',
    current_stage: 'pilot', mode: 'collaborative', language: 'zh', is_demo: false,
    runtime, batch_runtime: runtime, created_at: at, plan_version: 1,
    max_steps: 8, max_minutes: 20, budget_used_steps: 2, run_seconds: 12,
  })
  const projects = [project('activity-a', 'Activity project A'), project('activity-b', 'Activity project B')]
  const run = (id: string, role: string, status: string, stage = 'pilot') => ({
    id, role, status, stage, created_at: at, requested_runtime: runtime, resolved_runtime: runtime,
    is_demo: false, thread_id: `fixture-${id}`,
  })
  const runs: Record<string, ReturnType<typeof run>[]> = {
    'activity-a': [run('run-old', 'lead', 'completed', 'ideas'), run('run-current', 'worker', running ? 'running' : 'completed')],
    'activity-b': [run('run-b', 'reviewer', running ? 'running' : 'completed')],
  }
  const items: Record<string, Item[]> = {
    'run-old': [{ id: 'historical-read', kind: 'file', status: 'completed', label: '历史资料读取', detail: '这是之前独立运行的记录。', finished_at: at }],
    'run-current': [{ id: 'context-command', kind: 'command', status: running ? 'running' : 'completed', label: '读取当前项目资料', command, started_at: at }],
    'run-b': [{ id: 'project-b-check', kind: 'tool', status: running ? 'running' : 'completed', label: '项目 B 的独立核验', started_at: at }],
  }
  const failures = new Set<string>()
  const gates = new Map<string, { enter: () => void; released: Promise<void> }>()
  const requests: { method: string; path: string }[] = []
  await page.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname
    requests.push({ method: request.method(), path })
    if (request.method() !== 'GET') return route.fulfill({ status: 405, json: { detail: 'This fixture accepts GET only.' } })
    if (path.endsWith('/files')) return route.fulfill({ json: { files: [], truncated: false } })
    if (path === '/api/runtimes') return route.fulfill({ json: { runtimes: [{
      id: 'codex', name: 'Codex', installed: true, ready: true, default_model: runtime.model,
      default_provider: 'openai', default_effort: 'medium',
      models: [{ id: runtime.model, name: runtime.model, provider: 'openai', efforts: ['medium'], default_effort: 'medium' }], capabilities: {},
    }] } })
    if (path === '/api/status') return route.fulfill({ json: { codex: { ready: true }, version: '0.2.0' } })
    if (path === '/api/projects') return route.fulfill({ json: projects })
    const match = path.match(/^\/api\/projects\/(activity-[ab])(?:\/runs\/([^/]+)\/activity)?$/)
    if (!match) return route.fulfill({ status: 501, json: { detail: `Unexpected fixture request: ${path}` } })
    const [, pid, rid] = match
    const p = projects.find(candidate => candidate.id === pid)!
    if (!rid) return route.fulfill({ json: {
      project: p, runs: runs[pid], messages: [{ id: `${pid}-message`, role: 'assistant', content: '以下仅为界面回归事件，没有执行真实研究。' }],
      references: [], artifacts: [], decisions: [], events: [],
    } })
    const gate = gates.get(rid)
    if (gate) { gates.delete(rid); gate.enter(); await gate.released }
    if (failures.has(rid)) return route.fulfill({ status: 503, json: { detail: 'Activity observation temporarily unavailable.' } })
    // Extra transport data must never become visible as a raw payload dump.
    await route.fulfill({ json: {
      run_id: rid, items: items[rid] || [], updated_at: new Date().toISOString(),
      source: p.status === 'running' ? 'live' : 'history', truncated: false,
      private_transport: { reasoning: 'DO_NOT_DISPLAY_REASONING', final_json: '{"next_action":"clarify"}' },
    } }).catch(() => { /* A project switch intentionally aborts an older in-flight request. */ })
  })
  return {
    projects, runs, items, failures, requests,
    blockNext(rid: string) {
      let enter!: () => void, release!: () => void
      const entered = new Promise<void>(resolve => { enter = resolve })
      const released = new Promise<void>(resolve => { release = resolve })
      gates.set(rid, { enter, released })
      return { entered, release }
    },
  }
}

async function openProject(page: Page, id = 'activity-a') {
  await page.goto('/')
  await page.getByLabel('切换研究项目').selectOption(id)
  return page.getByRole('region', { name: '执行过程', exact: true })
}

test('live activity updates the same item, shows recent steps, and collapses when the run ends', async ({ page }) => {
  const f = await fixture(page)
  f.items['run-current'] = [
    ...Array.from({ length: 7 }, (_, i) => ({ id: `step-${i}`, kind: 'file', status: 'completed', label: `可检查步骤 ${i}`, finished_at: at })),
    f.items['run-current'][0],
  ]
  const activity = await openProject(page)
  const heading = activity.locator('.activity-heading')
  await expect(heading).toHaveAttribute('aria-expanded', 'true')
  await expect(activity.locator('.activity-row')).toHaveCount(6)
  await expect(activity.getByText('可检查步骤 0', { exact: true })).toHaveCount(0)
  const row = activity.locator('[data-activity-id="context-command"]')
  await expect(row).toHaveClass(/is-running/)
  await expect(activity).not.toContainText('DO_NOT_DISPLAY_REASONING')
  await expect(activity).not.toContainText('next_action')
  await page.screenshot({ path: '../test-results/activity-running-light.png' })

  f.items['run-current'] = f.items['run-current'].map(item => item.id === 'context-command'
    ? { ...item, status: 'completed', finished_at: at, exit_code: 0, detail: '读取完成，证据已保留。' } : item)
  await expect(row).toHaveClass(/is-completed/, { timeout: 10000 })
  await expect(row).toHaveCount(1)
  await expect(activity.locator('.activity-row')).toHaveCount(6)
  f.projects[0].status = 'completed'
  f.runs['activity-a'][1].status = 'completed'
  await expect(heading).toHaveAttribute('aria-expanded', 'false', { timeout: 10000 })
  await expect(activity.locator('.activity-list')).toHaveCount(0)
  expect(f.requests.every(request => request.method === 'GET')).toBeTruthy()
})

test('completed runs keep commands folded and let the user inspect earlier run activity', async ({ page }) => {
  const f = await fixture(page, false)
  const activity = await openProject(page)
  await expect(activity.locator('.activity-heading')).toHaveAttribute('aria-expanded', 'false')
  await activity.locator('.activity-heading').click()
  const disclosure = activity.locator('.activity-command')
  await expect(disclosure).toHaveCount(1)
  await expect(disclosure).not.toHaveAttribute('open', '')
  await expect(disclosure.locator('pre')).not.toBeVisible()
  await disclosure.locator('summary').click()
  await expect(disclosure.locator('pre')).toBeVisible()
  await expect(disclosure.locator('pre')).toHaveText(command)
  await activity.getByLabel('查看运行').selectOption('run-old')
  await expect(activity.locator('.activity-heading')).toHaveAttribute('aria-expanded', 'true')
  await expect(activity.getByText('历史资料读取', { exact: true })).toBeVisible()
  await expect(activity.getByText('读取当前项目资料', { exact: true })).toHaveCount(0)
  expect(f.requests.every(request => request.method === 'GET')).toBeTruthy()
})

test('network errors preserve recent activity and late responses cannot leak into another project', async ({ page }) => {
  const f = await fixture(page)
  const activity = await openProject(page)
  await expect(activity.getByText('读取当前项目资料', { exact: true })).toBeVisible()
  f.failures.add('run-current')
  await expect(activity.locator('.activity-warning')).toBeVisible({ timeout: 10000 })
  await expect(activity.locator('.activity-warning')).toContainText(/重连|重试|重新连接/)
  await expect(activity.getByText('读取当前项目资料', { exact: true })).toBeVisible()
  await expect(page.locator('.project-status').last()).toHaveText('研究进行中')

  f.failures.delete('run-current')
  const gate = f.blockNext('run-current')
  try {
    await gate.entered
    await page.getByLabel('切换研究项目').selectOption('activity-b')
    await expect(activity.getByText('项目 B 的独立核验', { exact: true })).toBeVisible()
    gate.release()
    await expect(activity.locator('[data-activity-id="project-b-check"]')).toHaveCount(1)
    await expect(activity.getByText('读取当前项目资料', { exact: true })).toHaveCount(0)
    await expect(page.getByRole('heading', { name: 'Activity project B', exact: true })).toBeVisible()
    expect(f.requests.every(request => request.method === 'GET')).toBeTruthy()
  } finally { gate.release() }
})

test('activity remains bilingual and usable on a compact screen', async ({ page }) => {
  const f = await fixture(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.locator('.home-project-card').filter({ hasText: 'Activity project A' }).click()
  const activity = page.getByRole('region', { name: '执行过程', exact: true })
  await expect(page.getByRole('button', { name: '展开侧边栏', exact: true })).toBeVisible()
  await expect(activity.locator('.activity-heading')).toHaveAttribute('aria-expanded', 'true')
  await expect(activity.getByLabel('查看运行')).toBeVisible()
  await page.getByRole('button', { name: 'Switch to English', exact: true }).click()
  const english = page.getByRole('region', { name: 'Activity', exact: true })
  await expect(english).toBeVisible()
  await expect(english.getByLabel('View run')).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Message to the research assistant' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
  await page.screenshot({ path: '../test-results/activity-mobile-light.png' })
  await page.getByRole('button', { name: '切换到中文', exact: true }).click()
  await expect(page.getByRole('region', { name: '执行过程', exact: true })).toBeVisible()
  expect(f.requests.every(request => request.method === 'GET')).toBeTruthy()
})
