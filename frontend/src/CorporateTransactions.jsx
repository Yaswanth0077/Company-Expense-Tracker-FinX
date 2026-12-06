import CsvImport from './CsvImport'
import exportCsv from './exportCsv'
import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { EmptyState, ErrorMessage, Loading } from './FinanceApp'
import { useFinxRequest } from './useFinxRequest'

const EMPTY = { type: 'expense', category: '', description: '', amount: '', transaction_date: '', department: '' }
const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 })

export default function CorporateTransactions({ month, departments, categories, selectMonth, workspace, onChange, refreshKey, anomalyRows }) {
  const [revision, setRevision] = useState(0)
  const result = useFinxRequest(workspace ? api.companyTransactions : api.demoTransactions, month, workspace, revision, refreshKey)
  const [edit, setEdit] = useState(null)
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(null)
  const source = result.data?.transactions || []
  const rows = source
  const [filters, setFilters] = useState({})
  const [review, setReview] = useState(null)
  async function loadFlags() {
    const department=filters.department
    setBusy(true);setError('')
    try {
      const data=await api.anomalies(department,month,100)
      setReview({month,department,rows:data.transactions})
    } catch(e){setError(e.message)} finally {setBusy(false)}
  }
  const flagged = anomalyRows || (review?.month===month && review.department===filters.department ? review.rows : []) || []
  const scores = new Map(flagged.map(r=>[r.transaction_id || r.id,r.anomaly_score]))
  const [sort, setSort] = useState('newest')
  const [mode, setMode] = useState('manual')
  const [quick, setQuick] = useState('')
  const [useGroq, setUseGroq] = useState(true)
  const dialog = useRef(null)
  const open = Boolean(edit)
  useEffect(() => { if (open) dialog.current?.showModal() }, [open])
  const departmentNames = departments.map(d => d.name || d)
  const categoryNames = [...new Set([...(categories?.[edit?.type] || []), ...rows.filter(r=>r.type===edit?.type).map(r=>r.category), ...(edit?.category?[edit.category]:[])])].sort()
  const filtered = rows.filter(row => {
    const date = row.transaction_date.slice(0,10)
    return [row.description,row.category,row.department,row.type].some(v=>String(v??'').toLowerCase().includes(search.toLowerCase())) &&
      (!filters.start || date>=filters.start) && (!filters.end || date<=filters.end) &&
      (!filters.department || row.department===filters.department) && (!filters.category || row.category===filters.category) &&
      (!filters.type || row.type===filters.type) && (!filters.min || Number(row.amount)>=Number(filters.min)) &&
      (!filters.max || Number(row.amount)<=Number(filters.max))
  }).sort((a,b)=>sort==='largest'?Number(b.amount)-Number(a.amount):sort==='smallest'?Number(a.amount)-Number(b.amount):
    (sort==='oldest'?1:-1)*a.transaction_date.localeCompare(b.transaction_date))
  const posted = filtered.filter(r=>!r.transaction_status || r.transaction_status==='posted')
  const total = type => posted.filter(r=>r.type===type).reduce((n,r)=>n+Math.round(Number(r.amount)*100),0)/100
  const revenue=total('income'), expenses=total('expense')
  function filter(key,value){setFilters(f=>({...f,[key]:value}));setPage(0)}
  function fingerprint(row) {
    return JSON.stringify([row.transaction_date.slice(0,10),row.type,Number(row.amount),row.category,row.department,row.description,row.vendor].map(v=>String(v??'').trim().toLowerCase()))
  }
  const duplicate = edit && rows.some(row=>row.id!==edit.id && fingerprint(row)===fingerprint(edit))
  async function extract() {
    setBusy(true);setError('')
    try {
      const response=await api.transactionDraft(workspace,{text:quick,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone,use_groq:!workspace && useGroq})
      const fields=response.fields
      setEdit({...EMPTY,type:'',...fields,department_id:departments.find(d=>d.name===fields.department)?.id || ''})
      setMode('manual')
      setMessage((response.provider==='groq'?'Groq draft':'Local draft')+' · '+(response.missing.length?'Please supply '+response.missing.join(', ')+'.':'Review all fields before saving.'))
    } catch(e){setError(e.message)} finally {setBusy(false)}
  }
  async function previewDemo(content) {
    const preview=await api.demoImportPreview(content)
    const months=[...new Set(preview.rows.filter(r=>r.status==='ready').map(r=>r.transaction_date.slice(0,7)))]
    const known=new Set()
    for(const period of months){
      const base=period===month?source:(await api.demoTransactions(period)).transactions
      base.forEach(r=>known.add(fingerprint(r)))
    }
    for(const row of preview.rows){
      if(row.status!=='ready')continue
      if(known.has(fingerprint(row)))row.status='duplicate'
      known.add(fingerprint(row))
    }
    return {...preview,ready:preview.rows.filter(r=>r.status==='ready').length}
  }
  async function confirmDemo(content) {
    return api.demoImportConfirm(content)
  }
  const size = 16
  const currentPage = Math.min(page, Math.max(0, Math.ceil(filtered.length / size) - 1))

  function change(key, value) {
    setEdit((row) => ({ ...row, [key]: value }))
  }

  async function categorize() {
    setError('')
    setMessage('')
    setBusy(true)
    try {
      const prediction = await api.categorize({ type: edit.type, description: edit.description })
      if (!prediction.manual_review) change('category', prediction.corporate_category || prediction.category)
      setMessage(prediction.manual_review ? 'Review the suggested category before saving.' : 'Local model suggestion applied.')
    } catch (caught) { setError(caught.message) }
    finally { setBusy(false) }
  }

  async function save(event) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      if (workspace) {
        const { type, amount, category, description, transaction_date } = edit
        await api.companySave(workspace, edit.id, { type, amount, category, description, transaction_date,
          department_id: edit.department_id || null, vendor: edit.vendor || null })
        setRevision((value) => value + 1)
        onChange?.()
      } else {
        const { type, amount, category, description, transaction_date, department, vendor, transaction_status } = edit
        await api.demoSave(edit.id,{type,amount,category,description,transaction_date:transaction_date.slice(0,10),
          department,vendor:vendor || '',transaction_status:transaction_status || 'posted'})
        setRevision(value=>value+1)
        onChange?.()
      }
      selectMonth?.(edit.transaction_date.slice(0,7))
      setEdit(null)
      setMessage(workspace ? 'Transaction saved.' : 'Demo transaction saved in this workspace.')
    } catch (caught) { setError(caught.message) }
    finally { setBusy(false) }
  }

  async function remove() {
    setBusy(true)
    setError('')
    try {
      if (workspace) {
        await api.companyDelete(workspace, confirm)
        setRevision((value) => value + 1)
        onChange?.()
      } else {
        await api.demoRemove(confirm)
        setRevision(value=>value+1)
        onChange?.()
      }
      setConfirm(null)
    } catch (caught) { setError(caught.message) }
    finally { setBusy(false) }
  }

  return <><section className="fx-panel ledger-panel">
    <div className="fx-panel-head">
      <div><h2>Transaction ledger</h2><p>{workspace ? 'Transactions in your authorized organization.' : 'Synthetic demo. Changes survive reloads in this tab for up to four hours. A server restart clears demo changes.'}</p></div>
      <button className="fx-primary" onClick={() => { setMode("manual"); setQuick(""); setEdit({ ...EMPTY, transaction_date: month + '-01', department: workspace ? '' : departments[0] }); setMessage(''); setError(''); setConfirm(null) }}>＋ Add transaction</button>
    </div>
    <ErrorMessage>{error || result.error}</ErrorMessage>
    {message && <p className="fx-notice" role="status">{message}</p>}
    {edit && <dialog ref={dialog} className="entry-dialog" onCancel={e=>{if(busy)e.preventDefault();else setEdit(null)}}>
      <header><h2>{edit.id?'Edit transaction':'Add transaction'}</h2><button type="button" disabled={busy} onClick={()=>setEdit(null)} aria-label="Close transaction form">×</button></header>
      {!edit.id && <div className="fx-suggestions">{['manual','quick'].map(m=><button type="button" disabled={busy} aria-pressed={mode===m} key={m} onClick={()=>setMode(m)}>{m==='manual'?'Manual':'AI Quick Entry'}</button>)}</div>}
      <ErrorMessage>{error}</ErrorMessage>{message&&<p role="status">{message}</p>}
      {mode==='quick'?<div className="entry-quick"><label className="fx-field">Transaction details<textarea value={quick} onChange={e=>setQuick(e.target.value)} maxLength={500} placeholder="Paid ₹25,000 for AWS hosting for Engineering on November 25, 2026."/></label>
      {!workspace&&<label><input type="checkbox" checked={useGroq} onChange={e=>setUseGroq(e.target.checked)}/> Use Groq for this fictional demo description</label>}
      <button className="fx-primary" disabled={busy||quick.trim().length<3} onClick={extract}>{busy?'Preparing draft…':'Prepare draft'}</button></div>:<form className="fx-form fx-transaction-form" onSubmit={save}>
      <label className="fx-field">Type<select required value={edit.type} onChange={(e) => setEdit({...edit,type:e.target.value,category:''})}><option disabled value="">Choose type</option><option value="expense">Expense</option><option value="income">Income</option></select></label>
      <label className="fx-field">Date<input type="date" required value={edit.transaction_date?.slice(0, 10)} onChange={(e) => change('transaction_date', e.target.value)} /></label>
      <label className="fx-field">Amount (INR)<input type="number" min="0.01" max="9999999999.99" step="0.01" required value={edit.amount} onChange={(e) => change('amount', e.target.value)} /></label>
      {!workspace && <label className="fx-field">Department<select required value={edit.department} onChange={(e) => change('department', e.target.value)}><option value="" disabled>Choose department</option>{departments.map((item) => <option key={item}>{item}</option>)}</select></label>}
      {workspace && <>
        <label className="fx-field">Department<select value={edit.department_id || ''} onChange={(e) => setEdit({...edit,department_id:e.target.value,department:departments.find(d=>d.id===e.target.value)?.name})}><option value="">Unassigned</option>{departments.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label className="fx-field">Vendor<input maxLength={160} value={edit.vendor || ''} onChange={(e) => change('vendor', e.target.value)} /></label>
      </>}
      <label className="fx-field wide">Description<input required maxLength={500} value={edit.description || ''} onChange={(e) => change('description', e.target.value)} /></label>
      <label className="fx-field">Category{!workspace?<select required value={edit.category} onChange={e=>change('category',e.target.value)}><option value="">Choose category</option>{categoryNames.map(c=><option key={c}>{c}</option>)}</select>:<input list="entry-categories" required maxLength={80} value={edit.category} onChange={(e) => change('category', e.target.value)} />}<datalist id="entry-categories">{categoryNames.map(c=><option key={c} value={c}/>)}</datalist></label>
      {duplicate && <p role="alert" className="fx-notice">Potential duplicate: the ledger already contains a matching payment. Confirm only if this is a separate transaction.</p>}<div className="fx-form-actions"><button type="button" className="fx-secondary" disabled={busy || !edit.description?.trim()} onClick={categorize}>Suggest category</button><button className="fx-primary" disabled={busy}>Confirm save</button><button type="button" className="fx-link" onClick={() => setEdit(null)} disabled={busy}>Cancel</button></div>
    </form>}</dialog>}
    {confirm && <div className="fx-notice" role="alert">Remove this transaction? <button className="fx-secondary" onClick={remove} disabled={busy}>Remove</button> <button className="fx-link" onClick={() => setConfirm(null)}>Cancel</button></div>}
    {result.loading ? <Loading>Loading transactions…</Loading> : !result.error && <>
      <div className="ledger-kpis">{[['Revenue',money.format(revenue)],['Expenses',money.format(expenses)],['Net surplus',money.format(revenue-expenses)],['Transactions',filtered.length]].map(([label,value])=><div key={label}><small>{label}</small><strong>{value}</strong></div>)}</div>
      <div className="ledger-filters"><label className="fx-field fx-search">Search transactions<input type="search" placeholder="Description, department or category" value={search} onChange={(e) => { setSearch(e.target.value); setPage(0) }} /></label>
      {[['type',['income','expense']],['department',departmentNames],['category',[...new Set(rows.map(r=>r.category))].sort()]].map(([key,options])=><label key={key} className="fx-field">{key}<select value={filters[key]||''} onChange={e=>filter(key,e.target.value)}><option value="">All</option>{options.map(v=><option key={v}>{v}</option>)}</select></label>)}
      {[['start','From','date'],['end','Through','date'],['min','Minimum INR','number'],['max','Maximum INR','number']].map(([key,label,type])=><label className="fx-field" key={key}>{label}<input type={type} value={filters[key]||''} onChange={e=>filter(key,e.target.value)}/></label>)}
      <label className="fx-field">Sort<select value={sort} onChange={e=>{setSort(e.target.value);setPage(0)}}>{['newest','oldest','largest','smallest'].map(v=><option key={v}>{v}</option>)}</select></label>
      {!workspace && filters.department && <button type="button" disabled={busy} className="fx-secondary" onClick={loadFlags}>Show anomaly flags</button>}
      <button className="fx-secondary" onClick={()=>{setFilters({});setSearch('');setPage(0)}}>Clear filters</button>
      <button className="fx-secondary" onClick={()=>{const columns=['transaction_date','type','amount','category','description','department','vendor'];exportCsv({columns,rows:filtered.map(r=>columns.map(k=>r[k]))},'finx-transactions.csv')}}>Export CSV</button></div>
      {!filtered.length ? <EmptyState title="No matching transactions" text="Change your search or select another month." /> : <>
        <div className="fx-table-wrap"><table className="fx-table"><thead><tr><th>Date</th><th>Description</th><th>Type</th><th>Category</th><th>Department</th><th>Amount</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>{filtered.slice(currentPage * size, (currentPage + 1) * size).map((row) => <tr key={row.id}>
            <td>{row.transaction_date.slice(0,10)}</td><th scope="row">{row.description || '—'}</th><td><span className={'ledger-type '+row.type}>{row.type==='income'?'Revenue':'Expense'}</span></td>
            <td>{row.category}</td><td>{row.department || '—'}</td><td>{money.format(Number(row.amount))}</td><td>{row.transaction_status||'posted'}{scores.has(row.id) && <small>Review score {Number(scores.get(row.id)).toFixed(3)}</small>}</td>
            <td>{workspace && !row.editable ? 'View only' : <><button className="fx-link" onClick={() => { setMode("manual");setError("");setEdit(row); setConfirm(null); setMessage('') }}>Edit</button> <button className="fx-link" onClick={() => { setConfirm(row.id); setEdit(null) }}>Remove</button></>}</td>
          </tr>)}</tbody>
        </table></div>
        <div className="fx-pagination"><span>{currentPage * size + 1}–{Math.min((currentPage + 1) * size, filtered.length)} of {filtered.length}</span><button className="fx-secondary" disabled={!currentPage} onClick={() => setPage(currentPage - 1)}>Previous</button><button className="fx-secondary" disabled={(currentPage + 1) * size >= filtered.length} onClick={() => setPage(currentPage + 1)}>Next</button></div>
      </>}
    </>}
  </section><CsvImport workspace={workspace} refresh={onChange} previewDemo={previewDemo} confirmDemo={confirmDemo}/></>
}
