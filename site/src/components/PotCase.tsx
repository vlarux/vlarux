import {ArrowDown,ArrowUpRight,Download} from "lucide-react"
import pot from "../data/pot.json"
import {clipTime,RunViewer} from "./RunViewer"

type Props={zh:boolean}
const report="/examples/pot-66.html"
const duration=(pot.frames/pot.fps).toFixed(1)

function Story({zh}:Props){
  const captions=zh?["第一次，锅还在台面上","第二次，锅离开了台面"]:["First reach, the pot stays put","Second reach, the pot lifts"]
  return <section id="case" className="paper chapter">
    <div className="measure">
      <div className="split story-intro">
        <div>
          <a className="source" href={pot.source}>{zh?"真机录像":"Robot footage"} · Mobile ALOHA · #{pot.episode} <ArrowUpRight/></a>
          <h2>{zh?<>锅端起来了。<br/>机器人伸了两次手。</>:<>The robot lifted the pot.<br/>It took two tries.</>}</h2>
        </div>
        <div>
          <p>{zh?"这台机器人要把台面上的锅放进橱柜。第一次，它两手一合，空着手抬了起来。几秒后，它又伸手，这次端起了锅。":"The robot’s job is to put a pot in a cupboard. The first time it reaches out, its hands come back empty. A few seconds later, it lifts the pot."}</p>
          <p>{zh?"只看结果，锅确实端起来了。要查清第一次怎么抓空的，工程师得在三个机位的录像里找到手指合拢的那一刻，再对上机器人当时的动作记录。":"The final lift hides a retry. To see how the robot missed, an engineer has to find the moment the fingers closed across three camera feeds and match it to the sensor readings."}</p>
        </div>
      </div>
      <div className="outcomes">{captions.map((text,i)=><figure key={text}>
        <img src={"/assets/runs/detail-pot-high-"+i+".jpg"} alt={text} width="640" height="480" fetchPriority="low"/>
        <figcaption>{text}<time dateTime={"PT"+(pot.starts[i]+pot.lift)/pot.fps+"S"}>{((pot.starts[i]+pot.lift)/pot.fps).toFixed(2)} s</time></figcaption>
      </figure>)}</div>
    </div>
  </section>
}

function Marker({zh}:Props){
  return <section id="review" className="chapter">
    <div className="measure split">
      <div>
        <span className="label">{zh?"VLARUX 在两段回放里标出的位置":"VLARUX replay marker"}</span>
        <div className="timestamp">{clipTime}<small>{zh?" 秒":" s"}</small></div>
      </div>
      <div>
        <h2>{zh?"两次抓取，差在哪儿？":"Start where the fingers close"}</h2>
        <p>{zh?`我们从同一条记录里选出两次伸手的片段，每段 ${duration} 秒。每段都有三个机位的录像，还有传感器记下的手指开合幅度。`:`We took two ${duration}-second clips from the same recording and gave VLARUX the footage from three cameras and the robot’s gripper readings.`}</p>
        <p>{zh?`VLARUX 逐帧对比两次抓取，发现从第 ${clipTime} 秒起，两次手指张开的幅度有了明显差别。它把两段录像停在这一刻。你切到哪个机位，都能看到同一瞬间。`:`VLARUX compared both sets of readings frame by frame. At ${clipTime} seconds into the clips, the gripper openings began to differ consistently. That’s where the report opens.`}</p>
        <a className="text-link" href="#recordings">{zh?"看两次抓取的区别":"Compare both grasps"}<ArrowDown/></a>
      </div>
    </div>
  </section>
}

function Evidence({zh}:Props){
  const labels=zh?["第一次","第二次"]:["First reach","Second reach"]
  const x=(i:number)=>i/(pot.frames-1)*600
  const y=(v:number)=>178-v*156
  return <section className="chapter" id="evidence">
    <div className="measure split">
      <div>
        <h2>{zh?<>手指合上了，<br/>锅把还在外面。</>:"The fingers closed on air."}</h2>
        <p>{zh?"再往后看 0.2 秒。第一次，右手的两根手指几乎碰到了一起。第二次，两根手指夹住了锅把。右手的传感器也记下了这个差别。":"Go forward another 0.2 seconds. On the first reach the fingers nearly touch. On the second, the handle holds them apart. The sensor in the right gripper records the same difference."}</p>
        <div className="closeups">{labels.map((label,i)=><figure key={label}>
          <img src={"/assets/runs/detail-pot-right_wrist-"+i+".jpg"} width="640" height="480" alt={zh?label+"合手时的右腕画面":label+", right wrist"} fetchPriority="low"/>
          <figcaption>{label} · {((pot.starts[i]+pot.contact)/pot.fps).toFixed(2)} s</figcaption>
        </figure>)}</div>
      </div>
      <figure className="trace">
        <h3>{zh?"右手两指之间的距离":"How far apart are the fingers?"}</h3>
        <p>{zh?"线越低，手指合得越紧。":"A lower line means the fingers are closer together."}</p>
        <div className="plot">
          <span style={{left:pot.marker/(pot.frames-1)*100+"%"}}>{zh?"软件标记":"Marker"} · {clipTime} s</span>
          <svg viewBox="0 0 600 200" role="img" aria-label={zh?"第一次手指几乎合拢，第二次手指之间留有空隙。":"The first grasp closes more tightly than the second."}>
            <line x1={x(pot.marker)} x2={x(pot.marker)} y1="0" y2="200"/>
            {pot.right.map((values,i)=><polyline key={i} points={values.map((v,j)=>x(j).toFixed(2)+","+y(v).toFixed(2)).join(" ")}/>)}
          </svg>
          <div><span>0 s</span><span>{duration} s</span></div>
        </div>
        <figcaption>{labels.map(label=><span key={label}>{label}</span>)}</figcaption>
      </figure>
    </div>
  </section>
}

function Report({zh}:Props){
  return <section className="paper chapter" id="report">
    <div className="measure split">
      <div>
        <span className="label">Mobile ALOHA · #{pot.episode}</span>
        <h2>{zh?"把这一刻发给同事":"Send a teammate straight to the grasp"}</h2>
        <p>{zh?"VLARUX 把两次抓取的录像、手指开合曲线和时间标记存成一个文件。把它发给同事，对方用浏览器打开，就能从你看到的那一帧接着查。":"VLARUX puts both reaches, the gripper readings and the marker into one report. A teammate can open it in a browser and start from the same frame."}</p>
        <p>{zh?"打开这份报告，选「right_wrist」看右手。按播放键，曲线上的指针会跟着录像一起走。":"Open the report and select “right_wrist”. Press Play to follow the gripper readings alongside the video."}</p>
        <div className="exports">
          <a href={report} className="text-link" target="_blank" rel="noopener">{zh?"打开端锅报告":"Open the report"}<ArrowUpRight/></a>
          <a href={report} className="text-link" download>{zh?"下载离线报告":"Download offline"}<Download/></a>
        </div>
      </div>
      <a href={report} className="report-screen" target="_blank" rel="noopener">
        <img src="/assets/runs/pot-report.jpg" width="1440" height="936" fetchPriority="low" alt={zh?"打开 VLARUX 实际生成的报告，查看两次抓取和开合曲线":"Open the VLARUX report with both recordings and gripper traces"}/>
      </a>
    </div>
  </section>
}

export function PotCase({zh,full=false}:Props & {full?:boolean}){
  return <>
    {!full&&<Story zh={zh}/>}
    {!full&&<Marker zh={zh}/>}
    <RunViewer zh={zh}/>
    <Evidence zh={zh}/>
    <Report zh={zh}/>
    <section id="retest" className="chapter">
      <div className="measure split">
        <div>
          <span className="label">{zh?"工程师的复测建议":"Suggested follow-up test"}</span>
          <h2>{zh?<>下次再测，<br/>第一下能抓稳吗？</>:"Next, test the first grasp."}</h2>
        </div>
        <div>
          <p>{zh?"右手没夹到锅把。是手没伸到位，还是手指合得太早？":"The footage shows where the fingers closed. Did the arm stop short, or did the fingers close too soon?"}</p>
          <p>{zh?"先把锅放回原位，重复几次。每次只看第一下，双手都夹住锅把、锅离开台面才算通过。再把锅往旁边挪一点，回看手指合拢的瞬间，看右手有没有跟着锅把移动。":"Repeat the test with the pot in the same spot and count a pass only if the robot grips both handles and lifts the pot on its first try. Then move the pot slightly and see if the hand follows the handle."}</p>
          <a className="text-link" download href="/examples/pot-66.zip">{zh?"下载这两段录像和动作记录":"Download the clips and gripper data"}<Download/></a>
        </div>
      </div>
    </section>
  </>
}
