import { useEffect, useId, useRef, useState } from 'react'
import { ChevronDown, LoaderCircle, X } from 'lucide-react'
import { useI18n } from './i18n'
import type { Translator, TranslationKey } from './i18n'
import type { Run, RuntimeConfig, RuntimeInfo } from './types'

export const DEFAULT_RUNTIME: RuntimeConfig = { agent: 'codex', model: null, provider: null, effort: null }
const effortKeys: Record<string, TranslationKey> = { low: 'runtime.low', medium: 'runtime.medium', high: 'runtime.high', xhigh: 'runtime.xhigh', minimal: 'runtime.minimal', none: 'runtime.none', max: 'runtime.max' }
const effortLabel = (effort: string, t: Translator) => effortKeys[effort] ? t(effortKeys[effort]) : effort
export const runtimeName = (config: RuntimeConfig, runtimes: RuntimeInfo[]) => runtimes.find(item => item.id === config.agent)?.name || config.agent
export function runtimeDescription(config: RuntimeConfig, runtimes: RuntimeInfo[], t: Translator, useDefaults = true) {
  const runtime = runtimes.find(item => item.id === config.agent)
  const model = config.model || (useDefaults ? runtime?.default_model : null)
  const provider = config.provider || (useDefaults ? runtime?.default_provider : null)
  return [runtimeName(config, runtimes), model || t('runtime.unknown'), provider, config.effort ? effortLabel(config.effort, t) : null].filter(Boolean).join(' · ')
}
export const runtimeStatusKey = (runtime?: RuntimeInfo): TranslationKey => runtime?.ready ? 'runtime.ready' : !runtime?.installed ? 'runtime.notInstalled' : 'runtime.notReady'

export function RuntimeFields({ value, onChange, runtimes, disabled = false }: {
  value: RuntimeConfig; onChange: (value: RuntimeConfig) => void; runtimes: RuntimeInfo[]; disabled?: boolean
}) {
  const { t, locale } = useI18n()
  const id = useId()
  const runtime = runtimes.find(item => item.id === value.agent)
  const models = runtime?.models || []
  const modelValue = (model: string, provider: string | null | undefined) => JSON.stringify([model, provider || null])
  const chosen = models.find(item => item.id === (value.model || runtime?.default_model) && (!item.provider || item.provider === (value.provider || runtime?.default_provider)))
  const efforts = chosen?.efforts || []
  const defaultEffort = chosen?.default_effort || runtime?.default_effort
  const unlisted = value.model && !models.some(item => item.id === value.model && (item.provider || null) === value.provider)
  return <div className="runtime-fields">
    <div className="runtime-field"><label htmlFor={`${id}-agent`}>{t('runtime.agent')}</label><select id={`${id}-agent`} value={value.agent} disabled={disabled || !runtimes.length} onChange={event => onChange({ ...DEFAULT_RUNTIME, agent: event.target.value as RuntimeConfig['agent'] })}>
      {!runtime && <option value={value.agent}>{value.agent}</option>}
      {runtimes.map(item => <option key={item.id} value={item.id}>{item.name}{item.ready ? '' : ` · ${t(runtimeStatusKey(item))}`}</option>)}
    </select></div>
    <div className="runtime-field runtime-model-field"><label htmlFor={`${id}-model`}>{t('runtime.model')}</label><select id={`${id}-model`} value={value.model ? modelValue(value.model, value.provider) : ''} disabled={disabled || !runtime} onChange={event => {
      const [model, provider] = event.target.value ? JSON.parse(event.target.value) as [string, string | null] : [null, null]
      onChange({ ...value, model, provider, effort: null })
    }}>
      <option value="">{runtime?.default_model ? t('runtime.defaultModel', { model: runtime.default_model }) : t('runtime.auto')}</option>
      {unlisted && <option value={modelValue(value.model!, value.provider)}>{t('runtime.unlisted', { model: value.model! })}</option>}
      {models.map(item => <option key={modelValue(item.id, item.provider)} value={modelValue(item.id, item.provider)}>{item.name || item.id}{item.provider ? ` · ${item.provider}` : ''}</option>)}
    </select></div>
    {efforts.length > 0 && <div className="runtime-field"><label htmlFor={`${id}-effort`}>{t('runtime.effort')}</label><select id={`${id}-effort`} value={value.effort || ''} disabled={disabled} onChange={event => onChange({ ...value, effort: event.target.value || null })}>
      <option value="">{defaultEffort ? t('runtime.defaultEffort', { effort: effortLabel(defaultEffort, t) }) : t('runtime.auto')}</option>
      {value.effort && !efforts.includes(value.effort) && <option value={value.effort}>{value.effort}</option>}
      {efforts.map(effort => <option key={effort} value={effort}>{effortLabel(effort, t)}</option>)}
    </select></div>}
    {!runtimes.length ? <p className="runtime-help">{t('runtime.loading')}</p> : !runtime?.ready ? <p className="runtime-help">{t('runtime.setup', { agent: runtimeName(value, runtimes) })}</p> : !models.length ? <p className="runtime-help">{t('runtime.noModels')}</p> : null}
    <details className="runtime-diagnostic"><summary>{locale === 'zh' ? '手动填写模型配置' : 'Custom model settings'}</summary>
      <div className="runtime-field"><label htmlFor={`${id}-custom-model`}>{locale === 'zh' ? '模型 ID' : 'Model ID'}</label><input id={`${id}-custom-model`} value={value.model || ''} disabled={disabled} onChange={event => onChange({ ...value, model: event.target.value || null, provider: null, effort: null })} /></div>
      <div className="runtime-field"><label htmlFor={`${id}-custom-provider`}>{locale === 'zh' ? '提供方 ID（可选）' : 'Provider ID (optional)'}</label><input id={`${id}-custom-provider`} value={value.provider || ''} disabled={disabled} onChange={event => onChange({ ...value, provider: event.target.value || null })} /></div>
      <div className="runtime-field"><label htmlFor={`${id}-custom-effort`}>{locale === 'zh' ? '推理强度 ID（可选）' : 'Reasoning effort ID (optional)'}</label><input id={`${id}-custom-effort`} value={value.effort || ''} disabled={disabled} onChange={event => onChange({ ...value, effort: event.target.value || null })} /></div>
      <p>{locale === 'zh' ? '留空跟随原生配置；是否支持由所选 agent 验证。' : 'Leave empty to use native defaults. The selected agent validates support.'}</p>
    </details>
    <ExecutionCapabilities runtime={runtime} />
    {runtime?.error && <details className="runtime-diagnostic"><summary>{t(runtimeStatusKey(runtime))}</summary><p>{runtime.error}</p></details>}
  </div>
}

function ExecutionCapabilities({ runtime }: { runtime?: RuntimeInfo }) {
  const { t } = useI18n()
  const gpu = runtime?.execution?.gpu_details
  if (!gpu) return null
  const framework = gpu.framework
  const frameworkStatus = framework.compute_ok ? 'runtime.gpuComputeVerified' : framework.status === 'not_installed' ? 'runtime.gpuFrameworkMissing' : framework.status === 'not_checked' ? 'runtime.gpuUnchecked' : 'runtime.gpuFrameworkUnavailable'
  return <details className="runtime-diagnostic runtime-resources">
    <summary>{t('runtime.resources')} · {t(gpu.driver.available ? 'runtime.gpuAccessible' : 'runtime.gpuUnavailable')}</summary>
    <dl>
      <div><dt>{t('runtime.gpuHardware')}</dt><dd>{t(gpu.physical_present ? 'runtime.gpuDetected' : 'runtime.gpuNotDetected')}</dd></div>
      <div><dt>{t('runtime.gpuExecutor')}</dt><dd>{t(gpu.mode === 'off' ? 'runtime.gpuDisabled' : gpu.driver.available ? 'runtime.gpuAccessible' : 'runtime.gpuUnavailable')}</dd></div>
      <div><dt>PyTorch CUDA</dt><dd>{t(frameworkStatus)}{framework.torch_version && ` · ${framework.torch_version}`}</dd></div>
      {framework.device_name && <div><dt>{t('runtime.gpuDevice')}</dt><dd>{framework.device_name}</dd></div>}
      {framework.python && <div><dt>Python</dt><dd>{framework.python}</dd></div>}
    </dl>
    {(gpu.driver.error || framework.error) && <p>{[gpu.driver.error, framework.error].filter(Boolean).join('\n')}</p>}
  </details>
}

export function ProjectRuntime({ value, batch, runtimes, busy, onSave, onRefresh }: {
  value: RuntimeConfig; batch?: RuntimeConfig | null; runtimes: RuntimeInfo[]; busy: boolean; onSave: (value: RuntimeConfig) => Promise<boolean>; onRefresh: () => void
}) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(value)
  const container = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const panelId = useId()
  useEffect(() => {
    if (!open) return
    const click = (event: globalThis.PointerEvent) => { if (!container.current?.contains(event.target as Node)) setOpen(false) }
    const key = (event: globalThis.KeyboardEvent) => { if (event.key === 'Escape') { setOpen(false); trigger.current?.focus() } }
    document.addEventListener('pointerdown', click); document.addEventListener('keydown', key)
    return () => { document.removeEventListener('pointerdown', click); document.removeEventListener('keydown', key) }
  }, [open])
  const description = runtimeDescription(value, runtimes, t)
  const runtime = runtimes.find(item => item.id === value.agent)
  return <div className="project-runtime" ref={container}>
    <button ref={trigger} className="runtime-trigger" type="button" aria-label={t('runtime.next')} aria-expanded={open} aria-controls={panelId} title={description} onClick={() => { if (!open) setDraft(value); setOpen(!open) }}>
      <span className={`status-dot ${runtime?.ready ? 'green' : ''}`} /><span className="runtime-trigger-label">{t('runtime.next')}</span><span className="runtime-trigger-value">{description}</span><ChevronDown size={13} />
    </button>
    {open && <section id={panelId} className="runtime-popover" aria-label={t('runtime.label')}>
      <div className="runtime-panel-header"><strong>{t('runtime.next')}</strong><button className="icon-button" type="button" aria-label={t('runtime.close')} onClick={() => { setOpen(false); trigger.current?.focus() }}><X size={15} /></button></div>
      <RuntimeFields value={draft} onChange={setDraft} runtimes={runtimes} disabled={busy} />
      <p className="runtime-help">{t('runtime.nextHint')}</p>
      {batch && <p className="runtime-current"><span>{t('runtime.current')}</span>{runtimeDescription(batch, runtimes, t, false)}</p>}
      <div className="runtime-footer"><button className="text-button" type="button" disabled={busy} onClick={onRefresh}>{t('connection.recheck')}</button><button className="primary-button" type="button" disabled={busy || !runtimes.length} onClick={async () => { if (await onSave(draft)) { setOpen(false); trigger.current?.focus() } }}>{busy && <LoaderCircle size={13} className="spin" />}{t('runtime.save')}</button></div>
    </section>}
  </div>
}

export function RunHistory({ runs, runtimes }: { runs: Run[]; runtimes: RuntimeInfo[] }) {
  const { t } = useI18n()
  if (!runs.length) return null
  const roleKeys: Record<string, TranslationKey> = { researcher: 'role.researcher', lead: 'role.lead', worker: 'role.worker', reviewer: 'role.reviewer' }
  const stateKeys: Record<string, TranslationKey> = { running: 'status.running', completed: 'status.completed', failed: 'status.failed', cancelled: 'status.cancelled', interrupted: 'status.interrupted' }
  return <details className="run-history"><summary>{t('runtime.history', { count: runs.length })}</summary><ol>{runs.map(run => <li key={run.id}>
    <div><strong>{t(roleKeys[run.agent_role || run.role || 'lead'] || 'role.lead')}</strong><span>{stateKeys[run.status] ? t(stateKeys[run.status]) : run.status}</span></div>
    <p>{run.is_demo ? t('runtime.demo') : run.resolved_runtime?.model ? <><span className="run-runtime-label">{t('runtime.actual')}</span>{runtimeDescription(run.resolved_runtime, runtimes, t, false)}</> : t('runtime.unresolved')}</p>
  </li>)}</ol></details>
}
