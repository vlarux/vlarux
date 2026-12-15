import {useEffect,useRef,useState,type ReactNode} from "react"
import {createPortal} from "react-dom"
import {Check,Copy,X} from "lucide-react"
import {archive,installTracking,screenCube} from "../lib/cube"
import type {Dict} from "../i18n/en"

export function Dialog({label,close,children}:{label:string;close:()=>void;children:ReactNode}){
  const modal=useRef<HTMLDialogElement>(null)
  useEffect(()=>{
    const node=modal.current!
    node.showModal()
    return ()=>node.close()
  },[])
  return createPortal(<dialog ref={modal} aria-label={label} onCancel={close}
    onClick={e=>{if(e.target===e.currentTarget)close()}}><div className="sheet">{children}</div></dialog>,document.body)
}
export function Command({code,label,done,fail}:{code:string;label:string;done:string;fail:string}){
  const [status,set]=useState("")
  const input=useRef<HTMLElement>(null)
  useEffect(()=>{
    if(status!==done)return
    const timer=setTimeout(()=>set(""),1800)
    return ()=>clearTimeout(timer)
  },[status,done])
  async function copy(){
    try{
      await navigator.clipboard.writeText(code)
      set(done)
    }catch{
      const text=document.createRange()
      text.selectNodeContents(input.current!)
      const selected=window.getSelection()
      selected?.removeAllRanges()
      selected?.addRange(text)
      set(fail)
    }
  }
  return <div className="command">
    <code ref={input}>{code.split(/(\B--?[a-z][\w-]*)/g).map((part,i)=>i%2?<span key={i}>{part}</span>:part)}</code><button onClick={copy} aria-label={label} title={label}>{status===done?<Check/>:<Copy/>}</button>
    <span role="status">{status}</span>
  </div>
}
export function PortalModal({close,copy,example}:{close:()=>void;copy:Dict["modal"];example?:"zh"|"en"}){
  const zh=example==="zh"
  const title=example?(zh?"在本机复查 74 次测试":"Review 74 runs locally"):copy.title
  const commands=example?[
    {label:zh?"从 GitHub 下载项目，在源码目录安装跟踪版。":"Install tracking from a GitHub source checkout.",code:installTracking},
    {label:zh?"在解压后的样例目录生成新报告":"Run in the unzipped sample folder",code:screenCube},
    {label:zh?"负责人导出 panel.json 后生成复测单":"After exporting panel.json from the review desk",code:"vlarux decide report.json panel.json -o decision"}
  ]:copy.commands
  return <Dialog label={title} close={close}>
    <button className="close" aria-label={copy.closeLabel} onClick={close}><X/></button>
    <h2>{title}</h2>
    {example?<p>{zh?"直接看报告无需安装。解压后打开 review.html 即可。":"No installation is needed to open review.html. "}<a href={archive} download>{zh?"下载样例":"Download sample"}</a></p>:<p>{copy.subtitle}</p>}
    {commands.map(item=><section key={item.code}><h3>{item.label}</h3>
      <Command label={copy.copyLabel} code={item.code} done={copy.copiedLabel} fail={copy.failedLabel}/>
    </section>)}
  </Dialog>
}
