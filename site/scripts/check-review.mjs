// Browser and CLI contract test. The votes here are test inputs, never study evidence.
import assert from "node:assert/strict"
import {execFileSync} from "node:child_process"
import {mkdir,mkdtemp,readFile,writeFile} from "node:fs/promises"
import {resolve,join} from "node:path"
import {fileURLToPath,pathToFileURL} from "node:url"
import {chromium} from "playwright-core"

const root=fileURLToPath(new URL("../../",import.meta.url))
const base=join(root,"site/qa/acceptance")
await mkdir(base,{recursive:true})
const dir=await mkdtemp(join(base,"run-"))
const python=process.env.VLARUX_PYTHON??resolve(root,".venv/Scripts/python.exe")
const py=(...args)=>execFileSync(python,args,{cwd:dir,encoding:"utf8",env:{...process.env,PYTHONUTF8:"1",PYTHONPATH:join(root,"src")}})
const run=(...args)=>py("-m","vlarux.cli",...args)
const example=join(root,"site/public/examples/basket-100.zip")
py("-c",`import zipfile,sys
with zipfile.ZipFile(sys.argv[1]) as z:
 for f in z.namelist():
  if f in ("batch.json","review.html","report.json") or (f.startswith("eye-") and f.endswith(".mp4") and f[4:-4].isdigit()):
   z.extract(f)
`,example)
const read=async name=>JSON.parse(await readFile(join(dir,name),"utf8"))
const batch=await read("batch.json")
const rows=(await read("report.json")).records
const second=rows.find(x=>!x.events.length&&x.lane==="remaining")
const errors=[]
const browser=await chromium.launch({executablePath:process.env.EDGE_PATH??"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"})
async function page(path,width=1280){
 const p=await browser.newPage({viewport:{width,height:900},acceptDownloads:true})
 p.setDefaultTimeout(process.env.CI?15000:5500)
 p.on("pageerror",e=>errors.push(e.message))
 p.on("console",m=>{if(m.type()==="error")errors.push(m.text())})
 await p.goto(pathToFileURL(join(dir,path)).href+"#1743")
 assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
 return p
}
async function save(p,name){
 const event=p.waitForEvent("download")
 await p.click("#export")
 const file=join(dir,name)
 await (await event).saveAs(file)
 return file
}
async function vote(p,value){
 await p.click('[data-value="'+value+'"]')
 await p.fill("#note","自动化测试 · "+value)
}
async function round(label,id){
 const input=label+".json"
 const data={...batch,batch:label,version:"test-"+label,trials:batch.trials.filter(x=>x.uid===id)}
 await writeFile(join(dir,input),JSON.stringify(data))
 run("screen",input,"-o",label)
 const files=[]
 for(const name of ["alpha","beta"]){
   const p=await page(label+"/review.html")
   await p.fill("#name",name)
   await vote(p,label==="first"&&name==="alpha"?"retry":"clear")
   files.push(await save(p,label+"-"+name+".json"))
   await p.reload()
   await p.setInputFiles("#load",files.at(-1))
   await p.waitForFunction(()=>document.querySelector("#progress").textContent.includes("待复核 0"))
   await p.close()
 }
 const p=await page(label+"/review.html",768)
 await p.click("#lead")
 await p.fill("#name","lead")
 await p.setInputFiles("#load",files)
 await p.waitForFunction(()=>document.querySelector("#peers").textContent.includes("beta"))
 if(label==="first"){
   await p.click("#export")
   assert.match(await p.innerText("#alert"),/处理全部分歧/)
   await vote(p,"retry")
 }
 const panel=await save(p,label+"-panel.json")
 await p.close()
 run("decide",label+"/report.json",panel,"-o",label+"-reviewed")
 return label+"-reviewed/decision.json"
}
async function importDuringEdit(path){
 const p=await page(path)
 // Hold a file read open while a reviewer enters a note.
 await p.evaluate(async()=>{
   const input=document.querySelector("#load")
   const {hash}=JSON.parse(document.querySelector("#data").textContent)
   const file=new File([], "old.json")
   let finish
   file.text=()=>new Promise(resolve=>{finish=resolve})
   Object.defineProperty(input,"files",{value:[file],configurable:true})
   const restoring=input.onchange()
   const note=document.querySelector("#note")
   note.value="A new observation"
   note.dispatchEvent(new Event("input"))
   finish(JSON.stringify({reviewer:"before",report_sha256:hash,votes:{}}))
   await restoring
 })
 assert.equal(await p.inputValue("#note"),"A new observation","A slow import must never discard an edit")
 assert.equal(await p.inputValue("#name"),"")
 await p.close()
}
async function resumeBatch(){
 run("screen","batch.json","-o","resume")
 const body=await readFile(join(dir,"resume","review.html"),"utf8")
 const {report,hash}=JSON.parse(body.split('id="data">')[1].split("</script>")[0])
 const required=report.records.filter(x=>x.lane!=="remaining")
 assert.equal(required.length,28)
 const extra=report.records.find(x=>x.lane==="remaining")
 const file=(reviewer,votes)=>({name:reviewer+".json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify({report_sha256:hash,reviewer,votes}))})
 const entry={result:"clear",note:"Test input only"}
 const partial=Object.fromEntries(required.slice(0,26).map(x=>[x.uid,entry]))
 const p=await page("resume/review.html",390)
 await p.setInputFiles("#load",file("first",partial))
 await p.waitForFunction(()=>document.querySelector("#name").value==="first")
 assert.ok((await p.innerText("#item")).startsWith(required[26].uid+" "),"Resume at the first unfinished review")
 assert.match(await p.innerText("#progress"),/2 \/ 28/)
 await p.fill("#note","Accidental edit")
 await p.click("#lead")
 assert.equal(await p.getAttribute("#lead","aria-pressed"),"false","Pending changes must survive role switches")
 assert.equal(await p.inputValue("#note"),"Accidental edit")
 await p.fill("#note","")
 await p.click("#lead")
 assert.equal(await p.getAttribute("#lead","aria-pressed"),"true","A cleared note should not block role changes")
 assert.ok(await p.isDisabled("#note"),"No rulings before two reviews arrive")
 assert.equal(await p.locator("#list button").filter({hasText:"✓"}).count(),0)
 const complete=Object.fromEntries(required.map(x=>[x.uid,entry]))
 const conflict=required[5].uid
 await p.setInputFiles("#load",[file("first",complete),file("second",{...complete,[conflict]:{...entry,result:"retry"}})])
 await p.waitForFunction(()=>document.querySelector("#peers").textContent.includes("second"))
 assert.ok((await p.innerText("#item")).startsWith(conflict+" "))
 await p.fill("#name","owner")
 await vote(p,"retry")
 await p.fill("#query",extra.uid)
 await p.locator("#list button").first().click()
 assert.ok((await p.innerText("#item")).startsWith(extra.uid+" "))
 assert.ok(await p.isDisabled("#note"),"Do not trap a lead in an invalid out-of-scope ruling")
 assert.ok(await p.isDisabled('[data-value="clear"]'))
 assert.match(await p.innerText("#result"),/独立意见/)
 assert.ok(!(await p.locator("#list button").first().innerText()).includes("✓"))
 const panel=await save(p,"valid-panel.json")
 assert.deepEqual(Object.keys((await read("valid-panel.json")).rulings),[conflict])
 run("decide","resume/report.json",panel,"-o","approved")
 assert.equal((await read("approved/decision.json")).results[extra.uid],"not_reviewed")
 await p.click("#personal")
 assert.ok(await p.isEnabled("#note"))
 await p.close()
}
try{
 await resumeBatch()
 await importDuringEdit("resume/review.html")
 await importDuringEdit("review.html")
 for(const width of [390,768,1280,1536]){
  const p=await page("review.html",width)
  await p.setInputFiles("#pick",join(dir,second.video))
  assert.match(await p.innerText("#alert"),/文件名/)
  await p.setInputFiles("#pick",[join(dir,"eye-1743.mp4"),join(dir,second.video)])
  await p.waitForFunction(()=>Math.abs(document.querySelector("#film").currentTime-3)<0.05)
  await p.screenshot({path:join(dir,width+".png"),fullPage:true})
  await p.click("#scope")
  await p.fill("#query",second.uid)
  await p.locator("#list button").first().click()
  await p.waitForFunction(()=>document.querySelector("#film").readyState>=2)
  assert.match(await p.innerText("#item"),new RegExp("^"+second.uid+" "))
  await p.close()
 }
 const a=await round("first","1743"),b=await round("second",second.uid)
 run("retest",a,b,"-o","followup","--check")
 const result=(await read("followup/followup.json")).conditions
 assert.equal(result[0]?.status,"checked_this_round")
 assert.deepEqual(errors,[])
 console.log("4 viewports, safe resume, read-only unreviewed runs, multi-file seek, independent votes, conflict, decision and retest passed",dir)
}finally{await browser.close()}
