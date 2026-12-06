import { useState } from 'react'
import { useI18n } from './i18n'
import { jsonPost } from './api'
import type { NativeInteraction } from './types'

type Question = { id: string; isSecret?: boolean; header?: string; question: string; options?: { label: string; description?: string }[] }
export function NativeInteractions({ projectId, items, onAnswered }: { projectId: string; items: NativeInteraction[]; onAnswered: () => void }) {
  return <div className="native-interactions">{items.filter(item => item.status === 'pending').map(item => <Interaction key={item.id} projectId={projectId} item={item} onAnswered={onAnswered} />)}</div>
}
function Interaction({ projectId, item, onAnswered }: { projectId: string; item: NativeInteraction; onAnswered: () => void }) {
  const { locale } = useI18n()
  const zh = locale === 'zh'
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [raw, setRaw] = useState('{}')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const params = item.params
  const questions = (params.questions || []) as Question[]
  const acpOptions = (params.options || []) as { optionId: string; name: string; kind?: string }[]
  const userInput = item.method === 'item/tool/requestUserInput'
  const approval = ['item/commandExecution/requestApproval', 'item/fileChange/requestApproval'].includes(item.method)
  const availableDecisions = (params.availableDecisions || []) as unknown[]
  const legacy = ['execCommandApproval', 'applyPatchApproval'].includes(item.method)
  const permissions = item.method === 'item/permissions/requestApproval'
  const elicitation = item.method === 'mcpServer/elicitation/request'
  const send = async (response: Record<string, unknown>) => {
    setBusy(true); setError('')
    try { await jsonPost(`/api/projects/${projectId}/interactions/${item.id}/response`, { response }); onAnswered() }
    catch (err) { setError(err instanceof Error ? err.message : String(err)) }
    finally { setBusy(false) }
  }
  const note = params.reason || params.message
  return <section className="native-interaction" aria-label={zh ? 'Agent 请求' : 'Agent request'}>
    <strong>{userInput ? (zh ? 'Agent 有一个问题' : 'A question from the agent') : (zh ? 'Agent 请求确认' : 'The agent requests confirmation')}</strong>
    <p className="runtime-help">{zh ? `来自 ${item.agent} 的原生请求。` : `A native request from ${item.agent}.`}</p>
    {typeof note === 'string' && <p>{note}</p>}
    {params.command != null && <pre>{typeof params.command === 'string' ? params.command : JSON.stringify(params.command, null, 2)}</pre>}
    {userInput ? <form onSubmit={event => { event.preventDefault(); void send({ answers: Object.fromEntries(questions.map(q => [q.id, { answers: [answers[q.id] || ''] }])) }) }}>
      {questions.map(q => <fieldset key={q.id}><legend>{q.question}</legend>{q.options?.map(option => <label className="interaction-option" key={option.label}><input type="radio" name={`${item.id}-${q.id}`} checked={answers[q.id] === option.label} onChange={() => setAnswers({ ...answers, [q.id]: option.label })} /><span>{option.label}{option.description && <small>{option.description}</small>}</span></label>)}<input type={q.isSecret ? "password" : "text"} aria-label={q.question} placeholder={zh ? '选择上面的选项，或填写回答' : 'Choose an option or write an answer'} value={answers[q.id] || ''} onChange={event => setAnswers({ ...answers, [q.id]: event.target.value })} /></fieldset>)}<button className="primary-button" disabled={busy || questions.some(q => !answers[q.id]?.trim())}>{zh ? '发送回答' : 'Send answers'}</button>
    </form> : <div>
      {!approval && !legacy && <details><summary>{zh ? '查看请求详情' : 'Request details'}</summary><pre>{JSON.stringify(params, null, 2)}</pre></details>}
      <div className="interaction-actions">
        {approval && !!availableDecisions.length && availableDecisions.map((decision, i) => <button key={i} disabled={busy} onClick={() => void send({ decision })}>{typeof decision === 'string' ? ({ accept: zh ? '允许这次操作' : 'Allow once', acceptForSession: zh ? '本会话允许' : 'Allow for session', decline: zh ? '拒绝' : 'Decline', cancel: zh ? '取消' : 'Cancel' }[decision] || decision) : JSON.stringify(decision)}</button>)}
        {approval && !availableDecisions.length && <><button disabled={busy} onClick={() => void send({ decision: 'accept' })}>{zh ? '允许这次操作' : 'Allow once'}</button><button disabled={busy} onClick={() => void send({ decision: 'decline' })}>{zh ? '拒绝' : 'Decline'}</button></>}
        {legacy && <><button disabled={busy} onClick={() => void send({ decision: 'approved' })}>{zh ? '允许' : 'Allow'}</button><button disabled={busy} onClick={() => void send({ decision: { denied: { rejection: zh ? '用户拒绝' : 'Declined by user' } } })}>{zh ? '拒绝' : 'Decline'}</button></>}
        {!!acpOptions.length && acpOptions.map(option => <button key={option.optionId} disabled={busy} onClick={() => void send({ outcome: { outcome: 'selected', optionId: option.optionId } })}>{option.name}</button>)}
        {permissions && <><button disabled={busy} onClick={() => void send({ permissions: params.permissions || {}, scope: 'turn' })}>{zh ? '允许所列权限（本轮）' : 'Allow listed permissions for this turn'}</button><button disabled={busy} onClick={() => void send({ permissions: {}, scope: 'turn' })}>{zh ? '拒绝' : 'Decline'}</button></>}
      </div>
      {elicitation && <form onSubmit={event => { event.preventDefault(); try { void send({ action: 'accept', content: JSON.parse(raw) }) } catch { setError(zh ? '请填写有效的 JSON。' : 'Enter valid JSON.') } }}><label>{zh ? '按照上方请求格式填写内容（JSON）' : 'Enter content using the requested schema (JSON)'}<textarea value={raw} onChange={event => setRaw(event.target.value)} /></label><div className="interaction-actions"><button disabled={busy}>{zh ? '提交' : 'Submit'}</button><button type="button" disabled={busy} onClick={() => void send({ action: 'decline' })}>{zh ? '拒绝' : 'Decline'}</button></div></form>}
    </div>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>
}
