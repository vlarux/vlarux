import {useState} from "react"
import {ArrowDown, ArrowUpRight, Download} from "lucide-react"
import facts from "../data/cube.json"
import {CuePlayer} from "./CuePlayer"

const source="https://huggingface.co/datasets/sixpigs1/so100_pick_cube_in_box_error/tree/"+facts.dataset
const labels="https://huggingface.co/datasets/MINT-SJTU/RoboFAC-dataset/tree/"+facts.annotations
const {rows,fps,record,frames}=facts
const flagged=rows.filter(x=>x.fallFrame!==null)
const priority=[...flagged,...rows.filter(x=>x.fallFrame===null)]
const byScore=[...rows].sort((a,b)=>a.scoreRank-b.scoreRank)
const points=[
  [101,"夹爪开始合拢","The gripper starts closing"],
  [118,"方块跟着抬起","The block rises with the hand"],
  [130,"方块还在指间","Still between the fingers"],
  [132,"方块向下掉","The block falls"],
  [140,"方块落在盒外","The block lands outside"]
] as const
const seconds=(frame:number)=>(frame/fps).toFixed(2)
const current=flagged.find(r=>r.id===record)!
const totalErrors=rows.filter(row=>row.graspIssue).length

function Compare({zh}:{zh:boolean}){
  const [sort,change]=useState(0)
  const [budget,setBudget]=useState(flagged.length)
  const modes=[
    {title:zh?"先看掉落":"Drops first",order:priority},
    {title:zh?"先看最长":"Longest first",order:rows},
    {title:zh?"综合评分":"By score",order:byScore}
  ]
  const {order}=modes[sort]
  const found=order.slice(0,budget).filter(r=>r.graspIssue).length
  const rank=order.indexOf(current)+1
  return <section id="evidence" className="chapter">
    <div className="measure split">
      <div>
        <h2>{zh?"只看用时，会错过哪一段？":"What if you only watch the longest runs?"}</h2>
        <p>{zh?"第 27 条只有 8 秒多。按时长排第 55，按综合评分排第 34。团队要查运送途中掉东西，直接点「掉落」，这条就在 6 段录像里。":"Run 27 lasts just over eight seconds. It ranks 55th by duration and 34th by the combined score. Select drops and it’s one of six clips."}</p>
        <p>{zh?"原作者把 74 次测试中的 20 次标为抓取错误。同样看 6 条，先看掉落提示能看到其中 6 次，先看最长的能看到 2 次，按综合评分一次也看不到。":"The dataset authors marked 20 of the 74 runs as grasping errors. Watch six clips and you’ll see six of those errors with drop cues first, two with the longest first, and none with the combined score."}</p>
        <a className="text-link" href="/examples/cube-comparison.csv" download>{zh?"下载逐条对照表":"Download the comparison"}<Download/></a>
      </div>
      <div className="compare-ranks">
        <div className="rank-controls">{modes.map((m,i)=><button key={i} aria-pressed={sort===i} onClick={()=>change(i)}>{m.title}</button>)}</div>
        <div className="cells cube-cells" aria-hidden="true">{order.map((r,i)=><i key={r.id} data-in={i<budget} data-hit={r.graspIssue} data-cube={r===current}/>)}</div>
        <div className="legend">{zh?"每格一次测试。蓝色是选中的抓取错误，带圆点的是第 27 条。":"One square per run. Blue marks selected grasping errors. The dot marks run 27."}</div>
        <label htmlFor="budget">{zh?"先看多少条":"Runs to review"}<output>{budget} / {rows.length}</output></label>
        <input id="budget" type="range" min="1" max={rows.length} value={budget} onChange={e=>setBudget(+e.target.value)}/>
        <p aria-live="polite">{zh?"找到 "+found+" 次抓取错误，漏掉 "+(totalErrors-found)+" 次。第 27 条排第 "+rank+"。":found+" grasping errors found, "+(totalErrors-found)+" missed. Run 27 ranks "+rank+"."}</p>
        <small className="legend">{zh?"先看掉落提示，其余按时长排。这里只比较这一批，实际验收还要查完已知失败记录。":"Drop cues come first, then the longest runs. This comparison is for this batch. The review desk still requires all known failures."}</small>
      </div>
    </div>
  </section>
}

export function CubeCase({zh}:{zh:boolean}){
  const desk="/examples/cube-review.html?event=fall"+(zh?"":"&lang=en")+"#"
  return <>
    <section className="paper chapter" id="case">
      <div className="measure">
        <a className="source" href={source}>SO-100 · {zh?"真机测试 27":"Run 27"} <ArrowUpRight/></a>
        <div className="story-intro split">
          <h2>{zh?<>方块抓起来了。<br/>怎么没进盒子？</>:"The arm picked up the block. Why didn’t it reach the box?"}</h2>
          <p>{zh?"机械臂要把红色方块放进纸盒。任务记录只告诉你这次失败了。看这两帧。不到一秒，方块从夹爪里掉到了桌上。":"The arm has one job. Put the red block in the cardboard box. The test log says it failed. These two frames show what happened in less than a second."}</p>
        </div>
        <div className="outcomes">{[118,140].map((f,i)=>{
          const caption=zh?(i?"方块落在纸盒外。":"方块跟着夹爪离开了桌面。"):(i?"The block lands outside the box.":"The block lifts off the table.")
          return <figure key={f}><img src={"/assets/runs/cube-27-"+f+".jpg"} width="640" height="480" alt={caption}/>
            <figcaption>{caption}<time>{seconds(f)} s</time></figcaption></figure>
        })}</div>
      </div>
    </section>
    <section id="review" className="chapter"><div className="measure split">
      <div><span className="label">{zh?"第 27 条 · VLARUX 标出的掉落时刻":"Run 27 · drop cue from VLARUX"}</span>
        <div className="timestamp">{seconds(current.fallFrame!)} <small>s</small></div></div>
      <div>
        <h2>{zh?"74 次测试，先看这 6 段。":"74 runs. Six clips to check first."}</h2>
        <p>{zh?"我们在一张参考画面上框出方块和夹爪。VLARUX 逐段对照录像和夹爪开合记录，找出方块跟着抬起、随后突然下落的时刻。6 条有这个迹象。第 27 条就是其中一次。":"We marked the block and the gripper once in a reference frame. VLARUX checked the video against gripper readings for each run. In six, it saw a lift followed by a sudden descent. We picked run 27 to show you."}</p>
        <a className="text-link" href="#recordings">{zh?"慢慢看这半秒":"Inspect the half second"}<ArrowDown/></a>
      </div>
    </div></section>
    <CuePlayer zh={zh} name="cube-27" id="recordings" fps={fps} frames={frames} width={640} height={480} initial={132}
      points={points} label={zh?"第 27 条 · 侧面相机 · 每秒 30 帧":"Run 27 · side view · 30 fps"}
      title={zh?"盯住红色方块。":"Watch the red block."}
      alt={zh?"红色方块在白色夹爪下方，纸盒在左边":"Red block below the white gripper, box on the left"}
      hint={zh?"点时间切换画面。夹爪还在上面，方块已经落向桌面。它甚至还没到盒口。":"Select a time. The fingers are still up in the air as the block falls, short of the box."}/>
    <Compare zh={zh}/>
    <section id="report" className="chapter paper"><div className="measure split">
      <div>
        <h2>{zh?"亲眼核对这 6 段。":"Open any clip at the flagged moment."}</h2>
        <p>{zh?"这 6 条都有下落迹象。是放早了，还是没夹稳？两位工程师各自看原片、记下判断，负责人再核对分歧，决定哪些要重测。":"All six clips show a possible drop. Did the fingers open early, or did the block slip? Two engineers inspect the footage independently. A lead resolves disagreements and chooses retests."}</p>
        <p>{zh?"另有 9 条，软件没看清完整动作。验收时要单独核对。":"In nine other runs the tracker couldn’t follow a complete movement. Review these separately."}</p>
        <div className="exports"><a className="text-link" href={desk+"27"} target="_blank" rel="noreferrer">{zh?"打开第 27 条":"Review run 27"}<ArrowUpRight/></a></div>
      </div>
      <div className="report-screen ledger">
        <div><strong>{zh?"疑似掉落":"Possible drops"}</strong><span>{flagged.length} / {rows.length}</span></div>
        <div><span>{zh?"测试编号":"Run"}</span><span>{zh?"下落时刻":"Drop cue"}</span><span>{zh?"片长":"Duration"}</span></div>
        {flagged.map(x=><a key={x.id} href={desk+x.id} target="_blank" rel="noreferrer" data-focus={x===current}><span>{x.id}</span><span>{seconds(x.fallFrame!)} s</span><span>{x.seconds.toFixed(2)} s <ArrowUpRight/></span></a>)}
      </div>
    </div></section>
    <section id="retest" className="chapter"><div className="measure split">
      <div>
        <h2>{zh?"是机器人主动松手吗？":"Did the arm get a command to let go?"}</h2>
        <p>{zh?"把方块和盒子放回原位，再跑一次。这次把张开夹爪的指令也录下来。方块掉落前，控制器已经让手松开了吗？这个答案决定下一步先查控制程序，还是先查夹爪。":"Repeat the setup and record the command to open the gripper. Did it arrive before the block fell? That tells the team whether to check the control program or the grip first."}</p>
        <a className="text-link" href="/examples/cube-retest.md" download>{zh?"下载第 27 条复测单":"Download the retest plan"}<Download/></a>
      </div>
      <div>
        <h2>{zh?"换了版本，问题还在吗？":"Did the fix hold up?"}</h2>
        <p>{zh?"约好这次怎样才算通过。一次夹起，途中不掉，到了盒口再松开。两个版本照同样的条件跑，VLARUX 对照两轮裁决，列出复发和还没测够的项目。":"Agree on a pass. One pickup, no loss on the way, release over the box. Run both versions under the same conditions. VLARUX compares the decisions and lists recurring issues and missing tests."}</p>
        <details><summary>{zh?"这批数据怎么算的":"How we counted"}</summary>
          <p>{zh?"80 段真机录像中，6 段做参考，余下 74 段全部计入，其中 59 次任务失败。抓取错误取自原作者的故障分类，和掉落提示分开统计。筛选方法在看过这批录像后选定。":"Of 80 real runs, six serve as references. We include all 74 others, including 59 task failures. Grasping errors come from the original failure labels. Drops are software cues. We chose this filter after inspecting the batch."}</p>
          <p>{zh?"样例使用适合浏览器播放的转码录像。第 27 条的提示时间不变，另两条相差两帧。":"The sample uses browser-compatible video. The cue for run 27 is unchanged. Two other cues moved by two frames."}</p>
          <div className="exports"><a className="text-link" href={source}>SO-100</a><a className="text-link" href={labels}>RoboFAC</a><a className="text-link" href="/examples/cube-sources.txt">{zh?"来源与许可":"Credits"}</a></div>
        </details>
      </div>
    </div></section>
  </>
}
