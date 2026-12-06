import { test, expect } from '@playwright/test'
import type { APIRequestContext, Page } from '@playwright/test'

// Real file APIs use the isolated QA data directory; no research turn is submitted.
async function projectFixture(page: Page, request: APIRequestContext) {
  const response = await request.post('/api/projects', { data: { name: `File workspace ${Date.now()}`, language: 'zh' } })
  expect(response.ok()).toBeTruthy()
  const project = await response.json()
  await page.goto('/')
  if (await page.getByRole('button', { name: '展开侧边栏', exact: true }).isVisible()) await page.getByRole('button', { name: '展开侧边栏', exact: true }).click()
  await page.getByLabel('切换研究项目').selectOption(project.id)
  await expect(page.getByRole('heading', { name: project.name, exact: true })).toBeVisible()
  return project
}
const viewer = (page: Page) => page.getByRole('complementary', { name: '产物与资料查看器' })

test('skill edits use current sha; a concurrent update preserves the draft and history stays read-only', async ({ page, request }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  const project = await projectFixture(page, request)
  const path = 'skills/research/SKILL.md'
  const url = `/api/projects/${project.id}/file?path=${encodeURIComponent(path)}`
  const original = await (await request.get(url)).json()
  await page.getByRole('button', { name: '研究 skill', exact: true }).click()
  await expect(viewer(page)).toContainText(path)
  await viewer(page).getByRole('button', { name: '编辑', exact: true }).click()
  await page.getByLabel('文件内容').fill('# 研究方法\n\n使用明确的证据判断下一步。')
  await page.screenshot({ path: '../test-results/agent-led-file-editor.png' })
  const saved = page.waitForResponse(response => response.url().endsWith('/file') && response.request().method() === 'PUT')
  await viewer(page).getByRole('button', { name: '保存', exact: true }).click()
  const first = await saved
  expect(first.request().postDataJSON().expected_sha256).toBe(original.sha256)
  expect(first.ok()).toBeTruthy()
  await expect(viewer(page).locator('.viewer-footer')).toContainText('已保存')
  const latest = await (await request.get(url)).json()
  expect(latest.text).toContain('使用明确的证据')

  await page.getByLabel('文件内容').fill('# 我的未保存草稿\n请保留这一段。')
  const external = await request.put(`/api/projects/${project.id}/file`, { data: { path, text: '# 外部更新\n来自另一个编辑者。', expected_sha256: latest.sha256 } })
  expect(external.ok()).toBeTruthy()
  await viewer(page).getByRole('button', { name: '保存', exact: true }).click()
  await expect(viewer(page).getByRole('alert')).toContainText('你的草稿仍保留')
  await expect(page.getByLabel('文件内容')).toHaveValue('# 我的未保存草稿\n请保留这一段。')
  page.once('dialog', dialog => dialog.accept())
  await viewer(page).getByRole('button', { name: '重新加载最新文件' }).click()
  await expect(viewer(page)).toContainText('来自另一个编辑者')
  await viewer(page).getByRole('button', { name: '版本历史' }).click()
  const versions = await (await request.get(`/api/projects/${project.id}/file/versions?path=${encodeURIComponent(path)}`)).json()
  const prior = versions.versions.find((item: { sha256: string }) => item.sha256 === latest.sha256)
  expect(prior).toBeTruthy()
  await viewer(page).locator('.file-versions button').filter({ hasText: latest.sha256.slice(0, 8) }).click()
  await expect(viewer(page)).toContainText('使用明确的证据判断下一步')
  await expect(viewer(page).locator('.viewer-footer')).toContainText('历史版本 · 只读')
  await expect(viewer(page).getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await expect(viewer(page).getByRole('button', { name: '编辑', exact: true })).toHaveCount(0)
  await page.screenshot({ path: '../test-results/agent-led-file-history.png' })
  expect((await (await request.get(`/api/projects/${project.id}`)).json()).runs).toHaveLength(0)
  expect(errors).toEqual([])
})

test('a missing file can be created without overwriting; unsaved navigation is explicit', async ({ page, request }) => {
  const project = await projectFixture(page, request)
  await page.getByRole('button', { name: '新文件', exact: true }).click()
  await page.getByLabel('文件路径').fill('notes/想法.md')
  await page.getByRole('button', { name: '打开', exact: true }).click()
  await expect(viewer(page)).toContainText('文件尚不存在')
  await page.getByLabel('文件内容').fill('# 新想法\n\n还没有保存。')
  page.once('dialog', dialog => dialog.dismiss())
  await page.getByRole('button', { name: '我的经验', exact: true }).click()
  await expect(page.getByLabel('文件内容')).toHaveValue('# 新想法\n\n还没有保存。')
  const saved = page.waitForResponse(response => response.url().endsWith('/file') && response.request().method() === 'PUT')
  await viewer(page).getByRole('button', { name: '保存', exact: true }).click()
  const response = await saved
  expect(response.ok()).toBeTruthy()
  expect(response.request().postDataJSON()).toEqual({ path: 'notes/想法.md', text: '# 新想法\n\n还没有保存。', expected_sha256: null })
  await expect(page.locator('.file-directory > summary').filter({ hasText: 'notes' })).toBeVisible()
  await page.locator('.file-directory > summary').filter({ hasText: 'notes' }).click()
  await expect(page.getByRole('button', { name: '想法.md', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Agent 经验', exact: true }).click()
  await expect(viewer(page)).toContainText('memory/agent.md')
  expect((await (await request.get(`/api/projects/${project.id}`)).json()).runs).toHaveLength(0)
})

test('preferences persist optional per-run limits without adding a step budget or starting research', async ({ page, request }) => {
  const project = await projectFixture(page, request)
  expect(project.max_minutes).toBeNull()
  expect(project.mode).toBe('autonomous')
  await page.getByRole('button', { name: '研究偏好', exact: true }).click()
  const preferences = page.getByRole('region', { name: '研究偏好' })
  await expect(preferences.getByLabel('可选单次运行时限（分钟）')).toHaveValue('')
  await preferences.getByRole('radio', { name: /^协作/ }).check()
  await preferences.getByLabel('可选单次运行时限（分钟）').fill('120')
  const response = page.waitForResponse(response => response.url().endsWith('/settings') && response.request().method() === 'PATCH')
  await preferences.getByRole('button', { name: '保存偏好' }).click()
  expect((await response).request().postDataJSON()).toEqual({ mode: 'collaborative', max_minutes: 120 })
  await expect(page.getByRole('alert')).toContainText('下次运行生效')
  await page.getByRole('button', { name: '研究偏好', exact: true }).click()
  await expect(preferences.getByLabel('可选单次运行时限（分钟）')).toHaveValue('120')
  await preferences.getByLabel('可选单次运行时限（分钟）').fill('')
  await preferences.getByRole('button', { name: '保存偏好' }).click()
  await expect(preferences).not.toBeVisible()
  const detail = await (await request.get(`/api/projects/${project.id}`)).json()
  expect(detail.project.max_minutes).toBeNull()
  expect(detail.runs).toHaveLength(0)
})

test('English mobile file editor saves user experience and preserves a usable layout', async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await projectFixture(page, request) // On mobile the select is initially collapsed.
  await page.getByRole('button', { name: 'Switch to English' }).click()
  await page.getByRole('button', { name: 'My experience', exact: true }).click()
  const pane = page.getByRole('complementary', { name: 'Artifact and reference viewer' })
  await pane.getByRole('button', { name: 'Edit', exact: true }).click()
  await page.getByLabel('File content').fill('Prefer short summaries and reproducible experiments.')
  await pane.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(pane.locator('.viewer-footer')).toContainText('Saved')
  await page.screenshot({ path: '../test-results/agent-led-mobile-editor.png' })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  await pane.getByRole('button', { name: 'Close file viewer' }).click()
  await expect(page.getByRole('textbox', { name: 'Message to the research assistant' })).toBeVisible()
})

// Fully intercepted running fixture: no action can reach a real agent.
test('running chat queues messages, preferences affect the next turn, and legacy choices are not gates', async ({ page }) => {
  const calls: { path: string; method: string; body: any }[] = []
  const runtime = { agent: 'codex', model: 'observed-model', provider: 'openai', effort: null }
  let project = { id: 'native-session', name: 'Native research', status: 'running', mode: 'autonomous', max_minutes: null as number | null, runtime, batch_runtime: runtime }
  const messages = [{ id: 'a', role: 'assistant', agent_role: 'researcher', content: 'Current notes: [Research notes](RESEARCH.md)' }]
  await page.route('**/api/**', async route => {
    const req = route.request(), path = new URL(req.url()).pathname
    const body = req.postData() ? req.postDataJSON() : null
    calls.push({ path, method: req.method(), body })
    let result: unknown
    if (path === '/api/projects') result = [project]
    else if (path === '/api/runtimes') result = { runtimes: [{ id: 'codex', name: 'Codex', installed: true, ready: true, models: [], capabilities: {} }] }
    else if (path.endsWith('/files')) result = { files: [{ path: 'RESEARCH.md', name: 'RESEARCH.md', size: 10, mime_type: 'text/markdown', mtime: '2026-12-06', category: 'workspace', editable: true }], truncated: false }
    else if (path.endsWith('/file')) result = { path: 'RESEARCH.md', text: '# Current research\nEvidence and next steps.', sha256: 'sha', mime_type: 'text/markdown', size: 42, previewable: true, editable: true }
    else if (path.endsWith('/settings')) { project = { ...project, ...body }; result = project }
    else if (path.endsWith('/messages')) { messages.push({ id: 'queued', role: 'user', agent_role: '', content: body.content }); result = { queued: true } }
    else if (path.endsWith('/control')) { project = { ...project, status: 'paused' }; result = project }
    else if (path.endsWith('/activity')) result = { run_id: 'native-run', items: [], source: 'live', truncated: false, updated_at: null }
    else if (path === '/api/projects/native-session') result = { project, messages, artifacts: [], references: [], events: [], runs: [{ id: 'native-run', role: 'researcher', status: project.status === 'running' ? 'running' : 'interrupted', resolved_runtime: runtime }], decisions: [{ id: 'old', title: 'An earlier choice', status: 'pending', options: [{ id: 'a', label: 'Historical option' }] }] }
    else return route.fulfill({ status: 501, json: { detail: `Unexpected request ${path}` } })
    await route.fulfill({ json: result })
  })
  await page.goto('/')
  if (await page.getByRole('button', { name: '展开侧边栏', exact: true }).isVisible()) await page.getByRole('button', { name: '展开侧边栏', exact: true }).click()
  await page.getByLabel('切换研究项目').selectOption(project.id)
  await page.getByRole('link', { name: 'Research notes' }).click()
  await expect(viewer(page)).toContainText('Evidence and next steps.')
  await expect(page).toHaveURL(/\/$/)
  await page.getByRole('button', { name: '关闭产物查看器' }).click()
  await page.getByRole('textbox', { name: '发送给研究助手的消息' }).fill('下一次分析加入消融。')
  await page.getByRole('button', { name: '发送消息', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('消息已排队')
  await page.getByRole('button', { name: '研究偏好', exact: true }).click()
  await page.getByRole('region', { name: '研究偏好' }).getByLabel('可选单次运行时限（分钟）').fill('60')
  await page.getByRole('button', { name: '保存偏好' }).click()
  await expect(page.locator('.project-status').last()).toHaveText('研究进行中')
  await page.locator('.legacy-history > summary').click()
  await page.locator('.legacy-decision > summary').click()
  await expect(page.locator('.legacy-decision')).toContainText('Historical option')
  await expect(page.locator('.decision-card')).toHaveCount(0)
  await page.screenshot({ path: '../test-results/agent-led-chat-files.png' })
  await page.getByRole('button', { name: '暂停', exact: true }).click()
  await expect(page.locator('.project-status').last()).toHaveText('已暂停')
  expect(calls.filter(call => call.method === 'POST').map(call => call.body)).toEqual([{ content: '下一次分析加入消融。', language: 'zh' }, { action: 'pause' }])
  expect(calls.some(call => call.path.includes('/decisions/'))).toBeFalsy()
})
