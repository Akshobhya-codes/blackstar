import { useEffect, useRef, useState, type JSX } from 'react'
import { api, type ChatAction } from '../lib/api'

type Msg = { role: 'user' | 'assistant'; content: string; actions?: ChatAction[]; err?: boolean }

const SUGGEST = [
  'Summarize what is on my screen',
  'Explain this call like I am new to markets',
  'What could prove this wrong?',
  'Track Port Arthur refinery and run it',
]

/** Floating desk assistant: answers only from what is on screen, and can operate the terminal. */
export function ChatBox(props: {
  focusId: string | null
  runId: string | null
  view: string
  onActions: (a: ChatAction[]) => void
}) {
  const [open, setOpen] = useState(false)
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth' }) }, [msgs, busy])

  const send = async (m: string) => {
    const q = m.trim()
    if (!q || busy) return
    const history = msgs.map(({ role, content }) => ({ role, content }))
    setMsgs((x) => [...x, { role: 'user', content: q }])
    setText('')
    setBusy(true)
    try {
      const r = await api.chat({ message: q, history, focus_id: props.focusId, run_id: props.runId, view: props.view })
      setMsgs((x) => [...x, { role: 'assistant', content: r.reply, actions: r.actions }])
      if (r.actions.length) props.onActions(r.actions)
    } catch (e) {
      setMsgs((x) => [...x, { role: 'assistant', content: (e as Error).message, err: true }])
    } finally {
      setBusy(false)
    }
  }

  if (!open) {
    return <button className="chat-fab" onClick={() => setOpen(true)}>💬 ASK BLACKSTAR</button>
  }
  return (
    <div className="chat">
      <div className="chat-h">
        <span className="fk">AI</span> ASK BLACKSTAR
        <span className="grow" />
        <button className="mini" onClick={() => setMsgs([])} title="clear">CLEAR</button>
        <button className="mini" onClick={() => setOpen(false)} title="minimize">▁</button>
      </div>
      <div className="chat-b">
        {msgs.length === 0 && (
          <div className="chat-hello">
            Ask me anything about what you're looking at, or tell me what to do (track something, run an analysis, open a screen).
            <div className="chips">{SUGGEST.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}</div>
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`cm ${m.role} ${m.err ? 'err' : ''}`}>
            <div className="cm-t">{m.role === 'assistant' && !m.err ? <Md text={m.content} /> : m.content}</div>
            {m.actions && m.actions.length > 0 && (
              <div className="cm-a">{m.actions.map((a, j) => <span key={j} className="tag up">✓ {describe(a)}</span>)}</div>
            )}
          </div>
        ))}
        {busy && <div className="cm assistant"><span className="blink">thinking…</span></div>}
        <div ref={end} />
      </div>
      <div className="chat-in">
        <input value={text} placeholder="e.g. summarize the satellite section in simple words" autoFocus
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && send(text)} />
        <button className="go" disabled={busy || !text.trim()} onClick={() => send(text)}>SEND</button>
      </div>
    </div>
  )
}

/** Tiny, safe markdown: **bold**, "- " bullets, "Bottom line:" / "Next step:" callouts, paragraphs. */
function inline(t: string) {
  return t.split(/(\*\*[^*]+\*\*)/g).map((p, i) => p.startsWith('**') && p.endsWith('**') ? <b key={i}>{p.slice(2, -2)}</b> : p)
}
function Md({ text }: { text: string }) {
  const blocks: JSX.Element[] = []
  let list: string[] = []
  const flush = () => { if (list.length) { blocks.push(<ul key={blocks.length}>{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>); list = [] } }
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (/^[-•*]\s+/.test(line)) { list.push(line.replace(/^[-•*]\s+/, '')); continue }
    flush()
    if (!line) continue
    const m = line.match(/^\**(Bottom line|Next step|TL;DR)\**:\**\s*(.*)$/i)
    if (m) blocks.push(<div key={blocks.length} className={m[1].toLowerCase().startsWith('next') ? 'md-next' : 'md-bl'}><span>{m[1]}</span>{inline(m[2])}</div>)
    else blocks.push(<p key={blocks.length}>{inline(line)}</p>)
  }
  flush()
  return <div className="md">{blocks}</div>
}

function describe(a: ChatAction): string {
  switch (a.type) {
    case 'track': return `tracking ${a.label ?? a.ref}`
    case 'focus': return `opened ${a.id}`
    case 'run': return 'started analysis'
    case 'view': return `switched to ${a.view}`
  }
}
