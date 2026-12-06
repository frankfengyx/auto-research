import { getStoredLocale, translate, UiError } from './i18n'
import type { FileContent, FileVersion, WorkspaceFile, ProjectPreferences, Project, ProjectDetail, RunActivityData, RuntimeConfig, RuntimeInfo, Status } from './types'
export class ApiError extends Error { constructor(message: string, public status: number) { super(message) } }
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const locale = getStoredLocale()
  const headers = new Headers(init?.headers)
  headers.set('Accept-Language', locale)
  let response: Response
  try { response = await fetch(path, { ...init, headers }) } catch { throw new UiError('error.network') }
  if (!response.ok) {
    let message = translate(locale, 'error.request', { status: response.status })
    try { const body = await response.json(); message = typeof body.detail === 'string' ? body.detail : body.message || message } catch { /* non-JSON response */ }
    throw new ApiError(message, response.status)
  }
  return response.json() as Promise<T>
}
export const jsonPost = <T,>(path: string, body: unknown) => request<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export async function getProjects(): Promise<Project[]> { const body = await request<Project[] | { projects: Project[] }>('/api/projects'); return Array.isArray(body) ? body : body.projects }
export const getStatus = () => request<Status>('/api/status')
export const getRunActivity = (projectId: string, runId: string, signal?: AbortSignal) => request<RunActivityData>(`/api/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/activity`, { signal })
export const getRuntimes = (refresh = false) => request<{ runtimes: RuntimeInfo[] }>(`/api/runtimes${refresh ? '?refresh=true' : ''}`)
export const saveRuntime = (id: string, runtime: RuntimeConfig) => request<Project>(`/api/projects/${encodeURIComponent(id)}/runtime`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(runtime) })
export async function getDetail(id: string): Promise<ProjectDetail> {
  const detail = await request<ProjectDetail>(`/api/projects/${encodeURIComponent(id)}`)
  return { ...detail, messages: detail.messages || [], artifacts: detail.artifacts || [], decisions: detail.decisions || [], references: detail.references || [], runs: detail.runs || [], events: detail.events || [] }
}

export const projectFileUrl = (id: string, path: string, suffix = '') => `/api/projects/${encodeURIComponent(id)}/file${suffix}?path=${encodeURIComponent(path)}`
export const getFiles = (id: string, signal?: AbortSignal) => request<{ files: WorkspaceFile[]; truncated: boolean }>(`/api/projects/${encodeURIComponent(id)}/files`, { signal })
export const getFile = (id: string, path: string, signal?: AbortSignal) => request<FileContent>(projectFileUrl(id, path), { signal })
export const saveFile = (id: string, path: string, text: string, sha: string | null) => request<FileContent>(`/api/projects/${encodeURIComponent(id)}/file`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path, text, expected_sha256: sha }) })
export const getFileVersions = (id: string, path: string) => request<{ path: string; versions: FileVersion[] }>(projectFileUrl(id, path, '/versions'))
export const getFileVersion = (id: string, path: string, version: string) => request<FileContent>(`${projectFileUrl(id, path, '/version')}&id=${encodeURIComponent(version)}`)
export const savePreferences = (id: string, value: ProjectPreferences) => request<Project>(`/api/projects/${encodeURIComponent(id)}/settings`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) })
