import csv from './exportCsv'
import { useState, useRef, useEffect } from 'react'
import { api } from './api'

const money = new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'})
const prompts = [['Performance','All months data'],['Comparisons','Compare expenses with the previous month'],['Spending',"What are Engineering’s biggest expense categories?"]]

function Answer({r}) {
  const totals=r.findings?.find(f=>f.revenue_inr!=null)
  return <><small>{r.provider_outcome==='partial'?'Verified results · provider interrupted':r.response_mode==='groq'?'Groq · '+r.model:r.provider_outcome==='fallback'?'Local fallback':'Local Analyst'}</small>
    {(r.response||r.answer||'').split(/\n+/).map((line,i)=>/^#+ /.test(line)?<h3 key={i}>{line.replace(/^#+ /,'')}</h3>:<p key={i}>{line.split(/(\*\*.*?\*\*)/).map((s,j)=>s.startsWith('**')?<strong key={j}>{s.slice(2,-2)}</strong>:s)}</p>)}
    {totals && <div className="analyst-kpis">{[['Revenue',totals.revenue_inr],['Expenses',totals.expenses_inr],['Net surplus',totals.surplus_inr]].map(([k,v])=><div key={k}><small>{k}</small><strong>{money.format(v)}</strong></div>)}</div>}
    {r.charts?.filter(c=>c.labels.length>1).map(c=>{
      const values=c.series.flatMap(s=>s.values), low=Math.min(0,...values), high=Math.max(0,...values)
      const colors=['#4f46e5','#0d9488','#8b5cf6']
      return <figure key={c.title}><figcaption>{c.title} · INR</figcaption><svg viewBox="0 0 540 130" role="img" aria-label={c.title}>{c.series.map((s,i)=><polyline key={s.name} stroke={colors[i%3]} fill="none" strokeWidth="2.5" points={s.values.map((v,j)=>(5+j*530/(c.labels.length-1))+','+(123-(v-low)*116/(high-low||1))).join(' ')}/>)}</svg><small>{c.labels[0]} — {c.labels.at(-1)}</small><div>{c.series.map((s,i)=><span key={s.name} style={{color:colors[i%3],marginRight:12}}>{s.name}</span>)}</div></figure>
    })}
    {r.tables?.map((t,i)=>{
      const label=t.columns.findIndex(k=>['Category','Department','Scope'].includes(k)), val=t.columns.findIndex(k=>['Expenses (INR)','Actual expense (INR)'].includes(k))
      return <div key={i}>{label>=0 && val>=0 && t.rows.length>0 && t.rows.length<=24 && <figure><figcaption>{t.title}</figcaption>{t.rows.map((row,j)=><div key={j} className="analyst-bar"><span>{row[label]}</span><meter min={0} max={Math.max(1,...t.rows.map(x=>Number(x[val])))} value={row[val]}/><small>{money.format(row[val])}</small></div>)}</figure>}
        <div className="fx-table-wrap"><table className="fx-table"><caption>{t.title} <button onClick={()=>csv(t)}>Export CSV</button></caption><thead><tr>{t.columns.map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>{t.rows.map((row,j)=><tr key={j}>{row.map((v,k)=><td key={k}>{v==null?'—':t.columns[k].endsWith('(INR)')?money.format(v):v}</td>)}</tr>)}</tbody></table></div></div>
    })}
    {r.findings?.some(f=>f!==totals)&&<><h3>Findings</h3><ul>{r.findings.filter(f=>f!==totals).map((f,i)=><li key={i}>{Object.values(f).join(' · ')}</li>)}</ul></>}
    {r.recommendations?.length>0&&<><h3>Recommendations</h3><ul>{r.recommendations.map(s=><li key={s}>{s}</li>)}</ul></>}
  </>
}
export default function AnalystConversation({month,workspace}) {
  const [turns,setTurns]=useState([]),[archive,setArchive]=useState([]),[message,setMessage]=useState(''),[busy,setBusy]=useState(false),[notice,setNotice]=useState('')
  const bottom=useRef(null)
  useEffect(()=>{if(turns.length)bottom.current?.scrollIntoView({block:'nearest'})},[turns,busy])
  async function send(question, independent=false, retry=false) {
    if(busy||!question.trim())return
    const previous=retry?turns.slice(0,-1):turns
    const history=independent?[]:previous.filter(t=>t.result).slice(-6).map(t=>t.question.slice(0,1000))
    const turn={question,independent}
    setTurns([...previous,turn]);setMessage('');setBusy(true);setNotice('')
    try {
      turn.result=workspace?await api.companyAnalyst(workspace,{month,message:question,history}):await api.chat(question,'demo',month,undefined,{conversational:true,history})
    } catch(e){turn.error=e.message}
    finally {setTurns([...previous,{...turn}]);setBusy(false)}
  }
  function switchChat(index) {
    const next=index==null?[]:archive[index]
    setArchive([...archive.filter((_,i)=>i!==index),...(turns.length?[turns]:[])])
    setTurns(next);setMessage('');setNotice('')
  }
  return <section className="fx-panel analyst-workspace"><h2>FinX Analyst</h2><header className="analyst-tools"><span>{workspace?'Company ledger':'Synthetic demo ledger'} · {month}</span><button disabled={busy||!turns.length} onClick={()=>switchChat(null)}>New conversation</button>{archive.length>0&&<select aria-label="Conversation history" value="" disabled={busy} onChange={e=>switchChat(Number(e.target.value))}><option value="">Conversation history</option>{archive.map((a,i)=><option key={i} value={i}>{a[0].question}</option>)}</select>}</header>
  {!turns.length&&<div className="analyst-welcome"><h2>What would you like to explore?</h2><p>Review performance, compare reporting periods, investigate spending or forecast expenses.</p><div className="analyst-prompts">{prompts.map(([label,q])=><button key={label} onClick={()=>send(q,true)}><small>{label}</small>{q} ↗</button>)}</div></div>}
  <div className="fx-chat">{turns.map((t,i)=><article key={i} className="fx-message-stack"><p className="fx-message question">{t.question}</p>{t.result&&<div className="fx-message answer"><Answer r={t.result}/><button onClick={async()=>{try{await navigator.clipboard.writeText([t.result.response,...(t.result.tables||[]).map(x=>[x.title,x.columns.join(' | '),...x.rows.map(row=>row.join(' | '))].join('\n')),...(t.result.recommendations||[])].join('\n'));setNotice('Copied response.')}catch{setNotice('Clipboard unavailable.')}}}>Copy response</button></div>}{t.error&&<p role="alert">{t.error}</p>}{i===turns.length-1&&(t.error||['fallback','partial'].includes(t.result?.provider_outcome))&&<button disabled={busy} onClick={()=>send(t.question,t.independent,true)}>Retry</button>}</article>)}
  {busy&&<p role="status">Analyzing the ledger…</p>}</div>
  {!busy&&turns.at(-1)?.result&&<div className="fx-suggestions">{(turns.at(-1).result.tables?.length?['Compare that with last month','Show that for all months']:prompts.map(p=>p[1])).map(q=><button key={q} onClick={()=>send(q,!q.includes('that'))}>{q}</button>)}</div>}
  <small role="status">{notice}</small><div ref={bottom}/><form className="fx-chat-form" onSubmit={e=>{e.preventDefault();send(message.trim())}}><textarea aria-label="Ask FinX Analyst" rows={2} placeholder="Ask about your finances" maxLength={2000} value={message} onChange={e=>setMessage(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();e.currentTarget.form.requestSubmit()}}}/><button className="fx-primary" disabled={busy||!message.trim()}>Send</button></form></section>
}
