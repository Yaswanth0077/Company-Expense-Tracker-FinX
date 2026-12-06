import { useState } from 'react'
import { api } from './api'
import { EmptyState, ErrorMessage, Loading } from './FinanceApp'

const formatted = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: 2 })

export default function AnalystConversation({ month, workspace }) {
  const [message, setMessage] = useState('')
  const [turns, setTurns] = useState([])
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const prompts = [
    'How much revenue did we record in ' + month + '?',
    'Compare expenses with the previous month.',
    workspace ? 'Budget status' : 'What are Engineering’s biggest expense categories?',
  ]
  async function ask(event) {
    event.preventDefault()
    const question = message.trim()
    if (!question || busy) return
    const shared = !workspace || consent
    const history = shared ? turns.filter((turn) => !workspace || turn.shared).slice(-6).map((turn) => turn.question.slice(0, 1000)) : []
    setTurns((previous) => [...previous, { question }])
    setMessage('')
    setConsent(false)
    setBusy(true)
    setError('')
    try {
      const result = workspace
        ? await api.companyAnalyst(workspace, { month, message: question, history, allow_external: shared })
        : await api.chat(question, 'demo', month, undefined, { conversational: true, history })
      setTurns((previous) => previous.map((item, index) => index === previous.length - 1
        ? { ...item, result, shared: shared && result.response_mode === 'groq' } : item))
    } catch (caught) { setError(caught.message) }
    finally { setBusy(false) }
  }
  return <section className="fx-panel">
    <div className="fx-panel-head"><div><h2>FinX Analyst</h2>
      <p>{workspace ? 'Read-only answers from your authorized company ledger.' : 'Use fictional details only. Demo questions and synthetic results may be sent to Groq.'}</p></div></div>
    <div className="fx-chat" aria-live="polite">
      {!turns.length && <EmptyState title="Ask about your finances" text="Ask a question, compare periods, or follow up on an answer." />}
      {turns.map(({ question, result }, index) => <div className="fx-message-stack" key={index}>
        <p className="fx-message question">{question}</p>
        {result && <div className="fx-message answer">
          <span className="fx-pill teal">{result.response_mode === 'groq' ? 'Groq · ' + result.model : 'Local fallback'}</span>
          {['rate_limited', 'timeout', 'busy', 'provider_error'].includes(result.provider_status) && <p>Groq is temporarily unavailable.</p>}
          <p>{result.response || result.answer}</p>
          {(result.tables || []).map((table, tableIndex) => table.rows.length > 0 &&
            <div className="fx-table-wrap" key={tableIndex}><table className="fx-table">
              <caption>{table.title}</caption>
              <thead><tr>{table.columns.map((label) => <th scope="col" key={label}>{label}</th>)}</tr></thead>
              <tbody>{table.rows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell, column) =>
                <td key={column}>{cell == null ? '—' : table.columns[column].endsWith('(INR)') ? formatted.format(cell) : cell}</td>)}</tr>)}</tbody>
            </table></div>
          )}
        </div>}
      </div>)}
      {busy && <Loading>Analyzing the ledger…</Loading>}
    </div>
    <div className="fx-suggestions">{prompts.map((prompt) => <button key={prompt} type="button" onClick={() => setMessage(prompt)}>{prompt}</button>)}</div>
    <ErrorMessage>{error}</ErrorMessage>
    {workspace && <label><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
      Allow Groq for this question, previously shared questions and authorized financial aggregates if your company has enabled it.</label>}
    <form className="fx-chat-form" onSubmit={ask}>
      <input aria-label="Ask FinX Analyst" placeholder="Ask about your finances" maxLength={2000} value={message} onChange={(event) => setMessage(event.target.value)} />
      <button className="fx-primary" disabled={busy || !message.trim()}>Ask Analyst</button>
    </form>
  </section>
}
