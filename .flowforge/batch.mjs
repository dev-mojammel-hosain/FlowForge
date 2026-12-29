// Node.js 24 • built-ins only • run from the workspace root
import fs from 'node:fs'
import path from 'node:path'
import { randomBytes, createHash } from 'node:crypto'
import { fileURLToPath } from 'node:url'
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const file = path.join(root, 'FLOWFORGE.md')
const [op, id, note, handoff] = process.argv.slice(2)
const fail = msg => { throw new Error(msg) }
const say = t => process.stdout.write(t + '\n')
const line = s => String(s || '').replace(/[\r\n\t|<>]/g, ' ').replace(/\s+/g,' ').trim().slice(0,360)
const hash = data => createHash('sha256').update(data).digest('hex')
const lock = path.join(root,'.flowforge','controller.lock')
const writing = ['start','done','block','bind'].includes(op)
let handle, temp
try {
  if (writing) handle = fs.openSync(lock,'wx')
  if (fs.lstatSync(file).isSymbolicLink()) fail('Refusing a linked ledger')
  const old = fs.readFileSync(file,'utf8')
  const block = name => {
    const a = '<!-- FF:' + name + ' -->'
    const b = '<!-- END:' + name + ' -->'
    if(old.split(a).length!==2 || old.split(b).length!==2 || old.indexOf(b)<old.indexOf(a)) fail('Bad section '+name)
    return old.split(a)[1].split(b)[0].trim()
  }
  const rows = [...old.matchAll(/^- \[([ x])\] (B\d\d) \| ([A-Z]+) \| ([^|\r\n]+) \| ([^\r\n]*)/gm)]
  if (!rows.length || rows.length!==[...old.matchAll(/^<!-- FF:B\d\d -->/gm)].length) fail('Ledger size mismatch')
  let pending = false
  for (const [i,r] of rows.entries()) {
    if (r[2] !== 'B'+String(i+1).padStart(2,'0') || !['TODO','ACTIVE','BLOCKED','DONE'].includes(r[3])) fail('Invalid row '+r[2])
    if ((r[1]==='x')!==(r[3]==='DONE') || (pending && r[3]!=='TODO')) fail('Non-sequential state at '+r[2])
    if (r[1]!=='x') pending=true
  }
  const head = rows.find(r=>r[1]===' ')
  const design = key => {
    if (!/^D\d\d$/.test(key)) fail('Expected a D ID')
    const list = old.split(/\r?\n/).filter(s=>s.startsWith('- '+key+' | '))
    if(list.length!==1) fail('Missing or repeated design row '+key)
    return list[0]
  }
  const save = (before,after) => {
    if(old.split(before).length!==2) fail('Ambiguous ledger edit')
    const changed=old.replace(before,()=>after)
    temp=path.join(root,'.FLOWFORGE.'+randomBytes(6).toString('hex')+'.tmp')
    fs.writeFileSync(temp,changed,{flag:'wx',mode:fs.statSync(file).mode})
    if(fs.readFileSync(file,'utf8')!==old) fail('Concurrent change. Retry after inspecting the ledger.')
    fs.renameSync(temp,file)
    temp=undefined
    if(fs.readFileSync(file,'utf8')!==changed) fail('Read-back mismatch')
    say(after)
  }
  const required = body => {
    const list=body.match(/^Design links: (none|D\d\d(?: D\d\d)*)\r?$/m)?.[1]
    if(!list) fail('Missing or invalid design line')
    return list==='none'?[]:list.split(' ')
  }
  const cards = body => {
    const names=body.match(/^Read cards: ([A-Z]+(?: [A-Z]+)*)\r?$/m)?.[1]
    if(!names) fail('Missing or invalid contracts')
    return names.split(' ').map(block)
  }
  const brief = r => {
    const body=block(r[2])
    const ds=required(body)
    const context=cards(body)
    const prev=rows[Number(r[2].slice(1))-2]
    say(r[0]+'\n'+(prev?'Previous handoff: '+prev[5]:'First batch.')+'\n\n'+body)
    for(const section of context) say('\n'+section)
    for(const key of ds) {
      const d=design(key)
      say('\n'+d)
      if(d.endsWith(' | spec')) say(block(key))
    }
    if(ds.length) say('\n'+block('MOTION'))
    say('\nWork only on '+r[2]+'. Apply the workspace rule and stop after updating this row.')
  }
  if(op==='status') {
    if(id) say(rows.find(r=>r[2]===id)?.[0] || fail('Unknown batch'))
    else say(rows.filter(r=>r[1]==='x').length+'/'+rows.length+' complete. '+(head?.[0]||'All done.'))
  } else if(op==='figma') {
    design(id)
    say(block('FIGMA')+'\n\n'+block(id))
  } else if(op==='bind') {
    const before=design(id)
    if(note!=='spec'){
      const url=new URL(note)
      if(url.protocol!=='https:' || !['figma.com','www.figma.com'].includes(url.hostname) ||
         url.username || url.password || url.port || !/^\/(design|file)\//.test(url.pathname) ||
         !/^\d+[-:]\d+$/.test(url.searchParams.get('node-id')||'') || /[\s|<>]/.test(note)) fail('Use Copy link to selection in Figma Design.')
      const node=url.searchParams.get('node-id')
      url.search=''; url.hash=''; url.searchParams.set('node-id',node)
      save(before,before.split(' | ').slice(0,2).join(' | ')+' | '+url.href)
    }else save(before,before.split(' | ').slice(0,2).join(' | ')+' | spec')
  } else if(op==='next' || op==='show') {
    if(!head) say('All batches complete. Stop.')
    else if((op==='show' && id!==head[2]) || (op==='next' && id)) fail('Only '+head[2]+' is open.')
    else brief(head)
  } else if(['start','block','done'].includes(op)) {
    if(!head || id!==head[2]) fail('Only the first unfinished batch may change.')
    const stamp=new Date().toISOString()
    const links=required(block(id)).map(design)
    const noLink=links.filter(s=>s.endsWith(' | PENDING'))
    const fingerprint=hash([block(id),...cards(block(id)),...links,...links.filter(s=>s.endsWith(' | spec')).map(s=>block(s.slice(2,5))),links.length?block('MOTION'):''].join('\n').replace(/\r\n/g,'\n')).slice(0,16)
    const token=head[5].match(/run=([a-f0-9]{16})/)?.[1]
    if(op==='block'){
      if(line(note).length<8) fail('Provide the blocker and resume action.')
      save(head[0],'- [ ] '+id+' | BLOCKED | '+head[4]+' | '+stamp+' '+line(note))
    } else if(op==='start') {
      if(noLink.length) fail('Bind the missing designs first: '+noLink.join(', '))
      // Continuous-session clock gate. A resume of the item already in flight is
      // always allowed, so it can still be verified, evidenced and reported after
      // the deadline; every genuinely new start must pass .flowforge/session-clock.
      const resume=head[3]==='ACTIVE' && head[5].includes('scope='+fingerprint)
      const { dispatchGate }=await import('./session-clock.mjs')
      const gate=dispatchGate({isResume:resume})
      if(!gate.allowed) fail('Clock gate refused this start: '+gate.reason+'. Finish the in-flight item, or begin a new session only with explicit authorization.')
      if(resume) say(head[0])
      else save(head[0],'- [ ] '+id+' | ACTIVE | '+head[4]+' | '+stamp+' run='+randomBytes(8).toString('hex')+' scope='+fingerprint)
    } else {
      if(head[3]!=='ACTIVE'||!token||!head[5].includes('scope='+fingerprint)) fail('Start this exact scope and verify it first.')
      if(line(note).length<10 || line(handoff).length<5) fail('Supply proof and handoff.')
      const dir=path.join(root,'evidence',id)
      const report=fs.readFileSync(path.join(dir,'summary.md'),'utf8')
      const result=JSON.parse(fs.readFileSync(path.join(dir,'verification.json'),'utf8'))
      if(report.trim().length<100 || result.batch!==id || result.run!==token || result.passed!==true ||
         !Array.isArray(result.checks) || !result.checks.length ||
         !result.checks.every(c=>c && typeof c.name==='string' && c.name.trim() && c.exitCode===0))
        fail('Insufficient evidence. Run the real checks for this active token.')
      save(head[0],'- [x] '+id+' | DONE | '+head[4]+' | '+stamp+' '+line(note)+' — evidence/'+id+'/ — '+line(handoff))
    }
  } else fail('Use status [ID], next, show ID, start ID, block ID reason, done ID proof handoff, figma D01 or bind D01 URL.')
} catch(e) {
  console.error(e.message)
  process.exitCode=1
} finally {
  if(temp) fs.rmSync(temp,{force:true})
  if(handle!==undefined){fs.closeSync(handle);fs.rmSync(lock,{force:true})}
}
