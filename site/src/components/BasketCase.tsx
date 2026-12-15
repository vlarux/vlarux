import {useState} from "react"
import {ArrowDown, ArrowUpRight, Download} from "lucide-react"
import {CuePlayer} from "./CuePlayer"
import rows from "../data/basket.json"

const origin="https://huggingface.co/datasets/armnet/armnetbench_v01_lerobot_so101"
const points=[
  [60,"夹爪合上","The fingers close"],
  [94,"空手到了篮子上方","An empty hand over the basket"],
  [188,"第二次拿到了","The box moves on the second try"],
  [228,"药盒进了篮子","The box lands in the basket"]
] as const
const still=(frame:number)=>"/assets/runs/basket-1743-"+frame+".jpg"
function Compare({zh}:{zh:boolean}){
  const [signal,setSignal]=useState(true)
  const [size,setSize]=useState(25)
  const ranking=[...rows].sort((a,b)=>signal?a.signal-b.signal:a.time-b.time)
  const subset=ranking.slice(0,size)
  const hits=subset.filter(x=>x.review==="retry").length
  const elapsed=Math.round(subset.reduce((s,x)=>s+x.duration,0))
  const other=rows.filter(x=>(signal?x.time:x.signal)<=size&&x.review==="retry").length
  const duration=Math.floor(elapsed/60)+":"+String(elapsed%60).padStart(2,"0")
  return <section id="basket-evidence" className="chapter">
    <div className="measure split">
      <div>
        <h2>{zh?"只看用时，够吗？":"Why not just watch the slowest runs?"}</h2>
        <p>{zh?"把 100 条录像看完要 14 分 55 秒。按动作先看 25 条，只需播放 5 分 43 秒。抽帧时发现的 21 条疑似重试，都在里面。":"All 100 recordings run for 14 min 55 s. The first 25 by gripper motion run for 5 min 43 s and include all 21 possible retries seen in sampled frames."}</p>
        <p>{zh?"先看最慢的 25 条，也能找齐。把滑块拉到 21 条，看看两种方法各漏掉几条。实际验收时，团队还会抽查排在后面的录像。":"The 25 slowest runs also include all 21. Move the slider to 21 to see what each method misses. The review queue also includes spot checks beyond the shortlist."}</p>
        <a className="text-link" href="/examples/basket-queue.csv" download>{zh?"下载全部排序":"Download both rankings"}<Download/></a>
      </div>
      <div className="compare-ranks">
        <div className="rank-controls">
          <button aria-pressed={signal} onClick={()=>setSignal(true)}>{zh?"按夹爪动作优先":"Gripper first"}</button>
          <button aria-pressed={!signal} onClick={()=>setSignal(false)}>{zh?"按用时优先":"Longest first"}</button>
        </div>
        <div className="cells" aria-hidden="true">{ranking.map((x,i)=><i key={x.id} data-in={i<size} data-hit={x.review==="retry"}/>)}</div>
        <div className="legend">{zh?"每格一条录像。亮蓝色表示选中的疑似重试。":"One square per recording. Bright blue marks selected possible retries."}</div>
        <label htmlFor="budget">{zh?"先看多少条":"Review budget"}<output>{size} / 100</output></label>
        <input id="budget" type="range" value={size} min="1" max="100" onChange={e=>setSize(+e.target.value)}/>
        <p aria-live="polite">{zh?"包含 "+hits+" 条疑似重试，另一种排序包含 "+other+" 条。所选录像共 "+duration+"。":hits+" possible retries included, versus "+other+" with the other ranking. Playback time "+duration+"."}</p>
      </div>
    </div>
  </section>
}
export function BasketCase({zh}:{zh:boolean}){
  return <>
    <section className="paper chapter" id="basket-case">
      <div className="measure">
        <a className="source" href={origin}>ArmnetBench · SO-101 <ArrowUpRight/></a>
        <div className="story-intro split">
          <h2>{zh?<>100 条记录都写着成功。<br/>每次都一把抓稳了吗？</>:"100 successes. How many took a second try?"}</h2>
          <p>{zh?"任务很简单。把一盒眼药水从白色台架放进左边的篮子。我们从公开的真机实验里取了 100 条标为成功的记录，逐条抽帧看过，发现 21 条有重试的迹象。":"Move a box of eye drops from the stand to the basket. We sampled frames from 100 real robot runs marked successful. In 21, the arm appeared to try again."}</p>
        </div>
        <div className="outcomes">{[94,188].map((f,i)=><figure key={f}>
          <img src={still(f)} width="1024" height="576" alt={zh?(i?"第二次夹着药盒":"第一次空手到达"):(i?"Carrying the box":"Empty gripper")}/>
          <figcaption>{zh?(i?"第二次，夹住了药盒。":"第一次，夹爪是空的。"):(i?"Second trip, box in hand.":"First trip, empty-handed.")}
            <time>1743 · {(f/20).toFixed(2)} s</time></figcaption>
        </figure>)}</div>
      </div>
    </section>
    <section id="basket-review" className="chapter"><div className="measure split">
      <div><span className="label">{zh?"第 1743 号测试 · 程序标出的时刻":"Run 1743 · flagged moment"}</span><div className="timestamp">3.00 <small>s</small></div></div>
      <div><h2>{zh?"不用从第一秒找起。":"Skip to the first clue."}</h2>
        <p>{zh?"VLARUX 读了这 100 条记录里的夹爪动作，优先列出 25 条。第 1743 号排在第 17 位。第 3 秒，手指几乎合到底了，随后又张开。":"VLARUX checked the gripper movements in all 100 runs and put 25 first. Run 1743 ranked 17th. Three seconds in, the fingers closed almost completely, then opened again."}</p>
        <a className="text-link" href="#basket-recordings">{zh?"看这一次怎么抓的":"Inspect the recording"}<ArrowDown/></a>
      </div>
    </div></section>
    <CuePlayer zh={zh} id="basket-recordings" name="basket-1743" fps={20} frames={237} width={1024} height={576} initial={94}
      points={points} label="ArmnetBench · SO-101 · 1743"
      title={zh?"手到了，盒子没到。":"The hand moved. The box stayed put."}
      alt={zh?"机械臂把眼药水从白色台架移到透明篮子":"Robot transferring a box from a white stand to a basket"}
      hint={zh?"看左边的篮子。夹爪第一次到达时，里面什么也没有。再看右边，药盒还在白色台架上。":"Look above the basket on the left. The gripper is empty. The box is still on the white stand on the right."}/><Compare zh={zh}/>
    <section id="basket-report" className="chapter paper"><div className="measure split">
      <div><h2>{zh?"两人复核，负责人裁决。":"Settle a disagreement on the same footage."}</h2>
        <p>{zh?"两位工程师独立判断，分别留下时间和依据。负责人看完双方意见，决定哪些要重测。原始记录里有人接手、测试超时或数据重复，也会单独列出。":"Two reviewers record their observations independently. A lead settles disagreements and selects retests. Logged takeovers, missed deadlines and duplicate sources are listed separately."}</p>
        <div className="exports"><a href="/examples/basket-100.zip" download className="text-link">{zh?"下载 100 条原片和报告":"Download 100 runs and report"}<Download/></a><a className="text-link" href={"/examples/basket-review.html#"+1743} target="_blank" rel="noreferrer">{zh?"打开复核工作台":"Open review desk (Chinese)"}<ArrowUpRight/></a></div>
      </div>
      <div className="report-screen ledger">
        <div><strong>{zh?"优先复查":"Review first"}</strong><span>{zh?"录像合计 5 分 43 秒":"5 min 43 s of footage"}</span></div>
        <div><span>{zh?"记录编号":"Recording"}</span><span>{zh?"动作提示":"First signal"}</span><span>{zh?"用时":"Duration"}</span></div>
        {rows.filter(x=>x.signal>=15&&x.signal<=19).map(x=><a key={x.id} href={"/examples/basket-review.html#"+x.id} target="_blank" rel="noreferrer" data-focus={x.id==="1743"}><span>{x.signal} / {x.id}</span><span>{x.event?.toFixed(2)??"–"} s</span><span>{x.duration.toFixed(2)} s <ArrowUpRight/></span></a>)}
      </div>
    </div></section>
    <section id="basket-retest" className="chapter"><div className="measure split">
      <div><h2>{zh?"下一轮，挪一挪药盒。":"Next time, move the box."}</h2>
        <p>{zh?"固定相机和光照，把盒子分别放在左、中、右三个位置。每次都看盒子有没有跟着手一起离开台架。没拿到时，机械臂还会不会往篮子走？":"Keep the camera and lighting fixed. Try three box positions. Does the box leave the stand with the hand? If it stays behind, does the arm still travel to the basket?"}</p>
        <a className="text-link" href="/examples/retest-1743.md" download>{zh?"下载这次的复测单":"Download the retest plan (Chinese)"}<Download/></a>
      </div><div><h2>{zh?"换了版本，照原样再测。":"Change the version. Keep the test."}</h2>
        <p>{zh?"用同样的摆位、时限和接管要求再测一次。VLARUX 对照前后两批记录，列出哪些问题又出现了，哪些位置还没测够。":"Repeat the same setup, time limit and takeover rules. VLARUX checks the new evidence against the previous review and lists recurring problems and missing runs."}</p>
        <details><summary>{zh?"这批数字怎么算的":"How we counted"}</summary><p>{zh?"排除遥操作示范后，选取 100 条成功装篮记录。由同一 AI 助手逐条检查腕部录像抽帧，21 条有重试迹象，1 条看不清。规则曾在本批数据上开发。截图和录像来自 armnet，已按原时间点截取。":"We excluded teleoperation. One AI assistant inspected sampled wrist frames, identifying 21 possible retries and one unclear run. This batch informed rule development. Camera footage was trimmed from armnet recordings."} <a className="text-link" href={origin}>ArmnetBench</a> · <a href="/examples/armnet-license.txt">Apache 2.0</a></p></details>
      </div>
    </div></section>
  </>
}
