import {useRef, useState} from "react"
import {Download, Play} from "lucide-react"

interface Props {
  zh:boolean
  name:string
  fps:number
  frames:number
  width:number
  height:number
  initial:number
  points:readonly (readonly [number,string,string])[]
  title:string
  alt:string
  label:string
  hint:string
  id:string
}

export function CuePlayer({zh,name,fps,frames,width,height,initial,points,title,alt,label,hint,id}:Props){
  const video=useRef<HTMLVideoElement>(null)
  const [selected,select]=useState(initial)
  const [loaded,load]=useState(false)
  const [error,fail]=useState(false)
  const [time,setTime]=useState(initial/fps)
  const file="/assets/runs/"+name
  function jump(frame:number){
    select(frame)
    video.current?.pause()
    // Seek just inside the frame so rounding cannot select the previous sample.
    if(loaded&&video.current)video.current.currentTime=(frame+.1)/fps
    setTime(frame/fps)
  }
  function play(){
    const el=video.current
    if(!el)return
    if(!el.getAttribute("src"))el.src=file+".mp4"
    load(true)
    el.currentTime=0
    void el.play().catch((e:DOMException)=>{if(e.name!=="AbortError")fail(true)})
  }
  return <section id={id} className="chapter">
    <div className="measure show-run">
      <div className="run-info">
        <span className="label">{label}</span><h2>{title}</h2><p>{hint}</p>
        <div className="cues">{points.map(([frame,cn,en])=><button key={frame} aria-pressed={selected===frame} onClick={()=>jump(frame)}>
          <time>{(frame/fps).toFixed(2)} s</time>{zh?cn:en}
        </button>)}</div>
      </div>
      <figure>
        <div className="footage" style={{aspectRatio:width+"/"+height}}>
          {!loaded&&<img src={file+"-"+selected+".jpg"} alt={alt} width={width} height={height}/>}
          <video controls playsInline preload="none" hidden={!loaded} ref={video} onError={()=>fail(true)} aria-label={label}
            onTimeUpdate={e=>{
              const seconds=e.currentTarget.currentTime
              setTime(seconds)
              select([...points].reverse().find(([f])=>f/fps<=seconds+.0001)?.[0]??0)
            }}/>
        </div>
        <figcaption><button className="text-link start-film" onClick={play}><Play/>{zh?"从头播放原片":"Play from the start"}</button>
          <output>{time.toFixed(2)} / {(frames/fps).toFixed(2)} s</output></figcaption>
        {error&&<a href={file+".mp4"} className="text-link" download>{zh?"浏览器未能播放，下载原片":"Download the video to play locally"}<Download/></a>}
      </figure>
    </div>
  </section>
}
