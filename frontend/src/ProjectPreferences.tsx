import { useEffect, useRef, useState } from 'react'
import { LoaderCircle, Settings2, X } from 'lucide-react'
import { useI18n } from './i18n'
import type { Project, ProjectPreferences as Preferences } from './types'

export function PreferenceFields({ mode, minutes, onMode, onMinutes, disabled = false }: {
  mode: Preferences['mode']; minutes: string; onMode: (mode: Preferences['mode']) => void; onMinutes: (minutes: string) => void; disabled?: boolean
}) {
  const { t } = useI18n()
  return <div className="preference-fields"><fieldset className="mode-picker"><legend>{t('project.mode')}</legend>{(['autonomous', 'collaborative'] as const).map(value => <label key={value} className={mode === value ? 'selected' : ''}><input type="radio" name="research-mode" value={value} checked={mode === value} onChange={() => onMode(value)} disabled={disabled} /><span><strong>{t(value === 'autonomous' ? 'project.autonomous' : 'chat.collaborative')}</strong><small>{t(value === 'autonomous' ? 'project.autonomousDescription' : 'project.collaborativeDescription')}</small></span></label>)}</fieldset><label className="preference-time">{t('preferences.minutes')}<input type="number" min="1" max="10080" step="1" value={minutes} onChange={event => onMinutes(event.target.value)} disabled={disabled} placeholder={t('preferences.unlimited')} /></label><p className="runtime-help">{t('preferences.timeHint')}</p></div>
}
export function ProjectPreferences({ project, busy, onSave }: { project: Project; busy: boolean; onSave: (value: Preferences) => Promise<boolean> }) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false), [mode, setMode] = useState<Preferences['mode']>('autonomous'), [minutes, setMinutes] = useState('')
  const [invalid, setInvalid] = useState(false)
  const container = useRef<HTMLDivElement>(null), trigger = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    const click = (event: globalThis.PointerEvent) => { if (!container.current?.contains(event.target as Node)) setOpen(false) }
    const key = (event: globalThis.KeyboardEvent) => { if (event.key === 'Escape') { setOpen(false); trigger.current?.focus() } }
    document.addEventListener('pointerdown', click); document.addEventListener('keydown', key)
    return () => { document.removeEventListener('pointerdown', click); document.removeEventListener('keydown', key) }
  }, [open])
  return <div className="project-preferences" ref={container}><button ref={trigger} className="icon-button" aria-label={t('preferences.title')} title={t('preferences.title')} aria-expanded={open} onClick={() => { if (!open) { setMode(project.mode === 'collaborative' ? 'collaborative' : 'autonomous'); setMinutes(typeof project.max_minutes === 'number' ? String(project.max_minutes) : ''); setInvalid(false) } setOpen(!open) }}><Settings2 size={17} /></button>{open && <section className="preferences-popover" aria-label={t('preferences.title')}><div className="runtime-panel-header"><strong>{t('preferences.title')}</strong><button className="icon-button" aria-label={t('preferences.close')} onClick={() => setOpen(false)}><X size={15} /></button></div><form onSubmit={async event => { event.preventDefault(); const max_minutes = minutes.trim() ? Number(minutes) : null; if (max_minutes !== null && (!Number.isInteger(max_minutes) || max_minutes < 1 || max_minutes > 10080)) { setInvalid(true); return } if (await onSave({ mode, max_minutes })) setOpen(false) }}><PreferenceFields mode={mode} minutes={minutes} onMode={setMode} onMinutes={setMinutes} disabled={busy} /><p className="runtime-help">{t('preferences.hint')}</p>{invalid && <p className="form-error" role="alert">{t('preferences.invalid')}</p>}<div className="runtime-footer"><button className="primary-button" disabled={busy} type="submit">{busy && <LoaderCircle size={13} className="spin" />}{t('preferences.save')}</button></div></form></section>}</div>
}
