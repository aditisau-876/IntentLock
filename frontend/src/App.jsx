import React, { useEffect, useMemo, useState } from 'react'
import ReactFlow, { Background, Controls, MiniMap } from 'reactflow'
import 'reactflow/dist/style.css'
import { ShieldCheck, Code2, GitBranch, FileText, Upload, Play, Download, AlertTriangle, CheckCircle2, CircleHelp, Loader2, Plus, RefreshCw } from 'lucide-react'

const API = import.meta.env.VITE_API_URL || 'http://localhost:8000'
async function request(path, options={}) {
  const res = await fetch(API + path, options)
  const data = await res.json().catch(()=>({detail:'Unexpected server response'}))
  if (!res.ok) throw new Error(data.detail || 'Request failed')
  return data
}
function statusClass(s){ return s==='satisfied'?'green':s==='partial'?'yellow':s==='missing'?'red':'gray' }
function App(){
  const [projects,setProjects]=useState([])
  const [project,setProject]=useState(null)
  const [name,setName]=useState('IntentLock Demo')
  const [requirement,setRequirement]=useState('Implement password reset with email verification, expiring tokens, one-time use and hashed password storage.')
  const [criteria,setCriteria]=useState([])
  const [report,setReport]=useState(null)
  const [graph,setGraph]=useState(null)
  const [repo,setRepo]=useState(null)
  const [busy,setBusy]=useState('')
  const [error,setError]=useState('')
  const [notice,setNotice]=useState('')
  const [tab,setTab]=useState('overview')
  const [testFiles,setTestFiles]=useState('tests/test_password_reset.py')
  const [testResult,setTestResult]=useState(null)

  async function refreshProjects(){
    try { const p=await request('/api/projects'); setProjects(p); if(!project && p.length) await selectProject(p[0]) } catch(e){setError(e.message)}
  }
  async function selectProject(p){
    setProject(p); setError(''); setNotice('')
    try {
      const r=await request(`/api/projects/${p.id}/report`); setReport(r)
      const g=await request(`/api/projects/${p.id}/graph`); setGraph(g)
      const ri=await request(`/api/projects/${p.id}/repository`); setRepo(ri)
    } catch(e){setError(e.message)}
  }
  useEffect(()=>{refreshProjects()},[])
  async function run(label,fn){
    setBusy(label);setError('');setNotice('')
    try { await fn() } catch(e){setError(e.message)} finally {setBusy('')}
  }
  async function createProject(){
    await run('Creating project…',async()=>{
      const p=await request('/api/projects',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,description:'Requirement verification workspace'})})
      const all=await request('/api/projects');setProjects(all);await selectProject(p);setNotice('Project created.')
    })
  }
  async function addAndCompile(){
    if(!project) return setError('Create or select a project first.')
    await run('Compiling requirements…',async()=>{
      await request(`/api/projects/${project.id}/requirements`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({description:requirement})})
      const c=await request(`/api/projects/${project.id}/compile`,{method:'POST'})
      setCriteria(c.criteria);setNotice(`Generated ${c.criteria.length} criteria using ${c.compiler} mode.`)
      const r=await request(`/api/projects/${project.id}/report`);setReport(r)
    })
  }
  async function uploadRepo(e){
    const file=e.target.files?.[0]; if(!file||!project)return
    await run('Uploading repository…',async()=>{
      const fd=new FormData();fd.append('file',file)
      const data=await request(`/api/projects/${project.id}/repository`,{method:'POST',body:fd})
      setRepo({uploaded:true,repo_name:data.repo_name});setNotice('Repository uploaded.')
    })
    e.target.value=''
  }
  async function verify(){
    if(!project)return
    await run('Analyzing and verifying…',async()=>{
      const data=await request(`/api/projects/${project.id}/verify`,{method:'POST'})
      setReport(data.report);const g=await request(`/api/projects/${project.id}/graph`);setGraph(g)
      setTab('report');setNotice('Verification completed.')
    })
  }
  async function executeTests(){
    if(!project)return
    await run('Running isolated tests…',async()=>{
      const data=await request(`/api/projects/${project.id}/tests`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({files:testFiles.split(',').map(x=>x.trim()).filter(Boolean)})})
      setTestResult(data);setNotice('Test runner returned: '+data.status)
    })
  }
  const nodes=useMemo(()=>{
    if(!graph?.nodes?.length)return []
    const criteriaNodes=graph.nodes.filter(n=>n.type==='criterion')
    const evidenceNodes=graph.nodes.filter(n=>n.type==='evidence')
    return [...criteriaNodes.map((n,i)=>({...n,position:{x:40,y:40+i*125},style:{background:'#172235',color:'#e8eef9',border:'1px solid #456080',borderRadius:12,padding:12,width:250}})),
      ...evidenceNodes.map((n,i)=>({...n,position:{x:430,y:30+i*90},style:{background:'#102d2b',color:'#c8fff0',border:'1px solid #277a69',borderRadius:10,padding:10,width:250}}))]
  },[graph])
  const edges=useMemo(()=>graph?.edges?.map((e,i)=>({...e,id:'e'+i,animated:true,style:{stroke:'#5ed6b1'}}))||[],[graph])
  function exportReport(){
    if(!report)return
    const blob=new Blob([JSON.stringify(report,null,2)],{type:'application/json'})
    const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='intentlock-report.json';a.click();URL.revokeObjectURL(url)
  }
  const summary=report?.summary||{total:0,satisfied:0,partial:0,missing:0,unverified:0,coverage_score:0}
  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-icon"><ShieldCheck size={23}/></div><div><b>IntentLock</b><small>VERIFY THE INTENT</small></div></div>
      <div className="side-label">WORKSPACE</div>
      <button className="nav active"><Code2 size={17}/> Overview</button>
      <button className="nav" onClick={()=>setTab('requirements')}><FileText size={17}/> Requirements</button>
      <button className="nav" onClick={()=>setTab('graph')}><GitBranch size={17}/> Traceability graph</button>
      <button className="nav" onClick={()=>setTab('report')}><ShieldCheck size={17}/> Verification report</button>
      <div className="side-label projects-label">PROJECTS</div>
      {projects.map(p=><button key={p.id} className={'project-link '+(project?.id===p.id?'selected':'')} onClick={()=>selectProject(p)}><span className="dot"/>{p.name}</button>)}
      <div className="sidebar-bottom"><span className="online-dot"/> Local workspace <small>v1.0 MVP</small></div>
    </aside>
    <main className="main">
      <header className="topbar"><div><span className="crumb">Developer Tools /</span> <b>{project?.name||'New workspace'}</b></div><div className="top-right"><span className="status-pill"><span className="online-dot"/> API workspace</span><div className="avatar">IL</div></div></header>
      <div className="content">
        <section className="hero"><div><div className="eyebrow">AI DEVELOPMENT ASSURANCE</div><h1>Verify what the agent <em>actually built.</em></h1><p>Turn natural-language intent into traceable, evidence-backed verification.</p></div><div className="hero-mark"><ShieldCheck size={54}/><span>INTENT<br/>LOCKED</span></div></section>
        {error&&<div className="alert error"><AlertTriangle size={17}/>{error}</div>}
        {notice&&<div className="alert success"><CheckCircle2 size={17}/>{notice}</div>}
        <section className="panel project-panel">
          <div className="panel-heading"><div><span className="step">01</span><div><h2>Project workspace</h2><p>Create a workspace for the feature you want to verify.</p></div></div></div>
          <div className="create-row"><input value={name} onChange={e=>setName(e.target.value)} placeholder="Project name"/><button className="primary" onClick={createProject}><Plus size={16}/> New project</button></div>
          {project&&<div className="current-project"><span className="online-dot"/> Active project: <b>{project.name}</b><span className="muted">· {repo?.uploaded?repo.repo_name:'No repository uploaded'}</span></div>}
        </section>
        <div className="section-grid">
          <section className="panel">
            <div className="panel-heading"><div><span className="step">02</span><div><h2>Developer requirement</h2><p>Describe the feature in plain language.</p></div></div></div>
            <textarea value={requirement} onChange={e=>setRequirement(e.target.value)} rows="4"/>
            <button className="primary full" disabled={!project||!!busy} onClick={addAndCompile}><FileText size={16}/> {busy.includes('Compiling')?busy:'Compile acceptance criteria'}</button>
            {!!criteria.length&&<div className="criteria-mini">{criteria.map(c=><div key={c.id} className="criterion-mini"><span className="mini-code">{c.code}</span>{c.text}</div>)}</div>}
          </section>
          <section className="panel">
            <div className="panel-heading"><div><span className="step">03</span><div><h2>Repository evidence</h2><p>Upload a ZIP of the codebase to inspect.</p></div></div></div>
            <label className="upload-zone"><Upload size={25}/><b>Drop repository ZIP here</b><span>or browse files · max 30 MB</span><input type="file" accept=".zip" onChange={uploadRepo}/></label>
            <div className="repo-state"><span className={repo?.uploaded?'online-dot':'offline-dot'}/>{repo?.uploaded?repo.repo_name:'Waiting for repository upload'}</div>
            <button className="secondary full" disabled={!project||!repo?.uploaded||!!busy} onClick={verify}><Play size={16}/> Analyze & verify repository</button>
          </section>
        </div>
        <section className="stats-grid">
          {[['Coverage score',summary.coverage_score+'%','coverage'],['Satisfied',summary.satisfied,'green'],['Partial',summary.partial,'yellow'],['Missing / unverified',summary.missing+summary.unverified,'red']].map(([label,value,color])=><div className="stat-card" key={label}><span>{label}</span><b className={color}>{value}</b><small>{label==='Coverage score'?'Satisfied + weighted partial':'Current verification run'}</small></div>)}
        </section>
        <section className="panel main-panel">
          <div className="tabs">{[['overview','Overview'],['requirements','Criteria'],['graph','Traceability graph'],['report','Final report']].map(([v,l])=><button key={v} className={tab===v?'tab active-tab':'tab'} onClick={()=>setTab(v)}>{l}</button>)}</div>
          {tab==='overview'&&<div className="overview-body"><div><h2>Verification at a glance</h2><p className="muted">IntentLock combines static evidence, test outcomes and semantic matching. A code match alone is not proof of behavior.</p><div className="legend"><span className="green-dot"/> Satisfied <span className="yellow-dot"/> Partial <span className="red-dot"/> Missing <span className="gray-dot"/> Unverified</div></div><div className="ring" style={{'--progress':summary.coverage_score+'%'}}><div><b>{summary.coverage_score}%</b><small>coverage</small></div></div></div>}
          {tab==='requirements'&&<div className="table-wrap"><table><thead><tr><th>ID</th><th>Acceptance criterion</th><th>Priority</th><th>Status</th></tr></thead><tbody>{(report?.criteria||[]).map(c=><tr key={c.id}><td className="mini-code">{c.code}</td><td>{c.text}</td><td>{c.priority}</td><td><span className={'badge '+statusClass(c.status)}>{c.status}</span></td></tr>)}</tbody></table>{!report?.criteria?.length&&<p className="empty">Compile a requirement to see acceptance criteria here.</p>}</div>}
          {tab==='graph'&&<div className="graph-wrap">{nodes.length?<ReactFlow nodes={nodes} edges={edges} fitView><Background color="#334155"/><Controls/><MiniMap/></ReactFlow>:<p className="empty">Upload a repository and run verification to generate the graph.</p>}</div>}
          {tab==='report'&&<div className="report-area"><div className="report-head"><div><h2>Verification report</h2><p className="muted">Evidence-backed assessment for {project?.name||'your project'}.</p></div><button className="secondary" onClick={exportReport} disabled={!report}><Download size={15}/> Export JSON</button></div>{(report?.criteria||[]).map(c=><article className="report-item" key={c.id}><div className="report-title"><b>{c.code} · {c.text}</b><span className={'badge '+statusClass(c.status)}>{c.status}</span></div><div className="evidence-list">{c.evidence.map((e,i)=><div key={i}><Code2 size={14}/><span>{e.file_path}:{e.line_start}–{e.line_end}</span><small>{e.explanation}</small></div>)}</div>{!c.evidence.length&&<p className="muted small">No source evidence linked. This is unverified, not proof of absence.</p>}</article>)}</div>}
        </section>
        <section className="panel test-panel"><div className="panel-heading"><div><span className="step">04</span><div><h2>Isolated test execution</h2><p>Run selected pytest files in a network-disabled Docker container.</p></div></div></div><div className="test-row"><input value={testFiles} onChange={e=>setTestFiles(e.target.value)} placeholder="tests/test_feature.py"/><button className="secondary" disabled={!project||!repo?.uploaded||!!busy} onClick={executeTests}><Play size={15}/> Run selected tests</button></div>{testResult&&<pre className="test-output">{JSON.stringify(testResult,null,2)}</pre>}</section>
        <footer>IntentLock · Evidence over assumptions · Hackathon MVP</footer>
      </div>
    </main>
    {busy&&<div className="busy"><Loader2 className="spin"/>{busy}</div>}
  </div>
}
export default App
