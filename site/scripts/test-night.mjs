import {readFile,readdir,stat} from 'node:fs/promises'
import {strict as assert} from 'node:assert'
import {test} from 'node:test'

const source = async route=>(await readFile(new URL("../dist/"+route+"index.html",import.meta.url),"utf8"))
  .replace(/<span>(--?[a-z][\w-]*)<\/span>/g,"$1")
for(const lang of ["en","zh"]){
  test(lang+" renders the selected identity and exposes product paths before hydration",async()=>{
    const home=await source(lang+"/")
    assert.ok(home.includes('/assets/night/night.png'),"Missing night cover")
    assert.ok(!home.includes("autoplay")&&!home.match(/<video[^>]+src=/),"Premature video download")
    for(const target of ["#recordings","/"+lang+"/standard","mailto:hello@vlarux.com","/"+lang+"/brand"]){
      assert.ok(home.includes('href="'+target),"Missing "+target)
    }
    const guide=await source(lang+"/standard/")
    const checkLink="/examples/cube-view-"+lang+".html"
    assert.ok(home.includes(checkLink)&&guide.includes(checkLink),"Local camera check not linked")
    assert.ok(guide.includes("vlarux check-view reference.json profile.json tracker.json --video-root . --jitter-px 2 --lang "+lang+" -o view.html"))
    assert.ok(guide.includes("vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --timing-frames 3 -o sync"),"Missing timing check command")
    assert.ok(guide.includes("station.zh.md"),"Missing timing evaluation")
    assert.ok(guide.includes("/examples/cube-timing.html?lang="+lang+"&amp;event=timing#49"),"Missing direct timing example")
    assert.ok(guide.includes("--keep-duration")&&guide.includes("summary.txt"))
    assert.ok(guide.includes("vlarux decide compare/report.json compare/panel.json -o compared --lang "+lang))
    assert.ok(guide.includes("compared/summary.txt"))
    assert.ok(guide.includes("pending.csv"))
    assert.ok(guide.includes("rerun/panel.json -o before --lang "+lang))
    for(const cmd of ["vlarux decide rerun/report.json rerun/panel.json -o before","vlarux screen next.json --profile profile.json --video-root . --tracker tracker.json --review-all -o second","vlarux decide second/report.json second/panel.json -o after","vlarux retest before/decision.json after/decision.json -o followup --check"]){
      assert.ok(guide.includes(cmd),"Missing retest step "+cmd)
    }
    const report=await readFile(new URL("../dist"+checkLink,import.meta.url),"utf8")
    assert.equal((report.match(/<details/g)||[]).length,6)
    assert.equal((report.match(/data:image\/jpeg;base64,/g)||[]).length,19)
    assert.ok(report.includes("5 / 5")&&!report.includes("<script"))
    assert.ok(report.includes("cube-sources.txt"))
    for(const route of ["","demo/","standard/","brand/"]){
      const html=await source(lang+"/"+route)
      assert.equal(html.match(/<h1\b/g)?.length,1)
      assert.ok(!/chrono-split|vlarux_so100_demo|fluid-ribbon|vx-telemetry-panel|fonts.googleapis.com/.test(html),"Retired material still featured")
      assert.ok(html.includes('rel="canonical"') && html.includes('hreflang="zh') && html.includes('hreflang="en"'))
      assert.ok(html.includes('href="/favicon.svg"'))
    }
  })
}
for(const lang of ["zh","en"])test(lang+" follows the same block through the drop and retest without scripts",async()=>{
  const home=await source(lang+"/")
  const chapters=["cover","case","review","recordings","evidence","report","retest","local","pilot"]
  const positions=chapters.map(id=>home.indexOf('id="'+id+'"'))
  assert.ok(positions.every((n,i)=>n>0&&(!i||n>positions[i-1])))
  assert.ok(home.includes(lang==="zh"?"<h1>记忆，升华机器人</h1>":"<h1>Memory elevates robots</h1>"))
  assert.ok(home.includes(lang==="zh"?"付费":"Paid"))
  assert.ok(home.includes("/examples/cube-reference.html"))
  for(const term of ["4.40","cube-27-118.jpg","cube-27-132.jpg","cube-27-140.jpg","/examples/cube-74.zip",lang==="zh"?"/examples/cube-review.html?event=fall#27":"/examples/cube-review.html?event=fall&amp;lang=en#27","/examples/cube-retest.md","vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json","RoboFAC"])assert.ok(home.includes(term),"missing "+term)
  assert.doesNotMatch(home,/端锅|pot-66|Mobile ALOHA|虚构|未评分|ArmnetBench|basket-1743|药盒/)
  for(const html of [await source(lang+"/demo/")]){
    const ids=[...html.matchAll(/\sid="([^"]+)"/g)].map(m=>m[1])
    assert.equal(new Set(ids).size,ids.length,"duplicate example anchors")
    for(const term of ["ArmnetBench","1743","/examples/basket-100.zip","/examples/basket-review.html","basket-1743-94.jpg","21"])assert.ok(html.includes(term),"missing "+term)
    assert.doesNotMatch(html,/瓶子|面包|教学示例|虚构|未评分|bottle|toaster|synthetic|Unitree|G1_Dex3|Episode 0|SO100|13\.8 秒看左边/i)
    for(const term of ["Mobile ALOHA","aloha_mobile_cabinet","pot-right_wrist-0.jpg","pot-right_wrist-1.jpg","/examples/pot-66.html","/examples/pot-66.zip","12.40","17.00"]){
      assert.ok(html.includes(term),"missing "+term)
    }
  }
})
test("all 74 runs match the visual evidence and both comparisons",async()=>{
 const examples=new URL("../dist/examples/",import.meta.url)
 const facts=JSON.parse(await readFile(new URL("../src/data/cube.json",import.meta.url),"utf8"))
 const {rows}=facts
 const raw=await readFile(new URL("cube-review.html",examples),"utf8")
 const {report,transport,previews}=JSON.parse(raw.split('id="data">')[1].split("</script>")[0])
 assert.equal((await stat(new URL("cube-74.zip",examples))).size,facts.archiveBytes)
 assert.equal(report.records.length,74)
 assert.equal(new Set(rows.map(r=>r.id)).size,74)
 assert.equal(rows.filter(r=>r.unresolved).length,9)
 assert.equal(rows.filter(r=>r.reachIssue).length,39)
 assert.equal(rows.filter(r=>r.graspIssue).length,20)
 assert.equal(rows.filter(r=>r.lengthRank<=6&&r.graspIssue).length,2)
 assert.equal(rows.filter(r=>r.scoreRank<=6&&r.graspIssue).length,0)
 assert.equal(rows.filter(r=>r.fallFrame!==null&&r.graspIssue).length,6)
 assert.equal(rows.filter(r=>r.lengthRank<=18&&r.graspIssue).length,6)
 assert.equal(rows.filter(r=>r.scoreRank<=18&&r.graspIssue).length,0)
 assert.equal(Object.keys(previews).length,6)
 assert.deepEqual(Buffer.from(previews["27"],"base64"),await readFile(new URL("../assets/runs/cube-27.mp4",examples)))
 const order=[...report.records].sort((a,b)=>b.score-a.score||b.seconds-a.seconds||+a.uid-+b.uid)
 const time=[...order].sort((a,b)=>b.seconds-a.seconds||+a.uid-+b.uid)
 for(const run of rows){
   const id=String(run.id)
   const events=transport[id]
   assert.equal(run.unresolved,!events.some(e=>e.state!=="unknown"))
   assert.equal(run.fallFrame,events.find(e=>e.state==="fall")?.frame??null)
   assert.equal(Boolean(previews[id]),run.fallFrame!==null)
   assert.equal(order[run.scoreRank-1].uid,id)
   assert.equal(time[run.lengthRank-1].uid,id)
 }
 const focus=rows.find(r=>r.id===27)
 assert.equal(focus.lengthRank,55)
 assert.equal(focus.scoreRank,34)
 assert.equal(focus.fallFrame/facts.fps,4.40)
})
test("copy errors never claim success",async()=>{
 const source=await readFile(new URL("../src/components/PortalModal.tsx",import.meta.url),"utf8")
 assert.ok(!/catch\s*\{\s*setCopiedIdx\(idx\)/.test(source))
})
test("the case uses the report marker and the recorded right gripper on every frame",async()=>{
  const samples=new URL("../dist/examples/",import.meta.url)
  assert.deepEqual((await readdir(samples)).filter(name=>name.includes("bottle")),[])
  const record=JSON.parse(await readFile(new URL("../src/data/pot.json",import.meta.url),"utf8"))
  const html=await readFile(new URL("pot-66.html",samples),"utf8")
  const {report,telemetry,videos_b64}=JSON.parse(html.split("window.__VLARUX_BUNDLE__=")[1].split(";</script>")[0])
  assert.equal(report.stats.n_paired,0)
  assert.equal(report.pairs.length,1)
  assert.equal(Object.keys(videos_b64).length,6)
  const [pair]=report.pairs
  assert.equal(pair.divergence_source,"kinematic")
  assert.equal(pair.first_divergence_frame,record.marker)
  assert.equal(record.marker/record.fps,2.4)
  assert.deepEqual(record.starts,[500,730])
  for(const [i,episode] of [pair.episode_a,pair.episode_b].entries()){
    assert.equal(episode.episode_index,66)
    assert.equal(episode.success,null)
    assert.equal(episode.fps,record.fps)
    assert.deepEqual(episode.cameras.map(c=>c.camera_key),record.channels)
    const {states,state_names}=telemetry[episode.episode_uid]
    assert.deepEqual(state_names,["left_gripper","right_gripper"])
    assert.equal(states.length,record.frames)
    assert.equal(record.right[i].length,record.frames)
    assert.ok(states.every((state,j)=>Math.abs(state[1]-record.right[i][j])<=0.000051))
  }
})
test("the offline timing example preserves all official ranks and shows the release boundary",async()=>{
 const payload=async name=>{
   const s=await readFile(new URL("../dist/examples/cube-"+name+".html",import.meta.url),"utf8")
   return JSON.parse(s.split('id="data">')[1].split("</script>")[0])
 }
 const original=await payload("review"),test=await payload("timing")
 assert.deepEqual(original.report.records,test.report.records)
 assert.notEqual(test.hash,original.hash)
 assert.deepEqual(Object.keys(test.timing),["18","22","48","49","52"])
 assert.deepEqual(Object.keys(test.previews),["18","22","27","48","49","52"])
 assert.equal(test.timing["49"].delay_frames,3)
 assert.equal(test.timing["49"].events[0].focus,178)
 assert.equal(test.timing["49"].events[0].reason,"descent_near_open")
 assert.equal(test.previews["27"],original.previews["27"])
})

test("screening ranks and evidence agree with the downloadable report",async()=>{
 const rows=JSON.parse(await readFile(new URL("../src/data/basket.json",import.meta.url),"utf8"))
 const html=await readFile(new URL("../dist/examples/basket-review.html",import.meta.url),"utf8")
 const {report}=JSON.parse(html.split('id="data">')[1].split("</script>")[0])
 assert.equal(rows.length,100)
 assert.equal(report.records.length,100)
 for(const r of rows){
    const item=report.records.find(q=>q.uid===r.id)
    assert.equal(r.time,item.duration_rank)
    assert.equal(r.signal,item.signal_rank)
    assert.equal(r.duration,item.seconds)
 }
 for(const key of ["time","signal"]){
   const ranked=rows.filter(x=>x[key]<=25)
   assert.equal(ranked.length,25)
   assert.equal(ranked.filter(x=>x.review==="retry").length,21)
 }
 const target=rows.find(x=>x.id==="1743")
 assert.equal(target.signal,17)
 assert.equal(target.event,3)
 assert.equal(Math.round(rows.filter(x=>x.signal<=25).reduce((a,b)=>a+b.duration,0)),343)
})
