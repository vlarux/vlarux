import {ArrowUpRight} from "lucide-react"
import {CheckpointAuditor} from "../components/CheckpointAuditor"
import {Command} from "../components/PortalModal"
import {archive,installTracking,screenCube} from "../lib/cube"
import type {Dict} from "../i18n/en"

export function StandardPage({dict,onOpenCli}:{dict:Dict;onOpenCli:()=>void}){
  const zh=dict.locale==="zh"
  const s=dict.standard
  return <div className="measure">
    <section className="intro">
      <h1>{zh?"复查一批真机测试":"Review a batch of robot tests"}</h1>
      <p>{zh?"只看样例，解压后打开 review.html 即可。想复现第 27 条的掉落提示，先下载源码，在项目目录安装跟踪版。再进入解压后的样例目录，运行第二条命令。":"Unzip the example and open review.html to inspect the runs. To reproduce the drop in run 27, install tracking from the source directory. Then run the second command in the unzipped sample directory."}</p>
      <div className="exports">
        <a className="text-link" href={archive} download>{zh?"下载真机样例":"Get the example"}<ArrowUpRight/></a>
        <a className="text-link" href="https://github.com/vlarux/vlarux">{zh?"获取源码":"Get the source"}<ArrowUpRight/></a>
      </div>
    </section>
    <section className="chap split">
      <div>
        <h2>{zh?"换到自己的工位":"Set up your own station"}</h2>
        <p>{zh?"固定机位，同时拍清夹爪和目标。要查掉落，请从侧面拍，保留和画面对齐的夹爪实测开度。用至少 5 条独立的参考记录标定，在一张参考画面上框出目标和夹爪，再处理下一批。":"Keep the camera fixed with the object and fingers in view. For drops, use a side view and synchronize the measured gripper opening with the frames. Calibrate with at least five separate reference runs. Mark the object and the jaw in one frame, then screen a fresh batch."}</p>
        <div className="exports">
          <a className="text-link" href={"/examples/cube-reference.html"+(zh?"":"?lang=en")} target="_blank" rel="noreferrer">{zh?"试着框出方块和夹指":"Try marking the block and finger"}<ArrowUpRight/></a>
          <a className="text-link" href="https://github.com/vlarux/vlarux/blob/main/docs/tracking.zh.md">{zh?"接入自己的工位":"Station setup (Chinese)"}<ArrowUpRight/></a>
        </div>
      </div>
      <div><span className="label">{zh?"复现首页样例":"Reproduce the homepage example"}</span>
        {[installTracking,screenCube].map(code=><Command key={code} code={code} label={dict.modal.copyLabel} done={dict.modal.copiedLabel} fail={dict.modal.failedLabel}/>)}
      </div>
    </section>
    <section className="chap split">
      <div><h2>{zh?"从筛查到复测":"From screening to retest"}</h2>
        <p>{zh?"先核对摆位、尝试次数和人工接管要求。两位同事独立打开 review.html 导出各自判断，再由负责人导入两份意见、裁决分歧，导出 panel.json。":"Set the conditions, attempts and takeover rules. Two colleagues use separate copies of review.html. A lead imports both sets of judgments, resolves disagreements and exports panel.json."}</p>
        <p>{zh?"下一批用相同条件复核。只有来源独立、记录齐全的复测才计入。":"Repeat the review on the new batch under the same protocol. Only distinct, documented sources count."}</p></div>
      <div>{["vlarux screen batch.json -o first","vlarux decide first/report.json panel.json -o before","vlarux retest before/decision.json after/decision.json -o followup --check"].map(code=><Command key={code} code={code} label={dict.modal.copyLabel} done={dict.modal.copiedLabel} fail={dict.modal.failedLabel}/>)}</div>
    </section>
    <section className="chap split">
      <div><h2>{zh?"先用自己的工位做对照":"Check the ranking at your station"}</h2></div>
      <div><p>{zh?"两批螺栓插孔记录，每批只看 10 条。第一批按夹爪信号排序看到 8 条疑似重抓，按时长看到了 6 条。第二批分别是 10 条和 8 条。":"Reviewing ten recordings from each of two bolt insertion batches, gripper ranking surfaced 8 then 10 possible retries. Duration surfaced 6 then 8."}</p>
      <p>{zh?"在另一项套环任务里，只看 10 条时，时长排序找到了 8 条，夹爪排序只找到 5 条。以上均为单次 AI 抽帧复核。默认按时长，先用本地复核结果比较，再开启信号排序。":"On ring placement the longest ten contained 8 possible retries, the signal ranking only 5. These counts use one AI review of sampled frames. Start with duration and check local evidence before switching."}</p>
      <p>{zh?"在一批俯拍的真机测试中，42 次任务最后都成功了，其中 5 次抓了不止一遍。只看 10 条，优先看最长的能找到 4 次，综合排序找到 3 次。夹爪挡住了目标，跟踪没能补上这个差距。":"In an overhead test, 5 of 42 successful runs took multiple attempts. With ten slots, the longest runs revealed four retries. The combined ranking found three. The gripper obscured the target, so tracking could not close the gap."}</p>
      <div className="exports">
      <a className="text-link" href="https://github.com/vlarux/vlarux/blob/main/docs/screening-study/transfer-results.zh.md">{zh?"查看逐条结果和漏检":"Check results and misses (Chinese)"}<ArrowUpRight/></a>
      <a className="text-link" href="/examples/rankings.zip" download>{zh?"下载逐条对照":"Download per-run comparisons"}<ArrowUpRight/></a></div></div>
    </section>
    <section className="chap split">
      <div>
        <h2>{zh?"从两个目录开始":"Start with two folders"}</h2>
        <p>{zh?"将 baseline 和 candidate 替换为本机评测路径。生成的 HTML 包含所选视频和任务描述，转发前请核对内容。":"Replace baseline and candidate with local evaluation paths. The exported file can contain video and task descriptions. Review it before sharing."}</p>
        <button className="text-link" onClick={onOpenCli}>{zh?"命令速查":"Command reference"}<ArrowUpRight/></button>
      </div>
      <div>{dict.modal.commands.slice(0,3).map(c=><Command key={c.code} label={dict.modal.copyLabel} done={dict.modal.copiedLabel} fail={dict.modal.failedLabel} code={c.code}/>)}</div>
    </section>
    <section className="chap split">
      <div><h2>{s.title}</h2><p>{s.lead}</p></div>
      <div>{s.tiers.map(t=><section className="item" key={t.tier}><h3>{t.tier}</h3><code>{t.formats}</code><p>{t.summary}</p></section>)}</div>
    </section>
    <details className="chap">
      <summary>{s.layoutTitle}</summary>
      {s.layoutFiles.map(f=><div key={f.file} className="item"><code>{f.file}</code><p>{f.role}</p></div>)}
    </details>
    <section className="chap" id="auditor">
      <h2>{dict.home.auditorTitle}</h2>
      <p>{dict.home.auditorLead} {dict.home.auditorKicker}</p>
      <CheckpointAuditor dict={dict}/>
    </section>
  </div>
}
