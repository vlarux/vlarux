// Use the actual downloadable reference frame and prove that the boxes reconstruct its tracker.
import {execFileSync} from "node:child_process"
import {mkdir,mkdtemp,readFile} from "node:fs/promises"
import {fileURLToPath,pathToFileURL} from "node:url"
import {join,resolve} from "node:path"
import assert from "node:assert/strict"
import {chromium} from "playwright-core"

const root=fileURLToPath(new URL("../../",import.meta.url))
const base=join(root,"site/qa/marking")
await mkdir(base,{recursive:true})
const dir=await mkdtemp(join(base,"check-"))
const python=process.env.VLARUX_PYTHON??resolve(root,".venv/Scripts/python.exe")
const py=(...args)=>execFileSync(python,args,{cwd:dir,encoding:"utf8",env:{...process.env,PYTHONUTF8:"1",PYTHONPATH:join(root,"src")}})
py("-c",`import zipfile,sys
with zipfile.ZipFile(sys.argv[1]) as z:
 for name in ["reference.json","profile.json","tracker.json","cube-0.mp4"]:
  z.extract(name)
`,join(root,"site/public/examples/cube-74.zip"))
const run=(...args)=>py("-m","vlarux.cli","target","reference.json","profile.json","0","0","--video-root",".",...args)
run("--side-view","-o","reference.html")
const json=async name=>JSON.parse(await readFile(join(dir,name),"utf8"))
const original=await json("tracker.json")
const url=pathToFileURL(join(dir,"reference.html")).href
const browser=await chromium.launch({executablePath:process.env.EDGE_PATH??"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"})
const errors=[]
try{
 for(const reducedMotion of ["reduce","no-preference"])for(const width of [390,768,1280,1536]){
   const p=await browser.newPage({viewport:{width,height:900},reducedMotion,hasTouch:width===390})
   p.setDefaultTimeout(6000)
   p.on("pageerror",e=>errors.push(e.message))
   p.on("console",m=>{if(m.type()==="error")errors.push(m.text())})
   p.on("request",r=>{if(r.url().startsWith("http"))errors.push("Unexpected network request")})
   const mode=reducedMotion==="reduce"?"zh":"en"
   await p.goto(url+"?lang="+mode)
   await p.waitForFunction(()=>document.querySelector("#photo img").naturalWidth===320)
   assert.ok(await p.isDisabled("#save"))
   const panel=p.locator("#photo")
   await panel.scrollIntoViewIfNeeded()
   const rect=await panel.boundingBox()
   const point=(x,y)=>[Math.round(rect.x+x*rect.width/320),Math.round(rect.y+y*rect.height/240)]
   const client=await p.context().newCDPSession(p)
   async function drag(x,y,w,h){
     const points=[point(x,y),point(x+w,y+h)]
     if(width===390){
       for(const [i,type] of ["touchStart","touchMove","touchEnd"].entries()){
         const touchPoints=i===2?[]:[{x:points[i][0],y:points[i][1]}]
         await client.send("Input.dispatchTouchEvent",{type,touchPoints})
       }
     }else{
       await p.mouse.move(...points[0]);await p.mouse.down()
       await p.mouse.move(...points[1],{steps:8});await p.mouse.up()
     }
   }
   await drag(...original.object_box)
   assert.equal(await p.getAttribute("#pickB","aria-pressed"),"true")
   const [x,y,w,h]=original.jaw_box
   await drag(x+w,y+h,-w,-h)
   assert.ok(await p.isEnabled("#save"))
   assert.ok(await p.isChecked("#side"))
   await p.fill("#w","2")
   assert.ok(await p.isDisabled("#save"))
   await p.fill("#w",String(w))
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
   const key=width+"-"+mode
   await p.screenshot({path:join(base,key+".png"),fullPage:true})
   const ev=p.waitForEvent("download");await p.click("#save")
   await (await ev).saveAs(join(dir,key+".json"))
   const boxes=await json(key+".json")
   assert.deepEqual(boxes.object_box,original.object_box)
   assert.deepEqual(boxes.jaw_box,original.jaw_box)
   if(width===390){
     run("--boxes",key+".json","-o",key+"-tracker.json")
     assert.deepEqual(await json(key+"-tracker.json"),original)
   }
   await p.click("#reset")
   assert.ok(await p.isDisabled("#save"))
   await p.close()
 }
 assert.deepEqual(errors,[])
 console.log("8 offline layouts · mouse and touch · 2 languages · exact tracker recovered from both mobile exports")
}finally{await browser.close()}
