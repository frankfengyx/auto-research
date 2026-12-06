import { test, expect } from '@playwright/test'

test('native question and permission reach the user without invented answers', async ({ page }) => {
  const project = { id: 'interaction-project', name: 'Native interaction', status: 'running', runtime: { agent: 'codex', model: null, provider: null, effort: null }, is_demo: false, mode: 'autonomous' }
  const items = [
    { id: 'question', status: 'pending', agent: 'codex', method: 'item/tool/requestUserInput', params: { questions: [{ id: 'dataset', question: 'Which dataset?', options: [{ label: 'Published benchmark', description: 'Use existing data' }] }] } },
    { id: 'permission', status: 'pending', agent: 'codex', method: 'item/commandExecution/requestApproval', params: { command: 'python experiment.py', availableDecisions: ['accept', 'decline'] } },
  ]
  const submitted: any[] = []
  await page.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname
    let result: unknown
    if (path === '/api/projects') result = [project]
    else if (path === '/api/runtimes') result = { runtimes: [{ id: 'codex', name: 'Codex', ready: true, installed: true, models: [], capabilities: {} }] }
    else if (path.endsWith('/files')) result = { files: [], truncated: false }
    else if (path.endsWith('/response')) {
      submitted.push(request.postDataJSON())
      const item = items.find(x => path.includes(`/interactions/${x.id}/`))!
      item.status = 'answered'; result = item
    } else if (path === '/api/projects/interaction-project') result = { project, messages: [{ id: 'm1', role: 'assistant', content: 'Preparing research.' }], interactions: items, runs: [], artifacts: [], references: [], decisions: [], events: [] }
    else return route.fulfill({ status: 501, json: { detail: 'Unexpected test API request' } })
    return route.fulfill({ json: result })
  })
  await page.goto('/')
  await page.getByLabel('切换研究项目').selectOption(project.id)
  await expect(page.getByText('Which dataset?', { exact: true })).toBeVisible()
  expect(submitted).toEqual([])
  await page.getByRole('radio', { name: /Published benchmark/ }).check()
  await page.getByRole('button', { name: '发送回答' }).click()
  await expect(page.getByText('Which dataset?', { exact: true })).toHaveCount(0)
  expect(submitted[0]).toEqual({ response: { answers: { dataset: { answers: ['Published benchmark'] } } } })
  await page.getByRole('button', { name: 'Switch to English' }).click()
  await expect(page.getByText('python experiment.py', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Allow once' }).click()
  await expect(page.getByText('python experiment.py', { exact: true })).toHaveCount(0)
  expect(submitted[1]).toEqual({ response: { decision: 'accept' } })
})
