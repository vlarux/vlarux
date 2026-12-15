import {useState} from "react"
import {ArrowUpRight, Menu, X} from "lucide-react"
import {en} from "./i18n/en"
import {zh as chinese} from "./i18n/zh"
import {HomePage} from "./pages/HomePage"
import {StandardPage} from "./pages/StandardPage"
import {BrandPage} from "./pages/BrandPage"
import {DemoPage} from "./pages/DemoPage"
import {VlaruxMark,Wordmark} from "./components/VlaruxMark"
import {PortalModal,Dialog} from "./components/PortalModal"
import "./styles/tokens.css"
import "./styles/site.css"
import "./styles/story.css"
import "./styles/acceptance.css"

export function resolveRoute(pathname:string) {
  const path=pathname.split("/").filter(Boolean)
  const locale=path[0]==="zh"?"zh":"en"
  const dict=locale==="zh"?chinese:en
  const leaf=path.at(-1)
  const page=leaf==="demo"||leaf==="standard"||leaf==="brand"?leaf:"home"
  return {locale,page,title:dict.meta[`${page}Title`]} as const
}

export function App({initialPath="/"}:{initialPath?:string}){
  const {locale,page}=resolveRoute(typeof window==="undefined"?initialPath:location.pathname)
  const zh=locale==="zh"
  const dict=zh?chinese:en
  const base="/"+locale
  const [open,setOpen]=useState(false)
  const [nav,setNav]=useState(false)
  const language=(zh?"/en":"/zh")+(page==="home"?"":"/"+page)
  const menu=<>
    {page==="home"&&<a href="#report" onClick={()=>setNav(false)}>{zh?"复核报告":"Report"}</a>}
    <a href={base+"/demo"} aria-current={page==="demo"?"page":undefined}>{zh?"更多案例":"More cases"}</a>
    <a href={base+"/standard"} aria-current={page==="standard"?"page":undefined}>{zh?"接入指南":"Quickstart"}</a>
    <a href={page==="home"?"#pilot":base+"#pilot"} onClick={()=>setNav(false)}>{zh?"专业服务":"Services"}</a>
  </>
  const git=<a href="https://github.com/vlarux/vlarux">GitHub <ArrowUpRight/></a>
  return <div className={"night "+page}>
    <a className="skip" href="#main">{zh?"跳至正文":"Skip to content"}</a>
    <header className="mast">
      <a className="signature" href={base} aria-label={zh?"VLARUX 首页":"VLARUX home"}>{page==="home"?<VlaruxMark/>:<Wordmark/>}</a>
      <nav aria-label={zh?"主导航":"Main navigation"}>{menu}</nav>
      <div className="utility">{git}
        <a href={language} hrefLang={zh?"en":"zh"} onClick={e=>{e.currentTarget.hash=location.hash}}>{zh?"EN":"中文"}</a>
        <button className="mobile-toggle" aria-label={zh?"打开菜单":"Open menu"} aria-expanded={nav} onClick={()=>setNav(true)}><Menu/></button>
      </div>
    </header>
    {nav&&<Dialog label={zh?"导航":"Navigation"} close={()=>setNav(false)}>
      <button className="close" onClick={()=>setNav(false)} aria-label={zh?"关闭":"Close"}><X/></button>
      <nav className="mobile-links">{menu}{git}</nav>
    </Dialog>}
    <main id="main">
      {page==="home"&&<HomePage zh={zh} openCli={()=>setOpen(true)}/>}
      {page==="standard"&&<StandardPage dict={dict} onOpenCli={()=>setOpen(true)}/>}
      {page==="demo"&&<DemoPage zh={zh}/>}
      {page==="brand"&&<BrandPage zh={zh}/>}
    </main>
    <footer className="foot">
      <a href={base} aria-label="VLARUX"><Wordmark/></a>
      <nav>
        <a href={base+"/brand"}>{zh?"品牌资源":"Brand assets"}</a>
        <a href={base+"/standard"}>{zh?"文档":"Docs"}</a>{git}
        <a href="mailto:hello@vlarux.com">hello@vlarux.com</a>
      </nav>
      {page==="home"&&<small>{zh?"封面为品牌概念图。地球纹理来自 ":"Cover art. Earth textures adapted from "}<a href="https://www.solarsystemscope.com/textures/">Solar System Scope</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></small>}
    </footer>
    {open&&<PortalModal close={()=>setOpen(false)} copy={dict.modal} example={page==="home"?locale:undefined}/>}
  </div>
}
