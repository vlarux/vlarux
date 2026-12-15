import {useEffect,useRef,useState} from "react"
import {ArrowDown,ArrowRight,ArrowUpRight,Pause,Play} from "lucide-react"
import {CubeCase} from "../components/CubeCase"
import {Wordmark} from "../components/VlaruxMark"
import {archive,cameraReport,screenCube} from "../lib/cube"
import {archiveBytes} from "../data/cube.json"
import {Command} from "../components/PortalModal"

function Cover({zh}:{zh:boolean}){
  const host=useRef<HTMLDivElement>(null)
  const [paused,setPaused]=useState(false)
  const [failed,setFailed]=useState(false)
  const stop=useRef(false)
  const [started,start]=useState(false)
  function change(value:boolean){
    stop.current=value
    setPaused(value)
    if(!value){start(true);host.current?.dispatchEvent(new Event("resume"))}
  }
  useEffect(()=>{
    const media=matchMedia("(prefers-reduced-motion: reduce)")
    const update=()=>change(media.matches)
    update()
    media.addEventListener("change",update)
    return ()=>media.removeEventListener("change",update)
  },[])
  useEffect(()=>{
    if(!started)return
    const controller=new AbortController()
    const {signal}=controller
    const node=host.current!
    const load=async()=>{
      try{
        const {mountGlobe}=await import("../lib/orbit")
        if(signal.aborted)return
        await mountGlobe(node,"c",signal,()=>stop.current,name=>"/assets/night/"+name)
      }catch(e){
        if(!signal.aborted){setFailed(true);console.warn("Earth rendering unavailable",e)}
      }
    }
    const id=requestAnimationFrame(()=>void load())
    return ()=>{cancelAnimationFrame(id);controller.abort()}
  },[started])
  return <section className="hero" id="cover">
    <div className="artwork" aria-hidden="true">
      <div className="night-plate">
        <img src="/assets/night/night.png" alt="" width="1672" height="941" fetchPriority="high"/>
        <div className="planet" ref={host}/>
      </div>
    </div>
    <div className="pitch" lang={zh?"zh-CN":"en"}>
      <h1>{zh?"记忆，升华机器人":"Memory elevates robots"}</h1>
      <p>{zh?<><span>VLARUX 在本地复查真机录像和夹爪记录。</span><span>它逐条标出可能抓空、掉落或重抓的时刻，</span><span>帮你决定哪些测试值得重跑。</span></>:"Give VLARUX your robot videos and gripper logs. It flags possible misses, drops and retries on your computer so your team can decide what to retest."}</p>
      <a className="action" href="#case">{zh?"看方块掉落的那一刻":"See how it found a drop"}<ArrowDown/></a>
    </div>
    <div className="poster"><Wordmark/></div>
    {!failed&&<button className="motion" aria-label={paused?(zh?"播放地球自转":"Play rotation"):(zh?"暂停地球自转":"Pause rotation")} onClick={()=>change(!paused)}>{paused?<Play/>:<Pause/>}</button>}
  </section>
}

export function HomePage({zh,openCli}:{zh:boolean;openCli:()=>void}){
  const subject=zh?"预约交付前真机复核":"Robot test review"
  const body=zh?"机器人要完成的任务\n\n希望查清的动作或失误\n\n目前使用的测试工具\n":"Task we test\n\nThe motion or failure we want to understand\n\nCurrent evaluation tools\n"
  return <>
    <Cover zh={zh}/>
    <CubeCase zh={zh}/>
    <section className="local" id="local">
      <div className="measure split">
        <div>
          <span className="label">{zh?"开源软件 · Apache 2.0":"Open source · Apache 2.0"}</span>
          <h2>{zh?"带走这 74 次测试。":"Take all 74 runs with you."}</h2>
          <p>{zh?"下载并解压，打开 review.html。点「掉落」，选第 27 条，直接看到 4.40 秒。样例里还有 6 条参考录像、夹爪记录和工位设置，可以在自己的电脑上重跑。":"Unzip the sample and open review.html. Switch to English, select Drops, then 27 to jump to 4.40 seconds. The package includes six reference recordings, gripper logs and the station settings for a local rerun."}</p>
          <a href={archive} download className="text-link">{zh?"下载完整样例":"Download sample"} · {Math.ceil(archiveBytes/1e6)} MB <ArrowRight/></a>
          <a className="text-link" href={"/examples/cube-reference.html"+(zh?"":"?lang=en")} target="_blank" rel="noreferrer">{zh?"试试框选目标":"Try marking a target"}<ArrowUpRight/></a>
        </div>
        <div className="install">
          <p>{zh?"换到自己的工位，先确认镜头能拍清什么。比如这 6 条参考录像里，5 次搬运成功，5 次都能看到方块跟着夹爪移动。":"Before screening a new station, check the view. Of six reference runs here, five succeeded. The block visibly moved with the gripper in all five."}</p>
          <a className="text-link" href={cameraReport(zh)} target="_blank" rel="noreferrer">{zh?"看这 6 条的机位检查":"See the camera check"}<ArrowUpRight/></a>
          <Command code={screenCube} label={zh?"复制筛查命令":"Copy screening command"} done={zh?"已复制":"Copied"} fail={zh?"请手动复制所选命令":"Copy the selected command manually"}/>
          <button className="text-link" onClick={openCli}>{zh?"查看运行方法":"Run locally"}<ArrowUpRight/></button>
          <a className="text-link" href="https://github.com/vlarux/vlarux">{zh?"阅读源代码":"Source code"}<ArrowRight/></a>
        </div>
      </div>
    </section>
    <section id="pilot">
      <div className="measure">
        <span className="label">{zh?"付费服务 · 机器人测试分析":"Paid service · Pre-release review"}</span>
        <h2>{zh?<>交付前，<br/>哪些测试值得再跑一次？</>:"We help you decide what to retest before delivery."}</h2>
        <div className="split">
          <div>
            <p>{zh?"如果方块没到盒口就掉了，再跑一百次也未必知道原因。下一轮得同时记录夹爪什么时候收到松开的指令。我们会把需要记录的信号和拍摄角度写进复测单。":"Repeating a failed transfer a hundred times may still leave one question unanswered. Did the robot get a command to let go? We help your team decide what to record on the next run."}</p>
            <p>{zh?"我们在您的环境里复查一批测试，交付一份带时间点的录像清单和一张写明摆位、通过条件的复测单。团队再跑一轮后，我们会跟进结果，列清哪些问题再次出现。":"We review a batch in your environment. You get a shortlist with timestamps and a retest plan with setup and pass criteria. After one more round, we check which problems came back."}</p>
          </div>
          <div>
            <a className="contact" href={"mailto:hello@vlarux.com?subject="+encodeURIComponent(subject)+"&body="+encodeURIComponent(body)}>hello@vlarux.com <ArrowUpRight/></a>
            <p>{zh?"如果您也在准备验收，欢迎来信简单说说机器人的任务和您最关心的一步。初次联系无需提供录像。我们会先说明能帮上什么忙，以及费用。":"If a review would help, a brief note about the task and the step you’re concerned about is plenty. There’s no need to send footage. We’ll outline what we can check and what it would cost."}</p>
          </div>
        </div>
      </div>
    </section>
  </>
}
