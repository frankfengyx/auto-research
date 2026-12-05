import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { CSSProperties, FormEvent, KeyboardEvent, PointerEvent } from 'react'
import { ArrowDown, Send, BookOpen, CheckCheck, ChevronDown, ChevronRight, Circle, CircleCheck, FileCode2, FileImage, FileSpreadsheet, FileText, FlaskConical, FolderClosed, House, Layers3, LoaderCircle, MessageSquare, PanelLeftClose, PanelLeftOpen, PanelRightClose, Paperclip, Pause, Play, Plus, Sparkles, Square, X } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { getDetail, getProjects, getRuntimes, jsonPost, request, saveRuntime } from './api'
import { DEFAULT_RUNTIME, ProjectRuntime, RunHistory, RuntimeFields, runtimeName, runtimeStatusKey } from './RuntimeControls'
import { formatUiMessage, getStoredLocale, UiError, useI18n } from './i18n'
import type { Locale, Translator, TranslationKey, UiMessage } from './i18n'
import type { Artifact, Decision, Project, ProjectDetail, Reference, RuntimeConfig, RuntimeInfo } from './types'

const STAGES = [
  { id: 'intake', labelKey: 'stage.intake' as const, icon: BookOpen, aliases: ['intake', 'references', 'reference', 'scout', 'research', 'materials'] },
  { id: 'ideas', labelKey: 'stage.ideas' as const, icon: Sparkles, aliases: ['ideas', 'idea', 'ideation', 'direction'] },
  { id: 'plan', labelKey: 'stage.plan' as const, icon: FileCode2, aliases: ['plan', 'planning', 'baseline'] },
  { id: 'pilot', labelKey: 'stage.pilot' as const, icon: FlaskConical, aliases: ['pilot', 'validation'] },
  { id: 'experiment', labelKey: 'stage.experiment' as const, icon: Layers3, aliases: ['experiment', 'experiments', 'full', 'full_experiment', 'execution'] },
  { id: 'report', labelKey: 'stage.report' as const, icon: CheckCheck, aliases: ['report', 'review', 'final', 'finalize', 'completed'] },
]
const STATE_LABELS: Record<string, TranslationKey> = { idle: 'status.idle', running: 'status.running', waiting_decision: 'status.waiting_decision', paused: 'status.paused', interrupted: 'status.interrupted', failed: 'status.failed', completed: 'status.completed', cancelled: 'status.cancelled' }
const ROLE_LABELS: Record<string, TranslationKey> = { lead: 'role.lead', worker: 'role.worker', reviewer: 'role.reviewer', system: 'role.system' }
const stageFor = (value?: string) => STAGES.find(stage => stage.aliases.includes(value || ''))?.id || 'intake'
const titleOf = (a: Artifact, t: Translator) => a.title || a.name || a.filename || t('artifact.untitled')
const filenameOf = (a: Artifact) => a.filename || a.name || a.title || 'artifact'
const timeOf = (value: string | undefined, locale: Locale) => value ? new Date(value).toLocaleTimeString(locale === 'zh' ? 'zh-CN' : 'en-US', { hour: '2-digit', minute: '2-digit' }) : ''
const errorText = (error: unknown, t: Translator): UiMessage => error instanceof UiError ? { key: error.key, params: error.params } : error instanceof Error ? error.message : t('error.generic')
function ArtifactIcon({ artifact, size = 15 }: { artifact: Artifact; size?: number }) {
  const type = `${artifact.mime_type || ''} ${artifact.kind || ''} ${filenameOf(artifact)}`.toLowerCase()
  if (/image|\.png|\.svg|\.jpg|figure|chart/.test(type)) return <FileImage size={size} />
  if (/csv|spreadsheet|table/.test(type)) return <FileSpreadsheet size={size} />
  if (/json|code|\.py|\.ts/.test(type)) return <FileCode2 size={size} />
  return <FileText size={size} />
}
type EvidenceKind = 'artifact' | 'reference'
const EvidenceLinkContext = createContext<((kind: EvidenceKind, id: string) => void) | null>(null)

function Markdown({ children }: { children: string }) {
  const openEvidence = useContext(EvidenceLinkContext)
  return <div className="markdown"><ReactMarkdown remarkPlugins={[remarkGfm]} components={{
    a: ({ children: label, href }) => {
      const evidence = href?.match(/^#(artifact|reference)\/(.*)$/)
      if (evidence) return <a href={href} onClick={event => {
        event.preventDefault()
        openEvidence?.(evidence[1] as EvidenceKind, evidence[2])
      }}>{label}</a>
      return <a href={href} target="_blank" rel="noreferrer">{label}</a>
    },
  }}>{children}</ReactMarkdown></div>
}

export default function App() {
  const { locale, setLocale, t } = useI18n()
  const [projects, setProjects] = useState<Project[]>([])
  const [projectId, setProjectId] = useState<string | null>(null)
  const [detail, setDetail] = useState<ProjectDetail | null>(null)
  const [runtimes, setRuntimes] = useState<RuntimeInfo[]>([])
  const [runtimesLoading, setRuntimesLoading] = useState(true)
  const [loading, setLoading] = useState(true)
  const [connected, setConnected] = useState(true)
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth > 760)
  const [expandedStages, setExpandedStages] = useState<Set<string>>(new Set(['intake']))
  const [selectedArtifact, setSelectedArtifact] = useState<Artifact | null>(null)
  const [selectedReference, setSelectedReference] = useState<Reference | null>(null)
  const [inspectorWidth, setInspectorWidth] = useState(440)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [notice, setNotice] = useState<UiMessage | null>(null)
  const [newProjectOpen, setNewProjectOpen] = useState(false)
  const [showScrollDown, setShowScrollDown] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const uploadRef = useRef<HTMLInputElement>(null)
  const activeId = useRef<string | null>(null)
  const drafts = useRef<Record<string, string>>({})
  const followScroll = useRef(true)
  const project = detail?.project
  const isDemo = !!project?.is_demo
  const currentState = project?.status || 'idle'
  const liveRuns = (detail?.runs || []).filter(run => ['running', 'queued', 'pending'].includes(run.status))
  const pendingDecisions = (detail?.decisions || []).filter(decision => ['pending', 'open', 'waiting'].includes(decision.status))
  const selectedRuntime = project?.runtime || DEFAULT_RUNTIME
  const runtimeInfo = runtimes.find(item => item.id === selectedRuntime.agent)
  const runtimeReady = runtimeInfo?.ready === true
  const runtimeHint: UiMessage = !connected ? { key: 'connection.offlineHint' } : runtimesLoading ? { key: 'runtime.loading' } : !runtimeInfo ? { key: 'runtime.loadError' } : runtimeReady ? { key: 'runtime.operation', params: { agent: runtimeName(selectedRuntime, runtimes), status: { key: 'runtime.ready' } } } : { key: 'runtime.unavailable', params: { agent: runtimeName(selectedRuntime, runtimes) } }
  const openArtifact = (artifact: Artifact) => { setSelectedReference(null); setSelectedArtifact(artifact) }
  const closeViewer = () => { setSelectedArtifact(null); setSelectedReference(null) }
  const openEvidence = (kind: EvidenceKind, id: string) => {
    if (kind === 'artifact') {
      const artifact = detail?.artifacts.find(item => item.id === id)
      if (artifact) {
        openArtifact(artifact)
        setExpandedStages(previous => new Set([...previous, stageFor(artifact.stage)]))
        setNotice(null)
        return
      }
    } else {
      const reference = detail?.references.find(item => item.id === id)
      if (reference) {
        setSelectedArtifact(null)
        setSelectedReference(reference)
        setExpandedStages(previous => new Set([...previous, 'intake']))
        setNotice(null)
        return
      }
    }
    setNotice({ key: 'evidence.notFound', params: { kind: { key: kind === 'artifact' ? 'evidence.artifact' : 'evidence.reference' }, id: id || { key: 'evidence.missingId' } } })
  }

  const refreshStatus = async () => { if (runtimesLoading) return; setRuntimesLoading(true); setBusy('status'); try { const next = await getRuntimes(true); setRuntimes(next.runtimes); setNotice(null); setConnected(true) } catch (error) { setNotice(errorText(error, t)) } finally { setRuntimesLoading(false); setBusy(null) } }


  const selectProject = useCallback((id: string) => {
    if (activeId.current === id) return
    activeId.current = id
    setProjectId(id)
    setDetail(null)
    setSelectedArtifact(null)
    setSelectedReference(null)
    setDraft(drafts.current[id] || '')
    setNotice(null)
    setLoading(true)
    followScroll.current = true
  }, [])

  const goHome = () => {
    activeId.current = null
    setProjectId(null); setDetail(null); closeViewer(); setDraft('')
    setNotice(null); setLoading(false); setShowScrollDown(false)
    followScroll.current = true
    scrollRef.current?.scrollTo({ top: 0 })
  }

  const refresh = useCallback(async (id: string) => {
    const next = await getDetail(id)
    if (activeId.current !== id) return
    setDetail(next)
    setConnected(true)
    setLoading(false)
    setProjects(previous => previous.map(p => p.id === id ? next.project : p))
  }, [])

  useEffect(() => {
    let alive = true
    getProjects().then(list => {
      if (!alive) return
      setProjects(list)
      setLoading(false)
    }).catch(error => { if (alive) { setConnected(false); setNotice(errorText(error, t)); setLoading(false) } })
    getRuntimes().then(result => { if (alive) setRuntimes(result.runtimes) }).catch(() => { if (alive) setNotice({ key: 'runtime.loadError' }) }).finally(() => { if (alive) setRuntimesLoading(false) })
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (!projectId) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const tick = async () => {
      try { await refresh(projectId) } catch (error) {
        if (!stopped && activeId.current === projectId) { setConnected(false); setLoading(false); setNotice(errorText(error, t)) }
      }
      if (!stopped) timer = setTimeout(tick, 2000)
    }
    void tick()
    return () => { stopped = true; clearTimeout(timer) }
  }, [projectId, refresh])

  useEffect(() => {
    if (project?.current_stage) setExpandedStages(previous => new Set([...previous, stageFor(project.current_stage)]))
  }, [project?.current_stage])

  const lastMessage = detail?.messages.at(-1)
  useEffect(() => {
    if (projectId && followScroll.current) requestAnimationFrame(() => { const el = scrollRef.current; if (el) el.scrollTop = el.scrollHeight })
  }, [projectId, lastMessage?.id, lastMessage?.content, pendingDecisions.length, liveRuns.length, loading])
  useEffect(() => {
    const el = textareaRef.current
    if (el) { el.style.height = 'auto'; el.style.height = `${Math.min(el.scrollHeight, 160)}px` }
  }, [draft])

  const updateDraft = (value: string) => { setDraft(value); if (projectId) drafts.current[projectId] = value }
  const scrollBottom = () => { followScroll.current = true; scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' }) }
  const onScroll = () => { const el = scrollRef.current; if (!el) return; followScroll.current = el.scrollHeight - el.scrollTop - el.clientHeight < 100; setShowScrollDown(!followScroll.current) }
  const sendMessage = async () => {
    const text = draft.trim()
    if (!projectId || !text || busy) return
    if (!isDemo && !runtimeReady) { setNotice(runtimeHint); return }
    const id = projectId
    setBusy('send'); setNotice(null)
    try {
      await jsonPost(`/api/projects/${id}/messages`, { content: text, language: locale })
      drafts.current[id] = ''
      if (activeId.current === id) { setDraft(''); followScroll.current = true }
      await refresh(id)
    } catch (error) { setNotice(errorText(error, t)) } finally { setBusy(null); textareaRef.current?.focus() }
  }
  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void sendMessage() }
  }
  const control = async (action: 'pause' | 'resume' | 'cancel') => {
    if (!projectId || busy) return
    setBusy(action); setNotice(null)
    try { await jsonPost(`/api/projects/${projectId}/control`, { action }); await refresh(projectId) }
    catch (error) { setNotice(errorText(error, t)) } finally { setBusy(null) }
  }
  const decide = async (decision: Decision, optionId: string) => {
    if (!projectId || busy) return
    setBusy(decision.id); setNotice(null)
    try { await jsonPost(`/api/projects/${projectId}/decisions/${decision.id}`, { option_id: optionId }); followScroll.current = true; await refresh(projectId) }
    catch (error) { setNotice(errorText(error, t)); await refresh(projectId).catch(() => undefined) } finally { setBusy(null) }
  }
  const uploadFiles = async (files: FileList | null) => {
    if (!projectId || !files?.length || busy) return
    const data = new FormData()
    Array.from(files).forEach(file => data.append('files', file))
    setBusy('upload'); setNotice(null)
    try {
      await request(`/api/projects/${projectId}/references`, { method: 'POST', body: data })
      setExpandedStages(previous => new Set([...previous, 'intake']))
      await refresh(projectId)
    } catch (error) { setNotice(errorText(error, t)) } finally { setBusy(null); if (uploadRef.current) uploadRef.current.value = '' }
  }
  const createProject = async (name: string, goal: string, mode: 'collaborative' | 'autonomous', runtime: RuntimeConfig) => {
    setBusy('create'); setNotice(null)
    try {
      const created = await jsonPost<Project>('/api/projects', { name, goal, mode, runtime, max_steps: 8, max_minutes: 20, language: locale })
      setProjects(previous => [created, ...previous]); setNewProjectOpen(false); selectProject(created.id)
    } catch (error) { setNotice(errorText(error, t)); throw error } finally { setBusy(null) }
  }
  const updateRuntime = async (runtime: RuntimeConfig): Promise<boolean> => {
    if (!projectId || busy) return false
    const id = projectId
    setBusy('runtime'); setNotice(null)
    try {
      const updated = await saveRuntime(id, runtime)
      setProjects(previous => previous.map(item => item.id === id ? updated : item))
      if (activeId.current === id) {
        setDetail(previous => previous ? { ...previous, project: updated } : previous)
        setNotice({ key: 'runtime.saved' })
      }
      await refresh(id)
      return true
    } catch (error) { setNotice(errorText(error, t)); return false } finally { setBusy(null) }
  }
  const launchDemo = async () => {
    setBusy('demo'); setNotice(null)
    try {
      const created = await jsonPost<Project | ProjectDetail>('/api/demo', { language: locale })
      const p = 'project' in created ? (created as ProjectDetail).project : created as Project
      setProjects(previous => [p, ...previous.filter(item => item.id !== p.id)]); selectProject(p.id)
    } catch (error) { setNotice(errorText(error, t)) } finally { setBusy(null) }
  }
  const beginResize = (event: PointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const start = event.clientX, width = inspectorWidth
    const move = (e: globalThis.PointerEvent) => setInspectorWidth(Math.max(320, Math.min(window.innerWidth * 0.6, width + start - e.clientX)))
    const end = () => { document.removeEventListener('pointermove', move); document.removeEventListener('pointerup', end); document.body.classList.remove('resizing') }
    document.body.classList.add('resizing'); document.addEventListener('pointermove', move); document.addEventListener('pointerup', end, { once: true })
  }
  const toggleStage = (id: string) => setExpandedStages(previous => { const next = new Set(previous); next.has(id) ? next.delete(id) : next.add(id); return next })
  const realProjects = projects.filter(item => !item.is_demo)
  const switchableProjects = projects
  const projectLabel = project?.name || projects.find(p => p.id === projectId)?.name || t('app.title')

  return <EvidenceLinkContext.Provider value={openEvidence}><div className={`app-shell ${sidebarOpen ? '' : 'sidebar-collapsed'} ${selectedArtifact || selectedReference ? 'inspector-visible' : ''}`} style={{ '--inspector-width': `${inspectorWidth}px` } as CSSProperties}>
    <aside className="sidebar" aria-label={t('sidebar.label')}>
      <div className="brand-row"><div className="brand-mark"><FlaskConical size={18} strokeWidth={1.8} /></div>{sidebarOpen && <span className="brand-name">Auto Research</span>}<button className="language-toggle" onClick={() => setLocale(locale === 'zh' ? 'en' : 'zh')} title={t(locale === 'zh' ? 'language.switchEnglish' : 'language.switchChinese')} aria-label={t(locale === 'zh' ? 'language.switchEnglish' : 'language.switchChinese')}>{t('language.toggle')}</button><button className="icon-button sidebar-toggle" onClick={() => setSidebarOpen(!sidebarOpen)} title={sidebarOpen ? t('sidebar.collapse') : t('sidebar.expand')} aria-label={sidebarOpen ? t('sidebar.collapse') : t('sidebar.expand')}>{sidebarOpen ? <PanelLeftClose size={17} /> : <PanelLeftOpen size={17} />}</button></div>
      {sidebarOpen ? <>
        <button className={`home-nav ${!projectId ? 'active' : ''}`} onClick={goHome} title={t('app.backHome')}><House size={16} /><span>{t('app.home')}</span></button><button className="new-project-button" onClick={() => setNewProjectOpen(true)}><Plus size={16} /><span>{t('sidebar.new')}</span><span className="subtle-shortcut">{t('sidebar.newTag')}</span></button>
        <div className="project-switcher"><span className="sidebar-eyebrow">{t('sidebar.current')}</span><div className="select-wrap"><FolderClosed size={15} /><select aria-label={t('sidebar.select')} value={projectId || ''} onChange={e => { if (e.target.value) selectProject(e.target.value) }} disabled={!switchableProjects.length}><option value="">{t(switchableProjects.length ? 'sidebar.choose' : 'sidebar.noProjects')}</option>{switchableProjects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select><ChevronDown size={13} /></div></div>
        <nav className="research-navigation">{projectId ? <><div className="sidebar-section-title"><span>{t('sidebar.workspace')}</span><span className="tiny-label">{t('sidebar.artifactCount', { count: detail?.artifacts.length || 0 })}</span></div>
          <button className="chat-nav active" onClick={() => { closeViewer(); textareaRef.current?.focus() }}><MessageSquare size={16} /><span>{t('sidebar.chat')}</span></button>
          <div className="stages-list">{STAGES.map(stage => {
            const stageArtifacts = (detail?.artifacts || []).filter(a => stageFor(a.stage) === stage.id)
            const refs = stage.id === 'intake' ? detail?.references || [] : []
            const expanded = expandedStages.has(stage.id)
            const current = !!project?.current_stage && stageFor(project.current_stage) === stage.id
            return <div key={stage.id} className={`stage-group ${current ? 'current' : ''}`}><button className="stage-toggle" onClick={() => toggleStage(stage.id)} aria-expanded={expanded}><span className="stage-chevron">{expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}</span><stage.icon size={15} /><span>{t(stage.labelKey)}</span>{current && currentState === 'running' ? <span className="stage-live-dot" /> : <span className="stage-count">{stageArtifacts.length + refs.length || ''}</span>}</button>{expanded && <div className="stage-children">{refs.map(reference => <button className={`reference-item ${selectedReference?.id === reference.id ? 'selected' : ''}`} key={reference.id} title={reference.name || reference.filename} onClick={() => { setSelectedArtifact(null); setSelectedReference(reference) }}><Paperclip size={13} /><span>{reference.name || reference.filename || t('reference.untitled')}</span><span className="reference-tag">{t('sidebar.original')}</span></button>)}{stageArtifacts.map(artifact => <button key={artifact.id} className={`artifact-item ${selectedArtifact?.id === artifact.id ? 'selected' : ''}`} onClick={() => openArtifact(artifact)} title={titleOf(artifact, t)}><ArtifactIcon artifact={artifact} size={13} /><span>{titleOf(artifact, t)}</span>{artifact.version && artifact.version > 1 ? <span className="artifact-version">v{artifact.version}</span> : null}</button>)}{stage.id === 'intake' && <button className="add-reference-button" disabled={!projectId || !!busy} onClick={() => uploadRef.current?.click()}><Plus size={13} />{t('sidebar.addReferences')}</button>}{!stageArtifacts.length && !refs.length && stage.id !== 'intake' && <p className="stage-empty">{t('sidebar.stageEmpty')}</p>}</div>}</div>
          })}</div>
        </> : <div className="home-sidebar-projects"><div className="sidebar-section-title">{t('sidebar.projects')}</div>{realProjects.length ? realProjects.map(item => <button key={item.id} onClick={() => selectProject(item.id)} title={item.name}><FolderClosed size={15} /><span>{item.name}</span></button>) : <p>{t('sidebar.noProjects')}</p>}</div>}</nav>
        <div className="sidebar-bottom"><button className="demo-entry" onClick={() => void launchDemo()} disabled={!!busy}><Play size={14} /><span>{t('demo.entry')}</span>{busy === 'demo' && <LoaderCircle className="spin" size={13} />}</button><button className="connection-status" title={formatUiMessage(runtimeHint, t)} onClick={() => setNotice(runtimeHint)}><span className={`status-dot ${connected && !runtimesLoading && runtimeReady ? 'green' : ''}`} /><span>{!connected ? t('connection.offline') : runtimesLoading ? t('runtime.loading') : !runtimeInfo ? t('runtime.loadError') : t('runtime.operation', { agent: runtimeName(selectedRuntime, runtimes), status: t(runtimeStatusKey(runtimeInfo)) })}</span><span className="prototype-label">{t('app.prototype')}</span></button></div>
      </> : <div className="collapsed-actions"><button className="icon-button" title={t('app.backHome')} aria-label={t('app.backHome')} onClick={goHome}><House size={19} /></button><button className="icon-button" title={t('sidebar.new')} aria-label={t('sidebar.new')} onClick={() => setNewProjectOpen(true)}><Plus size={19} /></button><button className="icon-button" title={t('sidebar.expandDirectory')} aria-label={t('sidebar.expandDirectory')} onClick={() => setSidebarOpen(true)}><FolderClosed size={18} /></button></div>}
    </aside>

    <main className="chat-workspace">
      <header className="workspace-header"><div className="workspace-heading"><span className="breadcrumb-label">{t('app.research')}</span><span className="breadcrumb-divider">/</span><h1>{projectLabel}</h1>{isDemo && <span className="demo-badge">{t('demo.label')}</span>}</div><div className="workspace-actions">{project && <span className={`project-status status-${currentState}`}><span className="status-dot" />{STATE_LABELS[currentState] ? t(STATE_LABELS[currentState]) : currentState}</span>}{detail && detail.artifacts.length > 0 && !selectedArtifact && !selectedReference && <button className="icon-button" title={t('viewer.latest')} aria-label={t('viewer.latest')} onClick={() => openArtifact(detail.artifacts.at(-1)!)}><FileText size={17} /></button>}</div></header>
      {isDemo && <div className="demo-banner"><FlaskConical size={14} /><span>{t('demo.banner')}</span></div>}
      <div className="conversation-scroll" ref={scrollRef} onScroll={onScroll}>
        <div className="conversation-content">
          {loading && !detail ? <div className="loading-state"><LoaderCircle size={20} className="spin" />{t('chat.loading')}</div> : !detail?.messages.length ? <div className={`welcome-state ${!project ? 'home-welcome' : ''}`}><div className="welcome-symbol"><FlaskConical size={27} strokeWidth={1.45} /></div><p className="welcome-eyebrow">{t('home.eyebrow')}</p><h2>{project ? t('home.projectTitle') : t('home.title')}</h2><p className="welcome-description">{t('home.descriptionA')}<br />{t('home.descriptionB')}</p>{project?.goal && <div className="project-goal"><span>{t('home.goal')}</span><p>{project.goal}</p></div>}{!project ? <><div className="welcome-buttons"><button className="primary-button" onClick={() => setNewProjectOpen(true)}><Plus size={15} />{t('home.start')}</button><button className="text-button" disabled={!!busy} onClick={() => void launchDemo()}>{t('demo.try')}</button></div><section className="home-projects" aria-label={t('home.existing')}><h3>{t('home.existing')}</h3>{realProjects.length ? realProjects.map(item => <button className="home-project-card" key={item.id} onClick={() => selectProject(item.id)}><FolderClosed size={19} /><span className="home-project-copy"><strong>{item.name}</strong>{item.goal && <span>{item.goal}</span>}</span><span className={`project-status status-${item.status}`}><span className="status-dot" />{STATE_LABELS[item.status] ? t(STATE_LABELS[item.status]) : item.status}</span></button>) : <p className="home-projects-empty">{t('home.empty')}</p>}</section></> : <div className="starter-prompts">{[t('home.promptReview'), t('home.promptPilot')].map(text => <button key={text} onClick={() => { updateDraft(text); textareaRef.current?.focus() }}>{text}</button>)}</div>}</div> : <>
            <div className="conversation-start"><span className="session-line" /><span>{t('chat.conversation')}</span><span className="session-line" /></div>
            {detail.messages.map(message => message.role === 'system' ? <div key={message.id} className="system-message"><Circle size={9} /><span>{message.content}</span></div> : <article key={message.id} className={`message message-${message.role}`}><div className="message-meta">{message.role === 'user' ? <><span>{t('role.you')}</span><time>{timeOf(message.created_at, locale)}</time></> : <><div className={`agent-symbol ${message.agent_role === 'reviewer' ? 'reviewer' : ''}`}>{message.agent_role === 'reviewer' ? <CheckCheck size={13} /> : <Sparkles size={13} />}</div><span>{t(ROLE_LABELS[message.agent_role || 'lead'] || 'role.lead')}</span><time>{timeOf(message.created_at, locale)}</time></>}</div><div className="message-body"><Markdown>{message.content}</Markdown></div></article>)}
          </>}
          {detail && <RunHistory runs={detail.runs} runtimes={runtimes} />}
          {pendingDecisions.map(decision => <DecisionCard key={decision.id} decision={decision} busy={!!busy} onChoose={option => void decide(decision, option)} />)}
          {!!detail?.artifacts.length && <div className="recent-artifacts"><span className="recent-artifacts-label">{t('chat.recentArtifacts')}</span>{detail.artifacts.slice(-3).map(artifact => <button key={artifact.id} onClick={() => openArtifact(artifact)}><ArtifactIcon artifact={artifact} /><span>{titleOf(artifact, t)}</span></button>)}</div>}
          {liveRuns.length > 0 && currentState === 'running' && <div className="working-indicator" role="status"><div className="working-dots"><i /><i /><i /></div><span>{t('chat.working', { role: t(ROLE_LABELS[liveRuns[0].agent_role || liveRuns[0].role || 'lead'] || 'role.lead') })}</span>{liveRuns[0].summary && <small>{liveRuns[0].summary}</small>}</div>}
          {['paused', 'interrupted', 'cancelled', 'failed'].includes(currentState) && <div className="run-state-note"><span>{currentState === 'paused' ? t('chat.pausedNote') : currentState === 'interrupted' ? t('chat.interruptedNote') : currentState === 'cancelled' ? t('chat.cancelledNote') : t('chat.failedNote')}</span>{['paused', 'interrupted'].includes(currentState) && <button className="text-button" disabled={!!busy} onClick={() => void control('resume')}>{t('chat.resumeResearch')}</button>}</div>}
        </div>
      </div>
      <div className="composer-area">{showScrollDown && <button className="scroll-down" title={t('chat.latest')} aria-label={t('chat.latest')} onClick={scrollBottom}><ArrowDown size={16} /></button>}{notice && <div className="notice" role="alert"><span>{formatUiMessage(notice, t)}</span>{!runtimeReady && <button className="status-recheck" disabled={!!busy || runtimesLoading} onClick={() => void refreshStatus()}>{t('connection.recheck')}</button>}<button className="icon-button" title={t('chat.dismiss')} aria-label={t('chat.dismiss')} onClick={() => setNotice(null)}><X size={14} /></button></div>}
        {projectId && <>{project && !isDemo && <ProjectRuntime key={project.id} value={selectedRuntime} batch={project.batch_runtime} runtimes={runtimes} busy={!!busy} onSave={updateRuntime} onRefresh={() => void refreshStatus()} />}<div className={`composer ${!project ? 'inactive' : ''}`}><textarea ref={textareaRef} value={draft} onChange={e => updateDraft(e.target.value)} onKeyDown={handleKeyDown} disabled={!project || busy === 'send'} placeholder={!project ? t('chat.placeholderHome') : isDemo ? t('chat.placeholderDemo') : t('chat.placeholder')} aria-label={t('chat.messageLabel')} rows={2} /><div className="composer-toolbar"><div className="composer-tools"><button className="icon-button" onClick={() => uploadRef.current?.click()} disabled={!project || !!busy} title={t('sidebar.addReferences')} aria-label={t('sidebar.addReferences')}>{busy === 'upload' ? <LoaderCircle size={18} className="spin" /> : <Paperclip size={18} />}</button><span className="mode-label"><span className="mode-dot" />{project?.mode === 'autonomous' ? t('chat.autonomous') : t('chat.collaborative')}</span></div><div className="run-controls">{currentState === 'running' && <button className="control-button" onClick={() => void control('pause')} disabled={!!busy} title={t('chat.pauseHint')}><Pause size={13} />{t('chat.pause')}</button>}{['paused', 'interrupted'].includes(currentState) && <button className="control-button" onClick={() => void control('resume')} disabled={!!busy}><Play size={13} />{t('chat.resume')}</button>}{['running', 'paused', 'waiting_decision'].includes(currentState) && <button className="icon-button stop-button" onClick={() => void control('cancel')} disabled={!!busy} aria-label={t('chat.cancel')} title={t('chat.cancel')}><Square size={13} /></button>}<button className="send-button" aria-label={t('chat.send')} title={t('chat.send')} disabled={!project || !draft.trim() || !!busy} onClick={() => void sendMessage()}>{busy === 'send' ? <LoaderCircle size={17} className="spin" /> : <Send size={17} />}</button></div></div></div><div className="composer-footnote"><span>{isDemo ? t('demo.noCodex') : t('chat.evidenceHint')}</span><span>{t('chat.keyboardHint')}</span></div></>}
      </div>
    </main>
    {(selectedArtifact || selectedReference) && projectId && <><div className="inspector-resize" role="separator" aria-label={t('viewer.resize')} aria-orientation="vertical" tabIndex={0} onPointerDown={beginResize} onKeyDown={event => { if (event.key === 'ArrowLeft') setInspectorWidth(w => Math.min(w + 30, window.innerWidth * .6)); if (event.key === 'ArrowRight') setInspectorWidth(w => Math.max(320, w - 30)) }} /><ArtifactViewer key={`${projectId}:${selectedArtifact?.id || selectedReference?.id}`} artifact={(selectedArtifact || selectedReference)!} source={selectedReference ? 'references' : 'artifacts'} projectId={projectId} onClose={closeViewer} /></>}
    <input ref={uploadRef} type="file" multiple className="visually-hidden" onChange={e => void uploadFiles(e.target.files)} aria-label={t('chat.upload')} />
    {newProjectOpen && <NewProjectModal runtimes={runtimes} busy={busy === 'create'} onClose={() => setNewProjectOpen(false)} onCreate={createProject} />}
  </div></EvidenceLinkContext.Provider>
}

function DecisionCard({ decision, busy, onChoose }: { decision: Decision; busy: boolean; onChoose: (id: string) => void }) {
  const { t } = useI18n()
  const [selected, setSelected] = useState<string | null>(null)
  const full = /full|experiment|expand/.test(decision.type || decision.kind || '')
  return <section className="decision-card" aria-label={decision.title}><div className="decision-eyebrow"><span className="decision-icon">{full ? <FlaskConical size={14} /> : <Layers3 size={14} />}</span><span>{full ? t('decision.expand') : t('decision.direction')}</span><span className="waiting-tag">{t('decision.waiting')}</span></div><h3>{decision.title}</h3>{decision.description && <Markdown>{decision.description}</Markdown>}<div className="decision-options">{decision.options.map(option => <button key={option.id} className={`decision-option ${selected === option.id ? 'chosen' : ''}`} disabled={busy} onClick={() => setSelected(option.id)} aria-pressed={selected === option.id}><span className="radio-indicator">{selected === option.id && <span />}</span><span className="option-copy"><span className="option-title">{option.label}{option.recommended && <span className="recommended-tag">{t('decision.recommended')}</span>}</span>{option.description && <span className="option-description">{option.description}</span>}</span></button>)}</div><div className="decision-footer"><span>{t('decision.waitNote')}</span><button className="primary-button" disabled={!selected || busy} onClick={() => selected && onChoose(selected)}>{t('decision.confirm')}</button></div></section>
}

function NewProjectModal({ busy, runtimes, onClose, onCreate }: { busy: boolean; runtimes: RuntimeInfo[]; onClose: () => void; onCreate: (name: string, goal: string, mode: 'collaborative' | 'autonomous', runtime: RuntimeConfig) => Promise<void> }) {
  const { t } = useI18n()
  const dialog = useRef<HTMLDialogElement>(null)
  const [name, setName] = useState(''), [goal, setGoal] = useState(''), [error, setError] = useState<UiMessage>('')
  const [mode, setMode] = useState<'collaborative' | 'autonomous'>('collaborative')
  const [runtime, setRuntime] = useState<RuntimeConfig>(DEFAULT_RUNTIME)
  useEffect(() => { dialog.current?.showModal() }, [])
  const submit = async (event: FormEvent) => { event.preventDefault(); if (!name.trim() || busy) return; setError(''); try { await onCreate(name.trim(), goal.trim(), mode, runtime) } catch (e) { setError(errorText(e, t)) } }
  return <dialog ref={dialog} className="project-dialog" onCancel={event => { if (busy) event.preventDefault(); else onClose() }} onClick={event => { if (event.target === event.currentTarget && !busy) onClose() }}><form onSubmit={submit}><div className="dialog-header"><div className="dialog-symbol"><FlaskConical size={20} /></div><button className="icon-button" type="button" onClick={onClose} disabled={busy} aria-label={t('project.close')}><X size={18} /></button></div><h2>{t('home.start')}</h2><p>{t('project.description')}</p><label htmlFor="project-name">{t('project.name')}</label><input id="project-name" autoFocus value={name} maxLength={100} onChange={e => setName(e.target.value)} placeholder={t('project.namePlaceholder')} required /><label htmlFor="project-goal">{t('project.goal')} <span>{t('project.goalOptional')}</span></label><textarea id="project-goal" value={goal} onChange={e => setGoal(e.target.value)} placeholder={t('project.goalPlaceholder')} rows={3} /><fieldset className="new-project-runtime"><legend>{t('runtime.label')}</legend><RuntimeFields value={runtime} onChange={setRuntime} runtimes={runtimes} disabled={busy} /></fieldset><fieldset className="mode-picker"><legend>{t('project.mode')}</legend><label className={mode === 'collaborative' ? 'selected' : ''}><input type="radio" name="research-mode" value="collaborative" checked={mode === 'collaborative'} onChange={() => setMode('collaborative')} /><span><strong>{t('chat.collaborative')}</strong><small>{t('project.collaborativeDescription')}</small></span></label><label className={mode === 'autonomous' ? 'selected' : ''}><input type="radio" name="research-mode" value="autonomous" checked={mode === 'autonomous'} onChange={() => setMode('autonomous')} /><span><strong>{t('project.autonomous')}</strong><small>{t('project.autonomousDescription')}</small></span></label></fieldset><p className="project-limits">{t('project.limits')}</p>{error && <p className="form-error" role="alert">{formatUiMessage(error, t)}</p>}<div className="dialog-footer"><span><MessageSquare size={13} />{mode === 'collaborative' ? t('project.youDecide') : t('project.authorize')}</span><button className="primary-button" type="submit" disabled={!name.trim() || busy}>{busy && <LoaderCircle size={14} className="spin" />}{t('project.create')}</button></div></form></dialog>
}

function parseCSV(source: string): string[][] {
  const rows: string[][] = []; let row: string[] = [], field = '', quoted = false
  for (let i = 0; i < source.length; i++) { const char = source[i]; if (char === '"') { if (quoted && source[i + 1] === '"') { field += '"'; i++ } else quoted = !quoted } else if (char === ',' && !quoted) { row.push(field); field = '' } else if (char === '\n' && !quoted) { row.push(field.replace(/\r$/, '')); rows.push(row); row = []; field = '' } else field += char }
  if (field || row.length) { row.push(field.replace(/\r$/, '')); rows.push(row) }
  return rows
}
function ArtifactViewer({ artifact, source, projectId, onClose }: {
  artifact: Artifact | Reference
  source: 'artifacts' | 'references'
  projectId: string
  onClose: () => void
}) {
  const { t } = useI18n()
  const file = artifact as Artifact
  const [content, setContent] = useState('')
  const [contentType, setContentType] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<UiMessage>('')
  const [raw, setRaw] = useState(false)
  const [mediaUrl, setMediaUrl] = useState('')
  const [previewable, setPreviewable] = useState(true)
  const endpoint = `/api/projects/${projectId}/${source}/${artifact.id}`
  const rawUrl = `${endpoint}/raw`
  const displayName = source === 'references' ? artifact.name || filenameOf(file) : filenameOf(file)
  const title = source === 'references' ? displayName : titleOf(file, t)

  useEffect(() => {
    let active = true, objectUrl = ''
    const load = async () => {
      const hint = `${artifact.mime_type || ''} ${displayName}`
      const imageHint = /image\/(png|jpeg|gif|webp|avif)|\.(png|jpe?g|gif|webp|avif)$/i.test(hint)
      const pdfHint = /application\/pdf|\.pdf$/i.test(hint)
      const result = imageHint || pdfHint ? null : await request<{ text: string; content_type: string; previewable?: boolean }>(endpoint)
      const type = pdfHint ? 'application/pdf' : result?.content_type || artifact.mime_type || 'text/plain'
      if (imageHint || pdfHint || (type.startsWith('image/') && !type.includes('svg'))) {
        const response = await fetch(rawUrl, { headers: { 'Accept-Language': getStoredLocale() } })
        if (!response.ok) throw new UiError('error.fileRead')
        const blob = await response.blob()
        if (!active) return
        objectUrl = URL.createObjectURL(pdfHint ? new Blob([blob], { type: 'application/pdf' }) : blob)
        setMediaUrl(objectUrl); setContentType(pdfHint ? 'application/pdf' : blob.type || type)
      } else {
        if (!active) return
        setContent(result?.text || ''); setContentType(type)
        setPreviewable(result?.previewable !== false)
      }
      if (active) setLoading(false)
    }
    void load().catch(e => { if (active) { setError(errorText(e, t)); setLoading(false) } })
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [artifact.mime_type, displayName, endpoint, rawUrl])

  const name = displayName.toLowerCase()
  const isJSON = contentType.includes('json') || name.endsWith('.json')
  const isCSV = contentType.includes('csv') || name.endsWith('.csv')
  const isMarkdown = /markdown/.test(contentType) || /\.md$/.test(name) || file.kind === 'markdown'
  const isImage = contentType.startsWith('image/') && !contentType.includes('svg')
  const isPDF = contentType.includes('pdf') || name.endsWith('.pdf')
  const csv = isCSV ? parseCSV(content) : []
  let formatted = content
  if (isJSON) try { formatted = JSON.stringify(JSON.parse(content), null, 2) } catch { /* Preserve invalid JSON for inspection. */ }

  return <aside className="artifact-viewer" aria-label={t('viewer.label')}>
    <header className="viewer-header">
      <div className="viewer-heading"><ArtifactIcon artifact={file} size={18} /><span>{title}</span></div>
      <button className="icon-button" onClick={onClose} title={t('viewer.close')} aria-label={t('viewer.close')}><PanelRightClose size={18} /></button>
    </header>
    <div className="viewer-toolbar">
      <div><span className="file-format">{isPDF ? 'PDF' : isMarkdown ? 'MARKDOWN' : isJSON ? 'JSON' : isCSV ? 'CSV' : isImage ? t('viewer.image') : t('viewer.text')}</span>{source === 'references' ? <span className="viewer-version">{t('viewer.original')}</span> : file.version && <span className="viewer-version">{t('viewer.version', { version: file.version })}</span>}</div>
      <div className="viewer-tool-actions">{!isImage && !isPDF && previewable && <button onClick={() => setRaw(!raw)} className={raw ? 'active' : ''}>{raw ? t('viewer.preview') : t('viewer.source')}</button>}<a href={rawUrl} download={displayName} title={t('viewer.downloadOriginal')}>{t('viewer.download')}</a></div>
    </div>
    <div className={`viewer-scroll ${isPDF && !loading && !error ? 'pdf-display' : ''}`}>
      {loading ? <div className="viewer-loading"><LoaderCircle className="spin" size={20} />{t('viewer.loading')}</div>
        : error ? <div className="viewer-error">{formatUiMessage(error, t)}</div>
        : !previewable ? <div className="preview-unavailable"><FileText size={28} /><p>{t('viewer.unavailable')}</p><a href={rawUrl} download={displayName}>{t('viewer.downloadToView')}</a></div>
        : isPDF ? <iframe className="pdf-preview" src={mediaUrl} title={title} />
        : isImage ? <div className="image-preview"><img src={mediaUrl} alt={title} onError={() => setError({ key: 'error.image' })} /></div>
        : raw ? <pre className="source-code">{content}</pre>
        : isMarkdown ? <Markdown>{content}</Markdown>
        : isJSON ? <pre className="source-code json-code">{formatted}</pre>
        : isCSV ? <div className="csv-preview"><table><thead><tr>{csv[0]?.map((cell, i) => <th key={i}>{cell}</th>)}</tr></thead><tbody>{csv.slice(1).map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody></table><p>{t('viewer.rows', { count: Math.max(0, csv.length - 1) })}</p></div>
        : <pre className="plain-text">{content}</pre>}
    </div>
    <footer className="viewer-footer"><span><CircleCheck size={14} />{source === 'references' ? t('viewer.referenceNote') : t('viewer.saved')}</span>{file.validation_status && <span>{({ passed: t('validation.passed'), issues: t('validation.issues'), unverified: t('validation.unverified'), pending: t('validation.pending') } as Record<string, string>)[file.validation_status] || file.validation_status}</span>}</footer>
  </aside>
}
