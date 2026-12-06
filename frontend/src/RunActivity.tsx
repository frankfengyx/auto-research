import { useEffect, useId, useState } from 'react'
import { Check, ChevronDown, ChevronRight, Circle, CircleAlert, FileText, Globe, ListChecks, LoaderCircle, MessageSquare, RotateCw, Terminal, Wrench } from 'lucide-react'
import { getRunActivity } from './api'
import { useI18n } from './i18n'
import type { TranslationKey, Translator } from './i18n'
import type { ActivityItem, ActivityState, Run, RunActivityData } from './types'

const live = (run: Run) => ['running', 'queued', 'pending'].includes(run.status)
const roles: Record<string, TranslationKey> = { researcher: 'role.researcher', lead: 'role.lead', worker: 'role.worker', reviewer: 'role.reviewer' }
const stages: Record<string, TranslationKey> = { intake: 'stage.intake', ideas: 'stage.ideas', plan: 'stage.plan', pilot: 'stage.pilot', experiment: 'stage.experiment', full: 'stage.experiment', report: 'stage.report' }
const kinds: Record<ActivityItem['kind'], TranslationKey> = {
  stage: 'activity.stage', tool: 'activity.tool', command: 'activity.command', file: 'activity.file',
  web: 'activity.web', commentary: 'activity.update', plan: 'activity.plan', retry: 'activity.retry',
}
const labels: Record<string, TranslationKey> = {
  'Read file': 'activity.readFile', 'Read PDF': 'activity.readPdf', 'Search files': 'activity.searchFiles',
  'Run Python': 'activity.python', 'Run command': 'activity.command', 'Run started': 'activity.started',
  'Execution started': 'activity.started', 'Plan updated': 'activity.plan', 'Retrying': 'activity.retry',
  'Research stage': 'activity.stage', 'Tool call': 'activity.tool', 'Edit files': 'activity.file',
  'Search web': 'activity.web', 'Updated plan': 'activity.plan', 'Progress update': 'activity.update',
  'Reconnecting': 'activity.retry', 'Execution blocked': 'activity.failed', 'Execution error': 'activity.failed',
}
const states: Record<ActivityState, TranslationKey> = {
  running: 'activity.running', completed: 'activity.completed', failed: 'activity.failed',
  cancelled: 'activity.cancelled', interrupted: 'activity.interrupted', info: 'activity.recorded',
}
const icons = { stage: Circle, tool: Wrench, command: Terminal, file: FileText, web: Globe, commentary: MessageSquare, plan: ListChecks, retry: RotateCw }
const runLabel = (run: Run, t: Translator) => [t(roles[run.agent_role || run.role || 'lead'] || 'role.lead'), stages[run.stage || ''] ? t(stages[run.stage!]) : run.stage].filter(Boolean).join(' · ')
const itemLabel = (item: ActivityItem, t: Translator) => labels[item.label] ? t(labels[item.label]) : item.kind === 'commentary' ? t('activity.update') : item.label || t(kinds[item.kind])

export function RunActivity({ projectId, runs }: { projectId: string; runs: Run[] }) {
  const { t } = useI18n()
  const [chosen, setChosen] = useState<string | null>(null)
  const [inspect, setInspect] = useState(false)
  const candidates = runs.filter(run => !run.is_demo)
  const latest = [...candidates].reverse().find(live) || candidates.at(-1)
  const selected = candidates.find(run => run.id === chosen) || latest
  if (!selected) return null
  return <ActivityPanel key={selected.id} projectId={projectId} run={selected} runs={candidates}
    initialOpen={inspect} onChoose={id => { setChosen(id === latest?.id ? null : id); setInspect(true) }}
    pickerLabel={t('activity.viewRun')} />
}

function ActivityPanel({ projectId, run, runs, onChoose, pickerLabel, initialOpen }: {
  projectId: string; run: Run; runs: Run[]; onChoose: (id: string) => void; pickerLabel: string; initialOpen: boolean
}) {
  const { t } = useI18n()
  const id = useId()
  const active = live(run)
  const [preference, setPreference] = useState<boolean | null>(initialOpen ? true : null)
  const [all, setAll] = useState(false)
  const [data, setData] = useState<RunActivityData | null>(null)
  const [unavailable, setUnavailable] = useState(false)
  const [loading, setLoading] = useState(false)
  const expanded = preference ?? active

  useEffect(() => {
    if (!active && !expanded) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const controller = new AbortController()
    const fetchActivity = async () => {
      let failed = false
      let catchingUp = false
      try {
        const next = await getRunActivity(projectId, run.id, controller.signal)
        catchingUp = next.catching_up === true
        if (!stopped && next.run_id === run.id) { setData(next); setUnavailable(false) }
      } catch {
        failed = true
        if (!stopped) setUnavailable(true)
      } finally {
        if (!stopped) {
          setLoading(false)
          if (active || expanded || failed || catchingUp) timer = setTimeout(fetchActivity, 2000)
        }
      }
    }
    setLoading(true)
    void fetchActivity()
    return () => { stopped = true; controller.abort(); clearTimeout(timer) }
  }, [projectId, run.id, run.status, active, expanded])

  const items = data?.items || []
  const visible = all ? items : items.slice(-6)
  const headerState: ActivityState = active ? 'running' : run.status === 'completed' ? 'completed' : run.status === 'failed' ? 'failed' : run.status === 'cancelled' ? 'cancelled' : 'interrupted'
  return <section className="run-activity" aria-label={t('activity.title')}>
    <button type="button" className="activity-heading" aria-expanded={expanded} aria-controls={id} onClick={() => setPreference(!expanded)}>
      {active ? <LoaderCircle size={15} className="spin" /> : headerState === 'completed' ? <Check size={15} /> : <CircleAlert size={15} />}
      <span className="activity-heading-copy"><span className="activity-title">{t('activity.title')}</span><span className="activity-subtitle">{runLabel(run, t)}</span></span>
      <span className="activity-count">{active ? t('activity.running') : t(states[headerState])}</span>
      {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
    </button>
    {expanded && <div className="activity-panel" id={id}>
      {runs.length > 1 && <label className="activity-run-picker"><span>{pickerLabel}</span><select aria-label={pickerLabel} value={run.id} onChange={event => onChoose(event.target.value)}>{runs.map((candidate, index) => <option key={candidate.id} value={candidate.id}>{index + 1} · {runLabel(candidate, t)}</option>)}</select></label>}
      {unavailable && <p className="activity-warning" role="status">{t('activity.reconnecting')}</p>}
      {items.length > 0 ? <>
        {items.length > 6 && <button type="button" className="activity-more" onClick={() => setAll(!all)}>{t(all ? 'activity.showLess' : 'activity.showAll', { count: items.length })}</button>}
        <ol className="activity-list">{visible.map(item => <ActivityRow key={item.id} item={item} active={active} runStatus={run.status} />)}</ol>
        {data?.catching_up && <p className="activity-empty">{t('activity.loading')}</p>}
        {data?.truncated && <p className="activity-empty">{t('activity.limited')}</p>}
      </> : <p className="activity-empty">{t(loading || data?.catching_up ? 'activity.loading' : active ? 'activity.waiting' : 'activity.noHistory')}</p>}
    </div>}
  </section>
}

function ActivityRow({ item, active, runStatus }: { item: ActivityItem; active: boolean; runStatus: string }) {
  const { t, locale } = useI18n()
  // A stale response must never leave a spinner on a stopped run or invent
  // successful tool completion when the final tool event was not recorded.
  const state = item.status === 'running' && !active && !item.id.startsWith('job:') ? (runStatus === 'cancelled' ? 'cancelled' : 'interrupted') : item.status
  const Icon = icons[item.kind] || Wrench
  const timestamp = item.finished_at || item.started_at
  const time = timestamp ? new Date(timestamp).toLocaleTimeString(locale === 'zh' ? 'zh-CN' : 'en-US', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : null
  return <li className={`activity-row is-${state}`} data-activity-id={item.id} data-status={state}>
    <span className="activity-icon" title={t(states[state])} aria-label={t(states[state])}>{state === 'running' ? <LoaderCircle size={14} className="spin" /> : state === 'completed' ? <Check size={14} /> : ['failed', 'cancelled', 'interrupted'].includes(state) ? <CircleAlert size={14} /> : <Icon size={14} />}</span>
    <div className="activity-item-copy"><div className="activity-item-title"><span>{itemLabel(item, t)}</span>{time && <time className="activity-time" dateTime={timestamp}>{time}</time>}</div>
      {item.detail && <p className="activity-detail">{item.detail}</p>}
      {item.command && <details className="activity-command"><summary>{t('activity.viewCommand')}</summary><pre>{item.command}</pre></details>}
      {item.exit_code !== undefined && item.exit_code !== 0 && <span className="activity-detail">{t('activity.exitCode', { code: item.exit_code })}</span>}
    </div>
  </li>
}
