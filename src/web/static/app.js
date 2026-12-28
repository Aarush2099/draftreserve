const $=id=>document.getElementById(id)
const e=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const short=r=>({JUNGLE:'JNG',SUPPORT:'SUP'}[r]||r)
const signed=n=>n>0?'+'+n:String(n)
const level=n=>!n?'Exhausted':n<=2?'Critical':n===3?'Warning':'Clear'
let scenario,bans,active,custom,comparison,tab='ours',version=0,requestId=0
let game=5, opponent=false, attack=null, simulationId=0
const retries=new Map()
async function resilient(url,options){
 const key=Symbol()
 function status(){
  const banner=$('wake')
  banner.hidden=!retries.size
  banner.textContent=retries.size?'ENGINE WAKING (RENDER FREE COLD START) — RETRY '+Math.max(...retries.values())+'/3':''
 }
 try{
  for(let attempt=0;;attempt++){
   const response=await fetch(url,options)
   if(![502,503,504].includes(response.status)||attempt===3){
    if(!response.ok&&response.status>=500)throw Error('Engine unavailable (HTTP '+response.status+'). Please retry.')
    return response
   }
   retries.set(key,attempt+1)
   status()
   await new Promise(resolve=>setTimeout(resolve,[1500,3000,6000][attempt]))
  }
 }finally{retries.delete(key);status()}
}
function resetProjection(){
 game=5
 opponent=false
 attack=null
 simulationId++
}
function inspectGraph(){
 if(!comparison)return
 const original=comparison.branches.find(x=>x.branch_id===active)
 if(!original)return
 const row=attack||original
 const points=[...comparison.history,row.decision]
 const projection={
  game:5,locked:row.decision.locked,
  ours:{remaining_by_role:row.our_remaining_by_role,reserve_score:row.our_reserve_score,sample_assignment:row.sample_composition},
  opponent:{remaining_by_role:row.opp_remaining_by_role,reserve_score:row.opp_reserve_score,sample_assignment:row.opp_sample_composition}
 }
 points.push(projection)
 const point=points.find(s=>s.game===game)||projection
 const focus=opponent?point.opponent:point.ours
 const score=focus.reserve_score
 $('oursGraph').setAttribute('aria-pressed',!opponent)
 $('oppGraph').setAttribute('aria-pressed',opponent)
 $('undo').hidden=!attack
 $('scrub').replaceChildren()
 for(let n=1;n<=5;n++){
  const step=points.find(s=>s.game===n)
  const btn=document.createElement('button')
  btn.disabled=!step
  btn.textContent='G'+n+(n===5?' / Projected':!step?' / Omitted':n===comparison.decision_game?' / Active':'')
  btn.setAttribute('aria-pressed',n===game)
  if(step)btn.title=step.locked.length+' locked · Our '+step.ours.reserve_score+' / Opp '+step.opponent.reserve_score
  btn.onclick=()=>{game=n;inspectGraph()}
  $('scrub').append(btn)
 }
 const high=Math.max(...points.flatMap(p=>[p.ours.reserve_score,p.opponent.reserve_score]),1)
 const lines=['opponent','ours'].map((team,i)=>{
  const color=i?'#38bdf8':'#94a3b8'
  const series=points.map(p=>[8+(p.game-1)*49,37-32*p[team].reserve_score/high])
  return `<path d="${series.map(([x,y],j)=>(!j||points[j].game-points[j-1].game>1?'M':'L')+x+' '+y).join(' ')}" stroke="${color}" fill="none" stroke-width="2"/>`+series.map(([x,y],j)=>`<circle cx="${x}" cy="${y}" r="${points[j].game===game?4:2.5}" fill="${color}"><title>G${points[j].game} ${team} · ${points[j][team].reserve_score}</title></circle>`).join('')
 })
 $('decay').innerHTML=lines.join('')
 $('numbers').innerHTML=`<span class="good">OUR ${point.ours.reserve_score}</span> / OPP ${point.opponent.reserve_score} · ${point.locked.length} LOCKED`
 $('decision').textContent='G'+game+(game===5?' / Projected':' / After picks')
 const label=score?(game===5?'G5 FEASIBLE':'FEASIBLE'):'0 LEGAL MATCHINGS — '+(opponent?'OPPONENT STRANDED IN GAME 5':'GAME 5 STRANDED')
 $('stat').innerHTML=`<div><small>${opponent?'Opponent':'Our'} matchings</small><br><strong>${attack&&opponent&&game===5?original.opp_reserve_score+' → ':''}${score}</strong></div><b class="${score?'good':'bad'}">${label}</b><div><small>Our Δ</small><br>${signed(point.ours.reserve_score-point.opponent.reserve_score)}</div>`
 const banned=new Set(game===5?(opponent?row.game5_our_bans_effective:row.game5_opp_bans_effective):[])
 graph({our_remaining_by_role:focus.remaining_by_role,sample_composition:focus.sample_assignment},new Set(point.locked),banned)
}
$('oursGraph').onclick=()=>{opponent=false;inspectGraph()}
$('oppGraph').onclick=()=>{opponent=true;inspectGraph()}
$('undo').onclick=()=>{resetProjection();$('sim')?.replaceChildren();inspectGraph()}
function error(message=''){
 $('error').hidden=!message
 $('error').textContent=message
}
function payload(){
 return {scenario_id:scenario.series_id,opp_bans:[...bans],branch_id:active,...(custom?{custom_branch:custom}:{})}
}
async function post(route,data=payload()){
 const res=await resilient('/api/'+route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
 const body=await res.json()
 if(!res.ok)throw Error(body.error)
 return body
}
function init(s){
 scenario=s
 active='Branch A'
 custom=null
 bans=new Set(s.default_opp_bans)
 $('locks').textContent=s.consumed_count+' / 50 LOCKED ▾'
 $('timeline').innerHTML=s.completed_games.map(g=>'<div>G'+g.game_number+' / '+e(g.picks.join(' · '))+'</div>').join('')
 $('builder').open=false
 $('builder').hidden=!Object.keys(s.custom_options).length
 drawPicks()
 refresh()
}
function drawPicks(){
 const picks=custom||scenario.candidate_branches[0].our_picks
 $('picks').innerHTML=Object.entries(scenario.custom_options).map(([r,pool],i)=>
  `<label><small>${short(r)}</small><select>${pool.filter(c=>c===picks[i]||!picks.includes(c)).map(c=>`<option ${c===picks[i]?'selected':''}>${e(c)}</option>`).join('')}</select></label>`).join('')
}
$('builder').ontoggle=()=>{
 if($('builder').open&&!custom){
  custom=[...scenario.candidate_branches[0].our_picks]
  active='Custom'
  refresh()
 }
}
$('picks').onchange=()=>{
 custom=Array.from($('picks').children,l=>l.querySelector('select').value)
 active='Custom'
 drawPicks()
 refresh()
}
async function refresh(){
 resetProjection()
 const current=++version
 requestId++
 error()
 try{
  const result=await post('compare')
  if(current!==version)return
  comparison=result
  render()
 }catch(err){if(current===version)error(err.message)}
}
function toggle(c){
 if(bans.has(c))bans.delete(c)
 else if(bans.size>=5)return error('Five opponent bans selected. Remove one before adding another.')
 else bans.add(c)
 refresh()
}
function render(){
 resetProjection()
 const b=comparison.branches.find(x=>x.branch_id===active)
 $('branches').innerHTML=comparison.branches.map(x=>`<button aria-pressed="${active===x.branch_id}"><div><b>#${x.rank} / ${e(x.branch_id)}</b><small>${x.game5_feasible?x.rank===1?'Recommended':'Feasible':'Stranded'}</small></div><span><small>Res</small>${x.our_reserve_score}</span><span><small>Delta</small>${signed(x.reserve_delta)}</span></button>`).join('')
 Array.from($('branches').children).forEach((el,i)=>el.onclick=()=>{active=comparison.branches[i].branch_id;render()})
 $('bans').innerHTML=scenario.available_ban_targets.map(c=>`<button aria-pressed="${bans.has(c)}">${e(c)}</button>`).join('')
 for(const el of $('bans').children)el.onclick=()=>toggle(el.textContent)
 $('notice').textContent=b.redundant_bans_ignored.length?'Redundant bans ignored · '+b.redundant_bans_ignored.join(', '):''
 $('count').textContent=b.game5_opp_bans_effective.length+' effective'
 $('branch').textContent=active+' / '+b.label
 inspectGraph()
 panel(b)
}
function graph(b,blocked,bans){
 const interactive=!opponent&&game===5
 const roles=Object.keys(b.our_remaining_by_role)
 const roster=opponent?scenario.opp_role_pools:scenario.role_pools
 const pools=roles.map(r=>roster[r].filter(c=>!blocked.has(c)))
 const names=[...new Set(pools.flat())]
 const h=Math.max(480,24*names.length)
 const ry=i=>(i+.5)*h/5,cy=j=>(j+.5)*h/names.length
 const depth=i=>b.our_remaining_by_role[roles[i]].length
 const edges=[],nodes=[]
 roles.forEach((r,i)=>{
  const y=ry(i),d=depth(i)
  nodes.push(`<g class="node ${d?'':'off'}" tabindex="0" data-role="${i}" transform="translate(4 ${y})"><rect width="110" y="-26" height="52"/><text x="10" y="-4" font-size="16">${short(r)} / ${d}</text><text x="10" y="15" fill="${d<=2?'#ff7777':d===3?'#fbbf24':'#94a3b8'}">${level(d).toUpperCase()}</text></g>`)
  pools[i].forEach(c=>{
   const j=names.indexOf(c)
   const kind=bans.has(c)?'cut':b.sample_composition[r]?.champion===c?'route':''
   edges.push(`<path data-i="${i}" data-j="${j}" class="edge ${kind}" d="M114 ${y} C218 ${y} 235 ${cy(j)} 344 ${cy(j)}"/>`)
  })
 })
 names.forEach((c,j)=>{
  const flex=pools.filter(p=>p.includes(c)).length>1
  const chosen=Object.values(b.sample_composition).some(s=>s.champion===c)
  nodes.push(`<g role="${interactive?'button':'img'}" aria-label="${interactive?'Toggle '+e(c)+' ban':e(c)}" aria-pressed="${bans.has(c)}" tabindex="0" data-champ="${j}" class="node ${flex?'flex':''} ${chosen?'chosen':''} ${bans.has(c)?'off':''}" transform="translate(344 ${cy(j)})"><rect width="162" height="21" y="-10.5"/><text x="8" y="4">${bans.has(c)?'× ':flex?'◆ ':''}${e(c)}${flex?' / FLEX':''}</text></g>`)
 })
 $('chart').innerHTML=`<svg viewBox="0 0 510 ${h}" aria-label="Role and champion matching graph">${edges.join('')+nodes.join('')}</svg>`
 function reset(){
  $('readout').textContent=interactive?'Hover a role for depth. Select a champion to toggle its ban.':opponent?'Opponent pools · Crimson paths show assumed bans.':'Post-game pools · Select G5 to test bans.'
  $('chart').querySelectorAll('.dim').forEach(p=>p.classList.remove('dim'))
 }
 reset()
 for(const node of $('chart').querySelectorAll('.node')){
  const {role,champ}=node.dataset
  node.onfocus=node.onmouseenter=()=>{
   for(const p of $('chart').querySelectorAll('path'))p.classList.toggle('dim',role!==undefined?p.dataset.i!==role:p.dataset.j!==champ)
   $('readout').textContent=roles.map((r,i)=>String(i)===role||pools[i].includes(names[champ])?short(r)+' · Depth '+depth(i)+' / '+level(depth(i)):'').filter(Boolean).join('    ')
  }
  node.onblur=node.onmouseleave=reset
  if(interactive&&champ!==undefined){
   node.onclick=()=>toggle(names[champ])
   node.onkeydown=ev=>{if(['Enter',' '].includes(ev.key)){ev.preventDefault();node.onclick()}}
  }
 }
}
function panel(b){
 const id=++requestId
 for(const btn of document.querySelectorAll('[data-tab]'))btn.setAttribute('aria-pressed',btn.dataset.tab===tab)
 if(tab==='counter'){counter(b,id);return}
 if(tab==='eval'){
  $('details').innerHTML=`<h3>Chronological evaluation</h3><p>728 series · 287 held-out games (G2–5). Only earlier history informed each prediction.</p>
  <p>Legal moves 100.00% vs 62.23% greedy. Median 1.23 ms for this evaluation.</p>
  <p>Recall@5 13.62% vs 13.28% global. Strict comfort feasibility 98.72% vs 99.09%. Spending familiar picks can narrow later options. No win probability is inferred.</p>
  <h3>Engineering record</h3><p>PyCharm 2026.3.2 · 24/24 native. JetBrains AI Assistant identified a missing distinct-witness assertion.</p>
  <a href="https://github.com/Aarush2099/pinch/blob/main/docs/JETBRAINS_WORKFLOW.md">Workflow ↗</a> · <a href="https://github.com/Aarush2099/pinch/blob/main/docs/chronological_eval_report.md">Evaluation ↗</a>`
  return
 }
 $('details').innerHTML=`<h3>Remaining comfort pools</h3>${Object.entries(b.our_remaining_by_role).map(([r,p])=>`<div class="metric"><b>${short(r)} · ${p.length}</b><span>${e(p.join(', ')||'Exhausted')}</span></div>`).join('')}
 <h3>Pressure points</h3>${b.bottleneck_alerts.map(a=>`<div class="${a.severity==='CRITICAL'?'bad':'warning'}">${a.severity} / ${short(a.role)} · depth ${a.reserve_depth}</div>`).join('')||'All roles clear'}
 <h3>Assignment witness</h3>${Object.entries(b.sample_composition).map(([r,s])=>`<div class="metric"><small>${short(r)}</small>${e(s.champion)}</div>`).join('')||'No five distinct champions available.'}`
}
async function counter(b,id){
 const out=$('details')
 out.textContent='Searching legal Game 5 bans…'
 try{
  const result=await post('counter-pinch')
  if(id!==requestId)return
  out.innerHTML=`<h3>Game 5 / in-game bans</h3><p>Already planned · ${e(result.fixed_bans.join(', '))}</p><small>Solver ${result.elapsed_ms} ms · ${result.minimum_collapse===null?'No collapse in budget':result.minimum_collapse===0?'Already exhausted':'Minimum '+result.minimum_collapse+' more to collapse'}</small><div id="sizes"></div><div id="packages"></div><p id="sim" role="status"></p>`
  for(const [name,list] of [['Top 3',result.packages],...Object.entries(result.by_size).map(([n,l])=>[n+' ban',l])]){
   const button=document.createElement('button')
   button.textContent=name
   $('sizes').append(button)
   button.onclick=()=>{
    for(const x of $('sizes').children)x.setAttribute('aria-pressed',x===button)
    if(attack){resetProjection();inspectGraph()}
    $('sim').textContent=''
    $('packages').innerHTML=list.map(p=>`<h3>${e(p.bans.join(' + '))}</h3><div>${p.before} → ${p.after} · ${p.after?'Feasible':'COLLAPSE'} / ${Object.entries(p.targeted_depth).map(([r,d])=>short(r)+' '+d).join(', ')}</div><button>Simulate this attack</button>`).join('')
    $('packages').querySelectorAll('button').forEach((btn,i)=>btn.onclick=async()=>{
     try{
      const serial=++simulationId
      const sim=await post('compare',{...payload(),our_g5_bans:[...result.fixed_bans,...list[i].bans]})
      const row=sim.branches.find(x=>x.branch_id===b.branch_id)
      if(id!==requestId||!btn.isConnected||serial!==simulationId)return
      attack=row
      opponent=true
      game=5
      inspectGraph()
      $('sim').textContent='Preview · '+row.opp_reserve_score+' opposing matchings / Δ '+signed(row.reserve_delta)+' · '+(row.opp_game5_feasible?'Feasible':'COLLAPSE')
     }catch(err){error(err.message)}
    })
   }
  }
  $('sizes').firstChild.click()
 }catch(err){if(id===requestId)out.textContent=err.message}
}
for(const btn of document.querySelectorAll('[data-tab]'))btn.onclick=()=>{tab=btn.dataset.tab;render()}
$('reset').onclick=()=>{bans=new Set(scenario.default_opp_bans);refresh()}
$('clear').onclick=()=>{bans.clear();refresh()}
$('locks').onclick=()=>$('timeline').hidden=!$('timeline').hidden
document.onkeydown=ev=>{
 if(!comparison||ev.target.matches('select,input')||document.querySelector('dialog').open||ev.ctrlKey||ev.altKey||ev.metaKey)return
 if(ev.key.toLowerCase()==='o'){opponent=!opponent;inspectGraph();return}
 if(ev.key.toLowerCase()==='c'){$('details').closest('aside').querySelector('[data-tab=counter]').click();return}
 const id=['Branch A','Branch B','Branch C','Custom'][Number(ev.key)-1]
 if(id==='Custom'&&!custom&&!$('builder').hidden)$('builder').open=true
 else if(comparison.branches.some(b=>b.branch_id===id)){active=id;render()}
}
$('close').onclick=()=>document.querySelector('dialog').close()
for(const type of ['md','json','preview'])$(type).onclick=async()=>{
 try{
  const rev=version,card=await post('coach-card')
  if(rev!==version)return
  if(type==='preview'){
   $('card').textContent=card.markdown
   document.querySelector('dialog').showModal()
   return
  }
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([type==='md'?card.markdown:JSON.stringify(card.json,null,2)],{type:'text/plain'}))
  a.download='pinch-coach-card-'+scenario.series_id+'.'+type
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
 }catch(err){error(err.message)}
}
resilient('/api/scenarios').then(r=>r.json()).then(data=>{
 if(data.mode!=='synthetic_only'||data.proprietary_data_loaded!==false)throw Error('Expected synthetic scenarios')
 const select=$('scenarioSelect')
 data.scenarios.forEach((s,i)=>select.add(new Option(s.event,i)))
 select.onchange=()=>init(data.scenarios[select.value])
 init(data.scenarios[0])
}).catch(err=>error(err.message))
