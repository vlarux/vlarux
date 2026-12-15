// Split independent public clips into small QA inputs. All decisions are UI test inputs only.
import {strict as assert} from "node:assert"
import {execFileSync,spawnSync} from "node:child_process"
import {mkdir,mkdtemp,readFile,rename} from "node:fs/promises"
import {join,resolve} from "node:path"
import {fileURLToPath,pathToFileURL} from "node:url"
import {chromium} from "playwright-core"

const root=fileURLToPath(new URL("../../",import.meta.url))
const python=process.env.VLARUX_PYTHON??resolve(root,".venv/Scripts/python.exe")
const base=join(root,"site/qa/station")
await mkdir(base,{recursive:true})
const cwd=await mkdtemp(join(base,"check-"))
const env={...process.env,PYTHONUTF8:"1",PYTHONPATH:join(root,"src")}
const options={env,cwd,encoding:"utf8",timeout:120000}
execFileSync(python,["-c",`import json,sys,zipfile
from pathlib import Path
with zipfile.ZipFile(sys.argv[1]) as z:
 ref=json.loads(z.read("reference.json"))
 names=["reference.json","profile.json","tracker.json"]
 for row in ref["trials"]:
  assert row["video"]=="cube-"+str(int(row["uid"]))+".mp4"
  names.append(row["video"])
 b=json.loads(z.read("batch.json"))
 Path("published.json").write_bytes(z.read("report.json"))
 for row in b["trials"]:
  assert row["video"]=="cube-"+str(int(row["uid"]))+".mp4"
  names.append(row["video"])
 for name in names:
  Path(name).write_bytes(z.read(name))
 Path("batch.json").write_bytes(z.read("batch.json"))
 for fn,uid in [("initial","27"),("next","65"),("repeat","30"),("recycled","27")]:
  selected=[x for x in b["trials"] if x["uid"]==uid]
  assert len(selected)==1
  Path(fn+".json").write_text(json.dumps(dict(b,batch="test-only-"+fn,trials=selected)),encoding="utf8")
`,join(root,"site/public/examples/cube-74.zip")],options)
const hints=(await readFile(join(root,"site/dist/zh/standard/index.html"),"utf8")).replace(/<span>(--?[a-z][\w-]*)<\/span>/g,"$1")
function run(text,code=0,publicStep=true){
  if(publicStep)assert.ok(hints.includes(text),"Missing from site: "+text)
  assert.equal(text.split(" ")[0],"vlarux")
  const result=spawnSync(python,["-m","vlarux.cli",...text.split(" ").slice(1)],options)
  assert.equal(result.status,code,text+" "+result.stderr+" "+result.stdout)
  return result.stdout
}
const json=async name=>JSON.parse(await readFile(join(cwd,name),"utf8"))
const browser=await chromium.launch({executablePath:process.env.EDGE_PATH??(process.platform==="win32"?"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe":undefined)})
const errors=[]
const pageFor=async (target,suffix="")=>{
  const p=await browser.newPage({offline:true,viewport:{width:1200,height:960}})
  p.setDefaultTimeout(8000)
  p.on("pageerror",e=>errors.push(e.message))
  p.on("request",req=>{if(new URL(req.url()).protocol.startsWith("http"))errors.push("network request")})
  await p.goto(pathToFileURL(join(cwd,target,"review.html")).href+suffix)
  return p
}
async function download(p,path){
  const event=p.waitForEvent("download")
  await p.click("#export")
  await (await event).saveAs(path)
}
async function judge(target,uid,state,frame){
  const ballots=[]
  for(const reviewer of ["qa-one","qa-two"]){
    const page=await pageFor(target)
    await page.fill("#name",reviewer)
    assert.ok((await page.innerText("#item")).startsWith(uid+" "))
    await page.setInputFiles("#pick",join(cwd,"cube-"+uid+".mp4"))
    await page.waitForFunction(()=>document.querySelector("#film").readyState>=2)
    await page.click('[data-value="clear"]')
    await page.click('[data-transfer="'+state+'"]')
    if(frame!==null){
      await page.evaluate(seconds=>{document.querySelector("#film").currentTime=seconds},frame/30)
      await page.waitForFunction(()=>!document.querySelector("#film").seeking)
      await page.click("#stamp")
    }
    await page.fill("#note","Automated workflow check only")
    ballots.push(join(cwd,target,reviewer+".json"))
    await download(page,ballots.at(-1))
    await page.close()
  }
  const lead=await pageFor(target)
  await lead.click("#lead")
  await lead.fill("#name","qa-owner")
  await lead.setInputFiles("#load",ballots)
  await lead.waitForFunction(()=>document.querySelector("#peers").textContent.includes("qa-two"))
  await download(lead,join(cwd,target,"panel.json"))
  const panel=await json(target+"/panel.json")
  assert.equal(panel.reviewers.length,2)
  assert.deepEqual(panel.reviewers[0].votes[uid].transfer,{state,frame})
  assert.equal(panel.owner,"qa-owner")
  await lead.close()
}
try{
  run("vlarux check-view reference.json profile.json tracker.json --video-root . --jitter-px 2 --lang zh -o view.html")
  run("vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --timing-frames 3 -o sync")
  const approved=await json("published.json")
  const test=await json("sync/report.json")
  assert.deepEqual(test.records,approved.records)
  assert.notEqual(test.input_sha256,approved.input_sha256)
  assert.deepEqual((await json("sync/coverage.json")).timing_alerts,{"18":1,"22":2,"48":-3,"49":3,"52":3})
  for(const lang of ["zh","en"]){
    const p=await pageFor("sync","?lang="+lang+"&event=timing#49")
    assert.equal(await p.locator("#list button").count(),5)
    const timing=p.locator('[data-event="timing"]')
    assert.equal(await timing.innerText(),lang==="zh"?"核对同步 5":"Check timing 5")
    assert.equal(await timing.getAttribute("aria-pressed"),"true")
    assert.match(await p.innerText("#stats"),/65 \/ 74/)
    assert.match(await p.innerText("#timing"),/推迟 3 帧|3 frames later/)
    assert.match(await p.innerText("#item"),/^49 /)
    await p.setInputFiles("#pick",join(cwd,"cube-49.mp4"))
    await p.waitForFunction(()=>document.querySelector("#film").readyState>=2)
    assert.match(await p.innerText("#timing"),/张爪前后|near release/)
    const alternative=p.locator("#times button").filter({hasText:/5\.93 s/})
    assert.equal(await alternative.count(),1)
    await alternative.click()
    await p.waitForFunction(()=>{
      const film=document.querySelector("#film")
      return !film.seeking&&Math.round(film.currentTime*30)===178
    })
    for(const mode of ["reduce","no-preference"]){
      await p.emulateMedia({reducedMotion:mode})
      for(const width of [390,768,1280,1536]){
        await p.setViewportSize({width,height:940})
        assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false)
        if(mode==="reduce")await p.screenshot({path:join(base,lang+"-"+width+".png"),fullPage:true})
      }
    }
    await p.locator("#list button").filter({hasText:/^48 /}).click()
    assert.match(await p.innerText("#timing"),/提前 3 帧|3 frames earlier/)
    await p.click('[data-event="fall"]')
    assert.equal(await p.locator("#list button").count(),6)
    await p.locator("#list button").filter({hasText:/^27 /}).click()
    assert.equal(await p.innerText("#timing"),"")
    assert.equal(await alternative.count(),0)
    await p.close()
  }
  for(const lang of ["zh","en"]){
    const p=await browser.newPage({offline:true,viewport:{width:390,height:850}})
    p.setDefaultTimeout(8000)
    p.on("pageerror",e=>errors.push(e.message))
    const url=pathToFileURL(join(root,"site/dist/examples/cube-timing.html")).href
    await p.goto(url+"?lang="+lang+"&event=timing#49")
    await p.waitForFunction(()=>{
      const film=document.querySelector("#film")
      return film.readyState>=2&&!film.seeking&&Math.floor(film.currentTime*30)===178
    })
    assert.match(await p.innerText("#timing"),/张爪前后|near release/)
    await p.locator("#list button").filter({hasText:/^52 /}).click()
    await p.waitForFunction(()=>{
      const film=document.querySelector("#film")
      return film.readyState>=2&&!film.seeking&&Math.floor(film.currentTime*30)===166
    })
    await p.close()
  }
  console.log("74 unchanged rankings. 5 timing alerts checked in both languages, 16 layouts offline.")
  run("vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --keep-duration -o compare")
  const duration=await json("compare/report.json")
  assert.equal(duration.protocol.mode,"duration")
  assert.notEqual(duration.input_sha256,test.input_sha256)
  const originalById=new Map(approved.records.map(x=>[x.uid,x]))
  for(const item of duration.records)assert.equal(item.score,originalById.get(item.uid).score)
  const first=duration.records.filter(x=>x.lane==="priority")
  assert.equal(first.length,3)
  assert.deepEqual(first.map(x=>x.duration_rank),[1,2,3])
  const durationPage=await pageFor("compare","?lang=zh#27")
  assert.match(await durationPage.innerText("#stats"),/最长优先/)
  assert.match(await durationPage.locator("#policy").textContent(),/排序依据为完成用时/)
  await durationPage.close()
  run("vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --keep-duration --review-all -o full-review",0,false)
  const full=await json("full-review/report.json")
  assert.equal(full.input_sha256,duration.input_sha256)
  assert.deepEqual(full.records,duration.records.map(x=>x.lane==="remaining"?{...x,lane:"audit"}:x))
  for(const lang of ["zh","en"]){
    const p=await pageFor("full-review","?lang="+lang)
    assert.match(await p.innerText("#progress"),/74 \/ 74/)
    assert.equal(await p.locator("#list button").count(),74)
    assert.match(await p.innerText("#list"),lang==="zh"?/逐条复核/:/Full review/)
    for(const width of [390,768,1280,1536]){
      await p.setViewportSize({width,height:900})
      assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false)
    }
    await p.close()
  }
  await rename(join(cwd,"batch.json"),join(cwd,"full.json"))
  await rename(join(cwd,"initial.json"),join(cwd,"batch.json"))
  await rename(join(cwd,"compare"),join(cwd,"all-by-duration"))
  run("vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --keep-duration -o compare")
  await judge("compare","27","drop",132)
  run("vlarux decide compare/report.json compare/panel.json -o compared --lang zh")
  assert.match(await readFile(join(cwd,"compared/summary.txt"),"utf8"),/需复测 1 条/)
  run("vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json -o rerun")
  await judge("rerun","27","drop",132)
  run("vlarux decide rerun/report.json rerun/panel.json -o before --lang zh")
  assert.match(await readFile(join(cwd,"before/summary.txt"),"utf8"),/需复测 1 条/)
  assert.equal((await json("before/decision.json")).results["27"],"retest")
  run("vlarux screen next.json --profile profile.json --video-root . --tracker tracker.json --review-all -o second")
  await judge("second","65","held",null)
  run("vlarux decide second/report.json second/panel.json -o after --lang zh")
  assert.match(await readFile(join(cwd,"after/summary.txt"),"utf8"),/抓空或掉落/)
  run("vlarux retest before/decision.json after/decision.json -o followup --check")
  const fixed=(await json("followup/followup.json")).conditions[0]
  assert.equal(fixed.status,"checked_this_round")
  assert.equal(fixed.original_issues,"drop")
  assert.equal(fixed.repeat_issues,"")
  assert.equal((await readFile(join(cwd,"followup/pending.csv"),"utf8")).trim().split("\n").length,1)
  for(const [name,uid,frame] of [["repeat","30",166],["recycled","27",132]]){
    run("vlarux screen "+name+".json --profile profile.json --video-root . --tracker tracker.json -o "+name,0,false)
    await judge(name,uid,"drop",frame)
    run("vlarux decide "+name+"/report.json "+name+"/panel.json -o "+name+"-out",0,false)
    run("vlarux retest before/decision.json "+name+"-out/decision.json -o "+name+"-result --check",1,false)
    const record=(await json(name+"-result/followup.json")).conditions[0]
    assert.equal(record.status,name==="repeat"?"failed_again":"incomplete")
    if(name==="repeat")assert.equal(record.repeat_issues,"drop")
    else assert.equal(record.excluded,1)
    const pending=await readFile(join(cwd,name+"-result/pending.csv"),"utf8")
    assert.ok(pending.includes(name==="repeat"?"retest":"prior_source"))
  }
  assert.deepEqual(errors,[])
  console.log("All published review steps passed across separate offline reviewers. Checked, repeat and recycled runs distinguished.")
}finally{await browser.close()}
