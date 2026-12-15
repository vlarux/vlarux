import {useEffect, useRef, useState} from "react"
import { ArrowUpRight, Pause, Play, StepBack, StepForward } from "lucide-react"

import pot from "../data/pot.json"

type Language={zh:boolean}
const max=pot.frames-1
const seconds=(frame:number)=>(frame/pot.fps).toFixed(2)
export const clipTime=seconds(pot.marker)
const originalTime=(i:number,frame:number)=>seconds(pot.starts[i]+frame)
const reach=(i:number,zh:boolean)=>zh?(i?"第二次":"第一次"):(i?"Second reach":"First reach")
const right=pot.channels.indexOf("right_wrist")

export function RunViewer({zh}:Language){
  const refs=useRef<HTMLVideoElement[]>([])
  const [camera,setCamera]=useState(right)
  const [frame,setFrame]=useState(pot.marker)
  const [active,load]=useState(false)
  const [state,setState]=useState<"paused"|"loading"|"playing"|"error">("paused")
  const counter=useRef(0)
  const position=useRef(pot.marker)
  const wanted=useRef(false)
  const region=useRef<HTMLDivElement>(null)
  const channel=pot.channels[camera]
  const labels=zh?["正面","左手","右手"]:["Front","Left wrist","Right wrist"]
  const clock=(f:number)=>(f+.1)/pot.fps
  const isPlaying=state==="playing"
  const visible=useRef(true)
  const moments=[
    {frame:70,camera:0,text:zh?"伸手":"Reach"},
    {frame:pot.marker,camera:right,text:zh?"软件标记":"VLARUX marker"},
    {frame:pot.lift,camera:0,text:zh?"抬手":"Lift"}
  ]

  function stop(at=position.current){
    counter.current++
    wanted.current=false
    position.current=Math.max(0,Math.min(max,at))
    setFrame(position.current)
    setState("paused")
    for(const el of refs.current){
      el.pause()
      if(el.readyState>=1)el.currentTime=clock(position.current)
    }
  }
  function seek(to:number,angle=camera){
    stop(to)
    setCamera(angle)
    load(true)
  }
  function ready(){
    if(!wanted.current||!visible.current||refs.current.length!==2||
      refs.current.some(v=>v.readyState<2||v.seeking))return
    wanted.current=false
    const token=counter.current
    Promise.all(refs.current.map(el=>el.play())).then(()=>{
      if(token===counter.current)setState("playing")
    }).catch(()=>{
      if(token===counter.current){stop();setState("error")}
    })
  }
  function toggle(){
    if(state==="loading"||isPlaying){stop();return}
    if(position.current===max)stop(0)
    load(true)
    wanted.current=true
    setState("loading")
    ready()
  }
  useEffect(()=>{
    if(!isPlaying)return
    let id=0
    const loop=()=>{
      const [first,second]=refs.current
      if(!first||!second)return
      const f=Math.floor(first.currentTime*pot.fps)
      if(f>=max||first.ended||second.ended){stop(max);return}
      if(!second.seeking && Math.abs(second.currentTime-first.currentTime)>1.5/pot.fps)
        second.currentTime=first.currentTime
      position.current=f
      setFrame(f)
      id=requestAnimationFrame(loop)
    }
    id=requestAnimationFrame(loop)
    return ()=>cancelAnimationFrame(id)
  },[isPlaying])
  useEffect(()=>{
    const parent=region.current!
    const watch=new IntersectionObserver(([e])=>{
      visible.current=e.isIntersecting
      if(visible.current)ready()
      if(!visible.current&&(wanted.current||refs.current.some(el=>!el.paused)))stop()
    })
    watch.observe(parent)
    const onHide=()=>{if(document.hidden)stop()}
    document.addEventListener("visibilitychange",onHide)
    return ()=>{counter.current++;watch.disconnect();document.removeEventListener("visibilitychange",onHide)}
  },[])
  return <section id="recordings" className="recordings" aria-label={zh?"真机回放":"Robot recordings"}>
    <div className="measure" ref={region}>
      <div className="record-head">
        <div>
          <span className="label">Mobile ALOHA · {zh?"第 66 号录像":"Recording 66"}</span>
          <h2>{zh?"端锅时，看机器人的右手":"Watch the right gripper close"}</h2>
        </div>
        <div className="choice" role="group" aria-label={zh?"查看关键动作":"Jump to a moment"}>
          {moments.map(m=><button key={m.frame} aria-pressed={frame===m.frame&&camera===m.camera} onClick={()=>seek(m.frame,m.camera)}>{m.text}</button>)}
        </div>
      </div>
    <div className="player">
    <div className="pair">
      {pot.starts.map((start,i)=>{
        const path="/assets/runs/pot-"+channel+"-"+i
        return <figure key={path}>
          <video muted playsInline poster={path+".jpg"} src={active?path+".mp4":undefined}
            ref={v=>{if(v)refs.current[i]=v}} preload={active?"auto":"none"}
            onLoadedMetadata={e=>{e.currentTarget.currentTime=clock(position.current)}}
            onSeeked={ready} onCanPlay={ready}
            onError={()=>{stop();setState("error")}}
            aria-label={reach(i,zh)+" · "+labels[camera]}/>
          <figcaption>{reach(i,zh)} · {seconds(start+frame)} s</figcaption>
        </figure>
      })}
    </div>
    <div className="controls">
      <button className="play" aria-label={isPlaying||state==="loading"?(zh?"暂停":"Pause"):(zh?"播放":"Play")} onClick={toggle} disabled={state==="error"}>
        {isPlaying||state==="loading"?<Pause/>:<Play/>}
      </button>
      <button className="step" aria-label={zh?"上一帧":"Previous frame"} onClick={()=>seek(frame-1)}><StepBack/></button>
      <input type="range" min={0} max={max} value={frame} step="1" aria-label={zh?"片段进度":"Clip position"} aria-valuetext={seconds(frame)+" s"} onChange={e=>seek(+e.currentTarget.value)}/>
      <button className="step" aria-label={zh?"下一帧":"Next frame"} onClick={()=>seek(frame+1)}><StepForward/></button>
      <output>{seconds(frame)} s</output>
      <div className="cameras" role="group" aria-label={zh?"选择机位":"Camera"}>
        {labels.map((label,i)=><button key={label} aria-pressed={camera===i} onClick={()=>seek(position.current,i)}>{label}</button>)}
      </div>
    </div>
    {state==="loading"&&<p role="status">{zh?"正在载入两段录像…":"Loading both clips…"}</p>}
    {state==="error"&&<p role="alert">{zh?"录像加载失败，请切换机位或查看原始数据。":"Could not load both clips. Change cameras or open the source dataset."}</p>}
    <div className="record-notes">
      <p>{zh?<>第一次伸手时，锅把还在右手外面。第二次，锅把就在两指之间。画面左下角是原片时间。</>:<>At {originalTime(0,pot.marker)} s in the original recording the handle is still outside the fingers. At {originalTime(1,pot.marker)} s on the second reach, it’s between them.</>}</p>
      <a className="text-link" href={pot.source}>{zh?"原始数据":"Source dataset"}<ArrowUpRight/></a>
    </div>
    </div>
    </div>
  </section>
}
