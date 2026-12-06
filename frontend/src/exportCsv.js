export default function csv(t, filename = "finx-report.csv") {
  const content=[t.columns,...t.rows].map(row=>row.map(v=>{
    let s=String(v??'')
    if (/^[=+@\t\r-]/.test(s) && !Number.isFinite(Number(s))) s="'"+s
    return '"'+s.replaceAll('"','""')+'"'
  }).join(',')).join('\r\n')
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob(['\ufeff',content],{type:'text/csv;charset=utf-8'}))
  a.download=filename
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
