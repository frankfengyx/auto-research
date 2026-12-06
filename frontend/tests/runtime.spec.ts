import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'

const codex = { agent: 'codex', model: null, provider: null, effort: null }
const current = { agent: 'codex', model: 'actual-codex-model', provider: 'openai', effort: 'medium' }
const catalog = [
  { id: 'codex', name: 'Codex', installed: true, ready: false, default_model: 'local-codex-model', default_provider: 'openai', default_effort: 'medium', models: [{ id: 'local-codex-model', name: 'Local Codex model', provider: 'openai', efforts: ['low', 'medium', 'high'], default_effort: 'medium' }], capabilities: {} },
  { id: 'qwen', name: 'Qwen Code', installed: true, ready: true, default_model: 'qwen-local-model', default_provider: 'qwen-provider', models: [{ id: 'qwen-local-model', name: 'Qwen local model', provider: 'qwen-provider', efforts: [] }, { id: 'qwen-reasoning-model', name: 'Qwen reasoning model', provider: 'qwen-provider', efforts: ['low', 'high'], default_effort: 'low' }], capabilities: {} },
  { id: 'kimi', name: 'Kimi Code', installed: true, ready: true, default_model: 'kimi-local-model', default_provider: 'kimi-provider', models: [], capabilities: {} },
  { id: 'workbuddy', name: 'WorkBuddy', installed: false, ready: false, default_model: null, default_provider: null, models: [], capabilities: {} },
]

// Every API is intercepted: this suite cannot submit a task to a real agent.
async function fixture(page: Page, running = false) {
  let project = { id: 'runtime-project', name: 'Runtime selection', status: running ? 'running' : 'idle', runtime: codex, batch_runtime: running ? current : null, is_demo: false, mode: 'collaborative' }
  const messages = [{ id: 'm1', role: 'assistant', content: 'Runtime fixture only.' }]
  const requests: { method: string; path: string; body: any }[] = []
  await page.route('**/api/**', async route => {
    const req = route.request(), path = new URL(req.url()).pathname
    const body = req.postData() ? req.postDataJSON() : null
    requests.push({ method: req.method(), path, body })
    let result: unknown
    if (path.endsWith('/files')) result = { files: [], truncated: false }
    else if (path === '/api/runtimes') result = { runtimes: catalog }
    else if (path === '/api/projects' && req.method() === 'GET') result = [project]
    else if (path === '/api/projects' && req.method() === 'POST') { project = { ...project, ...body }; result = project }
    else if (path.endsWith('/runtime') && req.method() === 'PATCH') { project = { ...project, runtime: body }; result = project }
    else if (path.endsWith('/messages')) { messages.push({ id: `m${messages.length + 1}`, role: 'user', content: body.content }); result = messages.at(-1) }
    else if (path === '/api/projects/runtime-project') result = { project, messages, artifacts: [], references: [], decisions: [], events: [], runs: running ? [
      { id: 'run1', role: 'worker', status: 'completed', requested_runtime: codex, resolved_runtime: current },
      { id: 'run2', role: 'reviewer', status: 'running', requested_runtime: { ...codex, model: 'never-reported-model' }, resolved_runtime: null },
    ] : [] }
    else return route.fulfill({ status: 501, json: { detail: `Unexpected mocked request: ${req.method()} ${path}` } })
    await route.fulfill({ status: 200, json: result })
  })
  return requests
}

test('new project selects catalog models and clears effort when changing model or agent', async ({ page }) => {
  const requests = await fixture(page)
  await page.goto('/')
  await page.getByRole('button', { name: /^新建研究/ }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('项目名称').fill('Configured project')
  await expect(dialog.getByLabel('模型', { exact: true })).toContainText('跟随本机 · local-codex-model')
  await dialog.getByLabel('推理强度', { exact: true }).selectOption('high')
  await dialog.getByLabel('Agent', { exact: true }).selectOption('qwen')
  await expect(dialog.getByLabel('推理强度', { exact: true })).toHaveCount(0)
  await dialog.getByLabel('模型', { exact: true }).selectOption(JSON.stringify(['qwen-reasoning-model', 'qwen-provider']))
  await dialog.getByLabel('推理强度', { exact: true }).selectOption('high')
  await dialog.getByLabel('模型', { exact: true }).selectOption('')
  await expect(dialog.getByLabel('推理强度', { exact: true })).toHaveCount(0)
  await dialog.getByLabel('Agent', { exact: true }).selectOption('workbuddy')
  await expect(dialog.getByText(/在本机安装并登录 WorkBuddy/)).toBeVisible()
  await dialog.getByLabel('Agent', { exact: true }).selectOption('qwen')
  await dialog.getByLabel('模型', { exact: true }).selectOption(JSON.stringify(['qwen-reasoning-model', 'qwen-provider']))
  await dialog.getByLabel('推理强度', { exact: true }).selectOption('high')
  await dialog.getByRole('button', { name: '创建项目', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  expect(requests.find(item => item.method === 'POST' && item.path === '/api/projects')?.body.runtime).toEqual({ agent: 'qwen', model: 'qwen-reasoning-model', provider: 'qwen-provider', effort: 'high' })
  await expect(page.getByRole('button', { name: '下一轮配置', exact: true })).toContainText('Qwen Code')
  expect(requests.some(item => item.path.endsWith('/messages'))).toBeFalsy()
})

test('runtime changes apply to the next round while history shows reported actual models', async ({ page }) => {
  const requests = await fixture(page, true)
  await page.goto('/')
  await page.getByLabel('切换研究项目').selectOption('runtime-project')
  await page.getByRole('button', { name: '下一轮配置', exact: true }).click()
  const settings = page.getByRole('region', { name: '运行配置' })
  await expect(settings.locator('.runtime-current')).toContainText('actual-codex-model')
  await settings.getByLabel('Agent', { exact: true }).selectOption('qwen')
  await settings.getByRole('button', { name: '保存配置' }).click()
  await expect(page.getByRole('alert')).toContainText('下一轮运行配置已保存')
  expect(requests.find(item => item.method === 'PATCH')?.body).toEqual({ agent: 'qwen', model: null, provider: null, effort: null })
  await expect(page.locator('.project-status').last()).toHaveText('研究进行中')
  await page.locator('.run-history > summary').click()
  await expect(page.locator('.run-history')).toContainText('实际执行Codex · actual-codex-model · openai · 中')
  await expect(page.locator('.run-history')).toContainText('尚未返回实际型号')
  await expect(page.locator('.run-history')).not.toContainText('never-reported-model')
  await page.getByRole('button', { name: '下一轮配置', exact: true }).click()
  await expect(settings.locator('.runtime-current')).toContainText('Codex · actual-codex-model')
  await page.keyboard.press('Escape')
  await expect(settings).not.toBeVisible()
  await page.getByRole('textbox', { name: '发送给研究助手的消息' }).fill('Mocked next-round request')
  await page.getByRole('button', { name: '发送消息', exact: true }).click()
  await expect(page.getByText('Mocked next-round request', { exact: true })).toBeVisible()
  expect(requests.filter(item => item.path.endsWith('/messages'))).toHaveLength(1)
  await page.screenshot({ path: '../test-results/runtime-history.png' })
})

test('unready selected agent blocks sending and settings remain bilingual at compact widths', async ({ page }) => {
  const requests = await fixture(page)
  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/')
  await page.getByLabel('切换研究项目').selectOption('runtime-project')
  await page.getByRole('button', { name: 'Switch to English' }).click()
  await page.getByRole('button', { name: 'Next round', exact: true }).click()
  const settings = page.getByRole('region', { name: 'Runtime', exact: true })
  await settings.getByLabel('Agent', { exact: true }).selectOption('workbuddy')
  await expect(settings.getByLabel('Model', { exact: true })).toHaveValue('')
  await expect(settings.getByLabel('Reasoning effort', { exact: true })).toHaveCount(0)
  await expect(settings).toContainText('Install and sign in to WorkBuddy locally')
  await page.screenshot({ path: '../test-results/runtime-compact.png' })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
  await settings.getByRole('button', { name: 'Save settings' }).click()
  await page.getByRole('textbox', { name: 'Message to the research assistant' }).fill('Do not run an unavailable agent')
  await page.getByRole('button', { name: 'Send message', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('WorkBuddy is not ready')
  expect(requests.filter(item => item.path.endsWith('/messages'))).toHaveLength(0)
  await page.getByRole('button', { name: '切换到中文' }).click()
  await expect(page.getByRole('alert')).toContainText('WorkBuddy 尚未就绪')
})

test('catalog loading and rechecking never report an unconfirmed missing installation', async ({ page }) => {
  await fixture(page)
  let finishInitial!: () => void, finishRefresh!: () => void
  const initial = new Promise<void>(resolve => { finishInitial = resolve })
  const refresh = new Promise<void>(resolve => { finishRefresh = resolve })
  await page.route('**/api/runtimes*', async route => {
    const rechecking = new URL(route.request().url()).searchParams.get('refresh') === 'true'
    await (rechecking ? refresh : initial)
    await route.fulfill({ json: { runtimes: [{ ...catalog[0], installed: rechecking, ready: rechecking }] } })
  })
  await page.goto('/')
  const status = page.locator('.connection-status')
  await expect(status).toContainText('正在检测本机 agent')
  await expect(status).not.toContainText('未安装')
  await page.getByRole('button', { name: 'Switch to English' }).click()
  await expect(status).toContainText('Checking local agents')
  await expect(status).not.toContainText('Not installed')
  finishInitial()
  await expect(status).toContainText('Codex · Not installed')
  await status.click()
  await page.getByRole('button', { name: 'Check again', exact: true }).click()
  await expect(status).toContainText('Checking local agents')
  await expect(status).not.toContainText('Not installed')
  finishRefresh()
  await expect(status).toContainText('Codex · Ready')
})


test('GPU diagnostics separate device visibility, executor access and Python dependencies', async ({ page }) => {
  await fixture(page)
  let computeOk = false
  await page.route('**/api/runtimes*', async route => {
    await route.fulfill({ json: { runtimes: [{ ...catalog[0], ready: true, execution: {
      backend: 'landlock', ready: true, gpu: true, gpu_details: {
        mode: 'auto', physical_present: true, devices: ['/dev/nvidia4'],
        driver: { available: true, device_count: 1 },
        framework: computeOk
          ? { python: '/usr/local/bin/python3', status: 'available', cuda_available: true, compute_ok: true, torch_version: '2.8.0+cu129', device_name: 'NVIDIA RTX 2000 Ada Generation' }
          : { python: '/usr/local/bin/python3', status: 'not_installed', cuda_available: false, compute_ok: false, error: "No module named 'torch'" },
      },
    } }] } })
  })
  await page.goto('/')
  await page.getByLabel('切换研究项目').selectOption('runtime-project')
  await page.getByRole('button', { name: '下一轮配置', exact: true }).click()
  const resources = page.locator('.runtime-resources')
  await resources.locator('summary').click()
  await expect(resources).toContainText('已检测到 NVIDIA 设备')
  await expect(resources).toContainText('GPU 可访问')
  await expect(resources).toContainText('此 Python 未安装 PyTorch')
  await expect(page.locator('.connection-status')).toContainText('Codex · 已就绪')
  computeOk = true
  await page.getByRole('button', { name: '重新检查', exact: true }).click()
  await expect(resources).toContainText('GPU 计算已验证')
  await expect(resources).toContainText('NVIDIA RTX 2000 Ada Generation')
  await page.getByRole('button', { name: 'Switch to English' }).click()
  await page.getByRole('button', { name: 'Next round', exact: true }).click()
  await resources.locator('summary').click()
  await expect(resources).toContainText('GPU computation verified')
  await expect(resources).toContainText('Server GPU')
  await page.screenshot({ path: '../test-results/gpu-resources.png' })
})
