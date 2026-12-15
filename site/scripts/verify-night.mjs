import { chromium } from "playwright-core"
import assert from "node:assert/strict"
import { mkdir, readFile, writeFile } from "node:fs/promises"

const dir = process.env.VLARUX_RECORD_DIR ?? "qa/night"
const site = process.env.VLARUX_PREVIEW ?? "http://127.0.0.1:4373"
await mkdir(dir,{recursive:true})
const browser=await chromium.launch({
  executablePath:process.env.EDGE_PATH??"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  args:["--use-gl=angle","--ignore-gpu-blocklist","--enable-unsafe-swiftshader","--use-angle=d3d11"],
})
const cases=[], errors=[]
const sizes=[[390,844],[768,960],[1280,720],[1536,900]]
async function open(options){
  const page=await browser.newPage(options)
  page.setDefaultTimeout(9000)
  page.on("pageerror",e=>errors.push([page.url(),e.message]))
  page.on("console",m=>{if(m.type()==="error")errors.push([page.url(),m.text()])})
  page.on("response",r=>{if(r.status()>=400)errors.push([r.url(),r.status()])})
  return page
}
async function layouts(lang,name,reducedMotion){
  const p=await open({reducedMotion})
  const route="/"+lang+(name==="home"?"":"/"+name)
  const videos=[]
  p.on("request",r=>{if(r.url().endsWith(".mp4")) videos.push(r.url())})
  try {
    await p.goto(site+route)
    assert.equal(await p.getAttribute("#root","data-ssr-route"),route)
    if(name==="home"&&reducedMotion==="no-preference")await p.waitForSelector(".planet[data-live=true]")
    if(name==="home"||name==="demo"){
      await p.waitForFunction(()=>[...document.querySelectorAll(".chapter img")].every(el=>el.complete&&el.naturalWidth>0))
      assert.ok(await p.locator(name==="home"?".report-screen a[data-focus=true]":".report-screen img").isVisible())
    }
    const bounds=name==="home"?[...sizes,[320,568],[844,390],[1920,810],[720,800],[1024,576]]:sizes
    for(const [width,height] of bounds){
      await p.setViewportSize({width,height})
      await p.waitForTimeout(140)
      if(name==="standard"){
        const broken=await p.locator(".command code").evaluateAll(nodes=>nodes.flatMap(code=>{
          const walker=document.createTreeWalker(code,NodeFilter.SHOW_TEXT)
          const split=[]
          while(walker.nextNode()){
            const text=walker.currentNode
            for(const part of text.data.matchAll(/(?:^|\s)(--?[a-z][a-z-]*)/g)){
              const range=new Range()
              const end=part.index+part[0].length
              range.setStart(text,end-part[1].length)
              range.setEnd(text,end)
              if(range.getClientRects().length>1)split.push(part[1])
            }
          }
          return split
        }))
        assert.deepEqual(broken,[],"Command flags split at "+route+" "+width)
      }
      const data=await p.evaluate(()=>{
        const rect=s=>document.querySelector(s).getBoundingClientRect()
        const overlap=(a,b)=>a.left<b.right&&a.right>b.left&&a.top<b.bottom&&a.bottom>b.top
        const overflow=document.documentElement.scrollWidth-innerWidth
        if(!document.querySelector(".hero"))return {overflow}
        const sphere=rect(".planet"),logo=rect(".poster"),headline=rect(".pitch h1")
        const lineHeight=parseFloat(getComputedStyle(document.querySelector(".pitch h1")).lineHeight)
        if(headline.height>lineHeight+1)throw new Error("Slogan wrapped at "+innerWidth+"px, "+document.documentElement.lang)
        return {overflow,clipped:sphere.left<0||sphere.right>innerWidth||logo.bottom>innerHeight+1,
          overlap:overlap(headline,sphere)||overlap(sphere,logo)||overlap(rect(".motion"),rect(".action"))||overlap(rect(".mast"),headline)}
      })
      const result={route,reducedMotion,width,height,...data}
      cases.push(result)
      if(data.overflow||data.overlap||data.clipped)errors.push(result)
      if(reducedMotion==="reduce"||name==="home"){
        const f=dir+"/"+lang+"-"+name+"-"+width+"-"+reducedMotion
        await p.screenshot({path:f+".png",fullPage:reducedMotion==="reduce"})
      }
    }
    assert.deepEqual(videos,[],"No video requests before input")
    if(reducedMotion==="reduce")assert.equal(await p.locator(".planet canvas").count(),0)
  } finally {await p.close()}
}
async function exercise(){
  const page=await open({viewport:{width:1280,height:720}})
  await page.goto(site+"/zh")
  await page.waitForSelector(".planet[data-live=true]")
  await page.locator(".motion").click()
  const hero=await page.locator(".planet").screenshot()
  await page.waitForTimeout(280)
  assert.ok(hero.equals(await page.locator(".planet").screenshot()),"Pause must freeze the frame")
  await page.locator(".motion").click()
  await page.waitForTimeout(350)
  assert.ok(!hero.equals(await page.locator(".planet").screenshot()),"Resume must rotate")
  await page.click(".action")
  await page.waitForURL("**/zh#case")
  await page.locator("#review a").click()
  await page.waitForURL("**/zh#recordings")
  await page.locator(".cues button").nth(2).click()
  assert.match(await page.locator(".footage img").getAttribute("src"),/-130.jpg$/)
  await page.click(".start-film")
  await page.waitForFunction(()=>document.querySelector(".footage video").currentTime>0.15)
  await page.locator(".cues button").nth(3).click()
  await page.waitForFunction(()=>{const el=document.querySelector(".footage video");return el.paused&&!el.seeking&&Math.abs(el.currentTime-4.4)<.03})
  assert.match(await page.locator(".compare-ranks p").innerText(),/6.*14.*第 6/)
  await page.locator(".rank-controls button").nth(1).click()
  assert.match(await page.locator(".compare-ranks p").innerText(),/2.*18.*55/)
  await page.locator(".rank-controls button").last().click()
  assert.match(await page.locator(".compare-ranks p").innerText(),/0.*20.*34/)
  await page.locator("#budget").press("End")
  assert.match(await page.locator(".compare-ranks p").innerText(),/20.*0.*34/)
  for(const a of await page.locator("main a[download]").all()){
    const ev=page.waitForEvent("download")
    await a.click()
    assert.ok((await readFile(await (await ev).path())).equals(await readFile("public"+await a.getAttribute("href"))))
  }
  const preview=page.waitForEvent("popup")
  await page.locator(".ledger a[data-focus=true]").click()
  const desk=await preview
  await desk.waitForSelector("#item")
  assert.match(await desk.locator("#item").innerText(),/^27 /)
  await desk.waitForFunction(()=>{const video=document.querySelector("#film");return video.readyState>=2&&Math.abs(video.currentTime-4.4)<.03})
  await desk.close()
  await page.goto(site+"/zh/demo")
  await page.locator('a[href="#basket-case"]').click()
  await page.locator(".cues button").nth(2).click()
  assert.match(await page.locator(".footage img").getAttribute("src"),/-188.jpg$/)
  for(let i=0;i<4;i++)await page.locator("#budget").press("ArrowLeft")
  assert.match(await page.locator(".compare-ranks p").innerText(),/20.*18/)
  await page.locator(".rank-controls button").last().click()
  assert.match(await page.locator(".compare-ranks p").innerText(),/18.*20/)
  const range=page.locator(".controls input")
  const checkFrame=async (channel,f)=>{
    await page.waitForFunction(([channel,f])=>{
      const videos=[...document.querySelectorAll(".pair video")]
      return videos.length===2&&videos.every((v,i)=>v.src.endsWith("pot-"+channel+"-"+i+".mp4")&&
        v.paused&&v.readyState>=2&&!v.seeking&&Math.floor(v.currentTime*50)===f)
    },[channel,f])
    assert.equal(+await range.inputValue(),f)
  }
  assert.equal(+await range.inputValue(),120)
  assert.deepEqual(await page.locator(".pair figcaption").allTextContents(),["第一次 · 12.40 s","第二次 · 17.00 s"])
  await page.click(".play")
  await page.waitForFunction(()=>+document.querySelector(".controls input").value>125)
  await page.click(".play")
  await checkFrame("right_wrist",+await range.inputValue())
  for(const [i,channel,f] of [[0,"high",70],[2,"high",190],[1,"right_wrist",120]]){
    await page.locator(".choice button").nth(i).click()
    await checkFrame(channel,f)
  }
  for(const [i,channel] of ["high","left_wrist","right_wrist"].entries()){
    await page.locator(".cameras button").nth(i).click()
    await checkFrame(channel,120)
    await page.locator(".step").last().click()
    await checkFrame(channel,121)
    await range.press("ArrowLeft")
    await checkFrame(channel,120)
    await page.locator(".player").screenshot({path:dir+"/"+channel+".png"})
  }
  await range.press("End")
  await checkFrame("right_wrist",229)
  await page.click(".play")
  await page.waitForFunction(()=>+document.querySelector(".controls input").value<100)
  await page.click(".play")
  for(const el of await page.locator("#report .exports a[download], #retest a[download]").all()){
    const pending=page.waitForEvent("download")
    await el.click()
    const file=await (await pending).path()
    assert.ok((await readFile(file)).equals(await readFile("public"+await el.getAttribute("href"))))
  }
  const popup=page.waitForEvent("popup")
  await page.locator("#report .exports a[target]").click()
  const report=await popup
  await report.getByRole("button",{name:"right_wrist",exact:true}).click({timeout:9000})
  assert.ok((await report.innerText("body")).includes("D: f120"))
  await report.close()
  console.log("Two reaches, three cameras, step, seek, pause, replay, report marker and downloads passed.")
  await page.goto(site+"/zh")
  await page.locator(".install button.text-link").click()
  assert.ok(await page.locator("body>dialog[open]").isVisible())
  assert.ok((await page.innerText("dialog")).includes("vlarux screen batch.json"))
  await page.context().grantPermissions([])
  await page.locator("dialog .command button").first().click()
  await page.locator("dialog [role=status]").first().waitFor({state:"visible"})
  assert.match(await page.locator("dialog [role=status]").first().innerText(),/手动/)
  assert.equal(await page.evaluate(()=>getSelection().toString()),'python -m pip install ".[tracking]"')
  await page.keyboard.press("Escape")
  assert.equal(await page.locator("dialog").count(),0)
  await page.context().grantPermissions(["clipboard-write","clipboard-read"])
  await page.locator(".install .command button").click()
  await page.getByText("已复制",{exact:true}).waitFor()
  assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),"vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json -o rerun")
  await page.setViewportSize({width:390,height:844})
  await page.click(".mobile-toggle")
  await page.locator('.mobile-links a[href="/zh/standard"]').click()
  await page.waitForURL("**/zh/standard")
  await page.locator("summary").click()
  assert.equal(await page.locator("details[open] .item").count(),4)
  await page.locator(".vx-preset").last().click()
  assert.ok(await page.locator(".vx-finding").count()>0)
  await page.locator(".foot nav a").first().click()
  await page.waitForURL("**/zh/brand")
  const links=page.locator("a[download]")
  assert.equal(await links.count(),4)
  for(const link of await links.all()){
    const wait=page.waitForEvent("download")
    await link.click()
    const file=await (await wait).path()
    const source=await readFile("public"+await link.getAttribute("href"),"utf8")
    assert.equal(await readFile(file,"utf8"),source)
    assert.match(source,/^<svg /)
  }
  await page.close()
  console.log("Clipboard denied and granted, keyboard, mobile navigation, guide and four SVG downloads passed.")
}
try{
  for(const motion of ["reduce","no-preference"]){
    for(const lang of ["zh","en"]) await Promise.all(["home","demo","standard","brand"].map(n=>layouts(lang,n,motion)))
  }
  const plain=await open({javaScriptEnabled:false,viewport:{width:390,height:844}})
  for(const lang of ["zh","en"])for(const slug of ["","/demo","/standard","/brand"]){
    const route="/"+lang+slug
    await plain.goto(site+route)
    assert.equal(await plain.getAttribute("#root","data-ssr-route"),route)
    assert.ok(await plain.locator("h1").isVisible())
    assert.ok(await plain.locator(".mast nav").isVisible())
    assert.equal(await plain.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0)
  }
  await plain.close()
  console.log("8 clean routes passed with JavaScript disabled")
  console.log(cases.length+" layouts",JSON.stringify(errors))
  await exercise()
  assert.deepEqual(errors,[])
}finally{
  await writeFile(dir+"/browser-report.json",JSON.stringify({cases,errors},null,2))
  await browser.close()
}
