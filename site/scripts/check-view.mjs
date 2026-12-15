// Offline camera report. Run against local files or checked-in, reproducible examples.
import {chromium} from "playwright-core"
import {fileURLToPath,pathToFileURL} from "node:url"
import {join,resolve} from "node:path"
import {mkdir} from "node:fs/promises"
import assert from "node:assert/strict"
const site=fileURLToPath(new URL("../",import.meta.url))
const base=join(site,"qa/view")
await mkdir(base,{recursive:true})
const launch=process.env.EDGE_PATH??(process.platform==="win32"?"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe":undefined)
const browser=await chromium.launch({executablePath:launch})
const errors=[]
const ids=new Set()
let tested=0
try{
 for(const lang of ["zh","en"]){
    const file=process.argv[2]?resolve(process.argv[2]+"-"+lang+".html"):join(site,"public/examples/cube-view-"+lang+".html")
    for(const reducedMotion of ["reduce","no-preference"]){
      for(const width of [390,768,1280,1536]){
        const page=await browser.newPage({viewport:{width,height:940},reducedMotion,javaScriptEnabled:false,hasTouch:width===390,offline:true})
        page.setDefaultTimeout(4500)
        page.on("console",m=>{if(m.type()==="error")errors.push(m.text().slice(0,120))})
        page.on("pageerror",e=>errors.push(e.message))
        page.on("request",r=>{if(!["file:","data:"].includes(new URL(r.url()).protocol))errors.push("Network request")})
        await page.goto(pathToFileURL(file).href)
        const fits=()=>page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)
        assert.ok(await fits())
        assert.equal(await page.locator("script").count(),0)
        assert.equal(await page.locator("details").count(),6)
        assert.equal(await page.locator("details[open]").count(),1)
        assert.equal(await page.locator(".metric").innerText(),"5 / 5")
        assert.equal(await page.locator(".mark i").count(),2)
        assert.match(await page.locator(".check").innerText(),lang==="zh"?/向右移 2 像素/:/2 px right/)
        assert.ok(await page.evaluate(()=>[...document.images].every(i=>i.complete&&i.naturalWidth===320&&i.src.startsWith("data:image/"))))
        const code=await page.locator("footer code").last().textContent()
        assert.match(code,/Check SHA-256 [a-f0-9]{64}/)
        ids.add(code)
        if(reducedMotion==="reduce")await page.screenshot({path:join(base,lang+"-"+width+".png"),fullPage:true})
        const summaries=page.locator("summary")
        for(let i=1;i<6;i++){
           const toggle=summaries.nth(i)
           if(width===390)await toggle.tap()
           else await toggle.press("Enter")
           assert.equal(await page.locator("details[open]").count(),i+1)
        }
        assert.ok(await fits())
        assert.ok(await page.evaluate(()=>[...document.images].every(img=>img.getBoundingClientRect().width>80)))
        assert.equal(await page.locator("details[open] .strip").count(),6)
        if(reducedMotion==="reduce"&&width===390)await page.screenshot({path:join(base,lang+"-expanded.png"),fullPage:true})
        await page.close()
        tested++
      }
    }
 }
 assert.equal(ids.size,1)
 assert.deepEqual(errors,[])
 console.log(tested,"views passed offline, scripting disabled. All 6 records expanded. Both languages agree.")
}finally{await browser.close()}
