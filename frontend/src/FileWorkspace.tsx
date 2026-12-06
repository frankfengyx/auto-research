import { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronRight, FileText, FolderClosed, History, LoaderCircle, PanelRightClose, Plus, RefreshCw, Save } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { ApiError, getFile, getFiles, getFileVersion, getFileVersions, projectFileUrl, saveFile } from './api'
import { useI18n } from './i18n'
import type { FileContent, FileVersion, WorkspaceFile } from './types'

interface TreeNode { name: string; path: string; file?: WorkspaceFile; children: Map<string, TreeNode> }
function treeOf(files: WorkspaceFile[]) {
  const root: TreeNode = { name: '', path: '', children: new Map() }
  for (const file of files) {
    let node = root
    const segments = file.path.split('/').filter(Boolean)
    segments.forEach((name, index) => {
      const path = segments.slice(0, index + 1).join('/')
      if (!node.children.has(name)) node.children.set(name, { name, path, children: new Map() })
      node = node.children.get(name)!
      if (index === segments.length - 1) node.file = file
    })
  }
  return root
}
const sorted = (node: TreeNode) => [...node.children.values()].sort((a, b) => Number(!!a.file) - Number(!!b.file) || a.name.localeCompare(b.name))
function TreeDirectory({ node, selected, onOpen }: { node: TreeNode; selected: string | null; onOpen: (path: string) => void }) {
  const [open, setOpen] = useState(false)
  return <details className="file-directory" onToggle={event => setOpen(event.currentTarget.open)}><summary title={node.path}><ChevronRight className="directory-chevron" size={12} /><FolderClosed size={14} /><span>{node.name}</span></summary>{open && <TreeBranch node={node} selected={selected} onOpen={onOpen} />}</details>
}
function TreeBranch({ node, selected, onOpen }: { node: TreeNode; selected: string | null; onOpen: (path: string) => void }) {
  return <ul className="file-tree-list">{sorted(node).map(child => <li key={child.path}>{child.file ? <button className={`file-tree-item ${selected === child.path ? 'selected' : ''}`} title={child.path} onClick={() => onOpen(child.path)}><FileText size={14} /><span>{child.name}</span></button> : <TreeDirectory node={child} selected={selected} onOpen={onOpen} />}</li>)}</ul>
}
export function FileNavigation({ projectId, selected, revision, onOpen }: { projectId: string; selected: string | null; revision: number; onOpen: (path: string) => void }) {
  const { t } = useI18n()
  const [files, setFiles] = useState<WorkspaceFile[]>([])
  const [loading, setLoading] = useState(true), [failed, setFailed] = useState(false), [truncated, setTruncated] = useState(false)
  const [refresh, setRefresh] = useState(0), [newOpen, setNewOpen] = useState(false), [newPath, setNewPath] = useState(''), [invalid, setInvalid] = useState(false)
  const tree = useMemo(() => treeOf(files), [files])
  useEffect(() => {
    let stopped = false, timer: ReturnType<typeof setTimeout>
    const controller = new AbortController()
    const load = async () => {
      try { const result = await getFiles(projectId, controller.signal); if (!stopped) { setFiles(result.files); setTruncated(result.truncated); setFailed(false) } }
      catch { if (!stopped) setFailed(true) }
      finally { if (!stopped) { setLoading(false); timer = setTimeout(load, 10000) } }
    }
    void load()
    return () => { stopped = true; controller.abort(); clearTimeout(timer) }
  }, [projectId, revision, refresh])
  const create = () => {
    const path = newPath.trim()
    if (!path || path.startsWith('/') || path.includes('\\') || path.split('/').some(part => !part || part === '.' || part === '..')) { setInvalid(true); return }
    onOpen(path); setNewOpen(false); setNewPath(''); setInvalid(false)
  }
  return <section className="workspace-files" aria-label={t('files.title')}>
    <div className="file-quick-links" aria-label={t('files.quickLinks')}>
      {[['skills/research/SKILL.md', 'files.skill'], ['memory/user.md', 'files.userMemory'], ['memory/agent.md', 'files.agentMemory']] .map(([path, key]) => <button key={path} className={`file-tree-item ${selected === path ? 'selected' : ''}`} onClick={() => onOpen(path)} title={path}><FileText size={14} /><span>{t(key as 'files.skill')}</span></button>)}
    </div>
    <div className="sidebar-section-title file-tree-heading"><span>{t('files.title')}</span><div><button className="icon-button" title={t('files.new')} aria-label={t('files.new')} onClick={() => setNewOpen(!newOpen)}><Plus size={14} /></button><button className="icon-button" title={t('files.refresh')} aria-label={t('files.refresh')} onClick={() => setRefresh(value => value + 1)}><RefreshCw size={13} /></button></div></div>
    {newOpen && <form className="new-file-form" onSubmit={event => { event.preventDefault(); create() }}><label htmlFor="new-file-path">{t('files.path')}</label><input id="new-file-path" value={newPath} placeholder="notes/idea.md" onChange={event => { setNewPath(event.target.value); setInvalid(false) }} autoFocus /><p>{invalid ? t('files.invalidPath') : t('files.newHint')}</p><button className="text-button" type="submit">{t('files.open')}</button></form>}
    {loading ? <p className="file-tree-note">{t('files.loading')}</p> : failed ? <p className="file-tree-note" role="status">{t('files.error')} <button className="text-button" onClick={() => setRefresh(value => value + 1)}>{t('files.retry')}</button></p> : !files.length ? <p className="file-tree-note">{t('files.empty')}</p> : null}
    <TreeBranch node={tree} selected={selected} onOpen={onOpen} />
    {truncated && <p className="file-tree-note">{t('files.truncated')}</p>}
  </section>
}

export function FileViewer({ projectId, path, onClose, onSaved, onDirtyChange, onOpen }: {
  projectId: string; path: string; onClose: () => void; onSaved: () => void; onDirtyChange: (dirty: boolean) => void; onOpen: (path: string) => void
}) {
  const { t, locale } = useI18n()
  const [file, setFile] = useState<FileContent | null>(null), [draft, setDraft] = useState('')
  const [loading, setLoading] = useState(true), [saving, setSaving] = useState(false), [editing, setEditing] = useState(false), [missing, setMissing] = useState(false)
  const [error, setError] = useState(''), [conflict, setConflict] = useState(false), [saved, setSaved] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false), [versions, setVersions] = useState<FileVersion[]>([]), [historyLoading, setHistoryLoading] = useState(false), [historyError, setHistoryError] = useState('')
  const [version, setVersion] = useState<FileContent | null>(null), [versionId, setVersionId] = useState(''), [versionLoading, setVersionLoading] = useState(false)
  const [reload, setReload] = useState(0)
  const versionRequest = useRef(0)
  const dirty = !!file && draft !== (file.text || '')
  const rawUrl = projectFileUrl(projectId, path, '/raw')
  const content = version || file
  const text = content?.text || ''
  const mime = content?.mime_type || ''
  const isPDF = mime.includes('pdf') || path.toLowerCase().endsWith('.pdf')
  const isImage = /^image\/(png|jpeg|gif|webp|avif)$/.test(mime)
  const isMarkdown = mime.includes('markdown') || /\.md$/i.test(path)
  useEffect(() => { onDirtyChange(dirty); return () => onDirtyChange(false) }, [dirty, onDirtyChange])
  useEffect(() => {
    if (!dirty) return
    const prevent = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', prevent)
    return () => window.removeEventListener('beforeunload', prevent)
  }, [dirty])
  useEffect(() => {
    const controller = new AbortController()
    setLoading(true); setError(''); setSaved(false)
    getFile(projectId, path, controller.signal).then(result => {
      if (controller.signal.aborted) return
      setFile(result); setDraft(result.text || ''); setMissing(false); setConflict(false); setVersion(null); setVersionId(''); setEditing(false)
    }).catch(cause => {
      if (controller.signal.aborted) return
      if (cause instanceof ApiError && cause.status === 404) {
        setFile({ path, text: '', sha256: null, mime_type: 'text/plain', size: 0, previewable: true, editable: true }); setDraft(''); setMissing(true); setEditing(true); setConflict(false); setVersion(null); setVersionId('')
      } else setError(cause instanceof Error ? cause.message : t('error.fileRead'))
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => { controller.abort(); versionRequest.current++ }
  }, [projectId, path, reload])
  const loadVersions = async () => {
    setHistoryLoading(true); setHistoryError('')
    try { const result = await getFileVersions(projectId, path); setVersions(result.versions) }
    catch (cause) { setHistoryError(cause instanceof Error ? cause.message : t('error.fileRead')) }
    finally { setHistoryLoading(false) }
  }
  const selectVersion = async (id: string) => {
    const request = ++versionRequest.current
    setVersionId(id); setVersion(null); setHistoryError('')
    if (!id) { setVersionLoading(false); return }
    setVersionLoading(true)
    try { const result = await getFileVersion(projectId, path, id); if (versionRequest.current === request) setVersion(result) }
    catch (cause) { if (versionRequest.current === request) setHistoryError(cause instanceof Error ? cause.message : t('error.fileRead')) }
    finally { if (versionRequest.current === request) setVersionLoading(false) }
  }
  const save = async () => {
    if (!file?.editable || saving || versionId) return
    setSaving(true); setError(''); setSaved(false)
    try { const result = await saveFile(projectId, path, draft, file.sha256); setFile(result); setDraft(result.text || ''); setMissing(false); setConflict(false); setSaved(true); onSaved(); if (historyOpen) void loadVersions() }
    catch (cause) { if (cause instanceof ApiError && cause.status === 409) setConflict(true); else setError(cause instanceof Error ? cause.message : t('error.generic')) }
    finally { setSaving(false) }
  }
  const openLink = (href: string) => {
    if (/^[a-z][a-z\d+.-]*:|^\/\/|^#/i.test(href)) return false
    const resolved = new URL(href, `https://workspace.invalid/${path}`)
    if (resolved.origin !== 'https://workspace.invalid') return false
    let target = resolved.pathname.slice(1)
    try { target = decodeURIComponent(target) } catch { /* Preserve a literal percent in a file name. */ }
    onOpen(target); return true
  }
  return <aside className="artifact-viewer file-viewer" aria-label={t('viewer.label')}>
    <header className="viewer-header"><div className="viewer-heading"><FileText size={18} /><span title={path}>{path.split('/').at(-1)}</span></div><button className="icon-button" onClick={onClose} title={t('viewer.close')} aria-label={t('viewer.close')}><PanelRightClose size={18} /></button></header>
    <div className="file-path" title={path}>{path}</div>
    <div className="viewer-toolbar"><div className="viewer-tool-actions">{file?.editable && !versionId && <button onClick={() => setEditing(!editing)} className={editing ? 'active' : ''}>{editing ? t('viewer.preview') : t('files.edit')}</button>}<button className={historyOpen ? 'active' : ''} aria-expanded={historyOpen} onClick={() => { setHistoryOpen(!historyOpen); if (!historyOpen) void loadVersions() }}><History size={13} />{t('files.versions')}</button></div><div className="viewer-tool-actions">{!versionId && <a href={rawUrl} download={path.split('/').at(-1)}>{t('viewer.download')}</a>}{file?.editable && !versionId && <button className="file-save" disabled={saving || (!dirty && !missing) || loading} onClick={() => void save()}>{saving ? <LoaderCircle className="spin" size={13} /> : <Save size={13} />}{t(saving ? 'files.saving' : 'files.save')}</button>}</div></div>
    {historyOpen && <section className="file-versions" aria-label={t('files.versions')}><button className={!versionId ? 'selected' : ''} onClick={() => void selectVersion('')}>{t('files.latest')}{dirty ? ` · ${t('files.unsaved')}` : ''}</button>{historyLoading ? <p>{t('viewer.loading')}</p> : !versions.length ? <p>{t('files.noVersions')}</p> : versions.map(item => <button key={item.id} className={versionId === item.id ? 'selected' : ''} onClick={() => void selectVersion(item.id)}><span>{new Date(item.created_at).toLocaleString(locale === 'zh' ? 'zh-CN' : 'en-US')}</span><small>{item.actor === 'user' ? t('files.userActor') : item.actor === 'initialization' ? t('files.initialActor') : item.actor === 'agent' ? t('files.agentActor') : item.actor} · {item.deleted ? t('files.deleted') : item.sha256?.slice(0, 8)}</small></button>)}{historyError && <p role="alert">{historyError}</p>}</section>}
    {missing && !versionId && <p className="file-notice">{t('files.missing')}</p>}
    {conflict && <div className="file-notice conflict" role="alert"><p>{t('files.conflict')}</p><button className="text-button" onClick={() => { if (!dirty || window.confirm(t('files.discard'))) setReload(value => value + 1) }}>{t('files.reload')}</button></div>}
    {error && <p className="file-notice conflict" role="alert">{error}</p>}
    <div className={`viewer-scroll ${editing && !versionId ? 'editor-scroll' : ''} ${isPDF && !versionId ? 'pdf-display' : ''}`}>
      {loading || versionLoading ? <div className="viewer-loading"><LoaderCircle className="spin" size={20} />{t('viewer.loading')}</div>
      : versionId && !version ? null
      : content?.deleted ? <p className="preview-unavailable">{t('files.deleted')}</p>
      : editing && file?.editable && !versionId ? <textarea className="file-editor" disabled={saving} value={draft} onChange={event => { setDraft(event.target.value); setSaved(false) }} spellCheck={false} aria-label={t('files.editor')} onKeyDown={event => { if ((event.metaKey || event.ctrlKey) && event.key === 's') { event.preventDefault(); void save() } }} />
      : isPDF && !versionId && !missing ? <iframe className="pdf-preview" src={rawUrl} title={path} />
      : isImage && !versionId && !missing ? <div className="image-preview"><img src={rawUrl} alt={path} /></div>
      : content?.previewable === false ? <div className="preview-unavailable"><p>{t('viewer.unavailable')}</p>{!versionId && <a href={rawUrl} download>{t('viewer.downloadToView')}</a>}</div>
      : isMarkdown ? <div className="markdown"><ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer" onClick={event => { if (href && openLink(href)) event.preventDefault() }}>{children}</a> }}>{!versionId && dirty ? draft : text}</ReactMarkdown></div>
      : <pre className="plain-text">{!versionId && dirty ? draft : text}</pre>}
    </div>
    <footer className="viewer-footer"><span>{versionId ? t('files.versionReadOnly') : dirty ? t('files.unsaved') : saved ? t('files.saved') : file?.editable ? t('files.saved') : t('files.readOnly')}</span>{content && <span>{content.size.toLocaleString()} B</span>}</footer>
  </aside>
}
