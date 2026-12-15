import {ArrowUpRight} from "lucide-react"
import {CheckpointAuditor} from "../components/CheckpointAuditor"
import {Command} from "../components/PortalModal"
import {archive,cameraReport,checkCamera,installTracking,screenCube} from "../lib/cube"
import type {Dict} from "../i18n/en"

export function StandardPage({dict,onOpenCli}:{dict:Dict;onOpenCli:()=>void}){
  const zh=dict.locale==="zh"
  const s=dict.standard
  return <div className="measure">
    <section className="intro">
      <h1>{zh?"复查一批真机测试":"Review a batch of robot tests"}</h1>
      <p>{zh?"只看样例，解压后打开 review.html 即可。想复现第 27 条的掉落提示，先下载源码，在项目目录安装跟踪版。再到解压后的样例目录，运行筛查命令。":"Unzip the example and open review.html to inspect the runs. To reproduce the drop in run 27, install tracking from the source directory. Then run the screening command in the unzipped sample directory."}</p>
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
      <div>
        <h2>{zh?"先看镜头能不能拍清":"Check the view first"}</h2>
        <p>{zh?"夹爪一合，可能正好挡住物体。先用 6 段参考录像做检查。打开 view.html，看看物体有没有跟着夹爪移动。画面看不清时，报告会列出需要回看的记录。":"A closing gripper can hide the object. Run the check on the six reference videos first. Open view.html to inspect the lift and see which runs need a closer look."}</p>
        <a className="text-link" href={cameraReport(zh)} target="_blank" rel="noreferrer">{zh?"打开这份机位报告":"Open the camera report"}<ArrowUpRight/></a>
      </div>
      <div><Command code={checkCamera(zh)} label={dict.modal.copyLabel} done={dict.modal.copiedLabel} fail={dict.modal.failedLabel}/>
        <p>{zh?"软件自动把夹指框向右移了两个像素。第 0 条仍提示可能抓空，时间点相差两帧。换成自己的录像，若稍微挪框就会改变判断，请先核对标框和视角。":"Shifting the finger mark two pixels right changes the cue in run 0 by two frames. It still looks like a missed pick. If a small shift changes the finding at your station, inspect the marks and camera angle."}</p>
      </div>
    </section>
    <section className="chap split">
      <div>
        <h2>{zh?"方块掉下去时，夹爪松开了吗？":"Had the fingers opened when the block fell?"}</h2>
        <p>{zh?"录像和夹爪读数差一点，主动松手就可能看起来像中途掉落。我们把同一批录像保持不变，只把读数推迟 0.1 秒。第 49、52 条就多了掉落提示。第 27 条仍指向 4.40 秒。":"A small delay can make an intentional release look like a drop. We kept the videos fixed and moved only the gripper readings 0.1 seconds later. Runs 49 and 52 gained drop cues. Run 27 still pointed to 4.40 seconds."}</p>
        <div className="exports">
          <a className="text-link" href={"/examples/cube-timing.html?lang="+dict.locale+"&event=timing#49"} target="_blank" rel="noreferrer">{zh?"看第 49 条的 5.93 秒":"See run 49 at 5.93 s"}<ArrowUpRight/></a>
          <a className="text-link" href="https://github.com/vlarux/vlarux/blob/main/docs/screening-study/station.zh.md">{zh?"查看全部对照结果":"Full study (Chinese)"}<ArrowUpRight/></a>
        </div>
      </div>
      <div><span className="label">{zh?"可选检查 · 前后各 3 帧":"Optional check · up to three frames either way"}</span>
        <Command code="vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --timing-frames 3 -o sync" label={dict.modal.copyLabel} done={dict.modal.copiedLabel} fail={dict.modal.failedLabel}/>
        <p>{zh?"打开 sync/review.html，选择「核对同步」。这里列出 5 条对时间差敏感的记录。请用原始时间戳核实。软件保留原有排序，不会自动校时。":"Open sync/review.html and choose Check timing. Five runs are sensitive to these shifts. Check their original timestamps. The test leaves the clocks and ranking unchanged."}</p>
      </div>
    </section>
    <section className="chap split">
      <div><h2>{zh?"从筛查到复测":"From screening to retest"}</h2>
        <p>{zh?"两位同事各自打开 rerun/review.html，独立导出判断。负责人在同一份报告里导入两人的意见，裁决分歧，把导出的 panel.json 放进 rerun 文件夹。":"Two reviewers each open rerun/review.html and export their judgments independently. A lead imports both into the same report, resolves differences and saves panel.json inside rerun."}</p>
        <p>{zh?"打开 before/summary.txt，看哪些需要复测，哪些还缺证据。按 before/retest.csv 里的工况和次数重测。用新记录准备 next.json，保持工位和通过条件不变，使用新的批次名和来源编号。":"Read before/summary.txt to see what needs another test and where evidence is missing. Follow before/retest.csv. Prepare next.json from new recordings with the same station and pass criteria, a new batch name and distinct source IDs."}</p>
        <p>{zh?"复测时加上 --review-all，每条新录像都会列入待办。两位同事在 second/review.html 逐条复核，负责人把新裁决存为 second/panel.json。最后看 followup.csv，核对哪些工况还没测够。pending.csv 列出要补查的编号和原因。":"Add --review-all to put every new run on both reviewers’ lists in second/review.html. Save the lead’s decision as second/panel.json. Check followup.csv for setups that still need testing and pending.csv for individual runs that need attention."}</p>
      </div>
      <div className="review-steps">
        {[
          [zh?"首轮裁决":"Record the first decision","vlarux decide rerun/report.json rerun/panel.json -o before --lang "+dict.locale],
          [zh?"筛查新录的复测批次":"Screen the new recordings","vlarux screen next.json --profile profile.json --video-root . --tracker tracker.json --review-all -o second"],
          [zh?"复测裁决":"Record the second decision","vlarux decide second/report.json second/panel.json -o after --lang "+dict.locale],
          [zh?"核对两次结果":"Compare both decisions","vlarux retest before/decision.json after/decision.json -o followup --check"]
        ].map(([label,code])=><div key={code}><span className="label">{label}</span><Command code={code} label={dict.modal.copyLabel} done={dict.modal.copiedLabel} fail={dict.modal.failedLabel}/></div>)}
      </div>
    </section>
    <section className="chap split">
      <div>
        <h2>{zh?"先用自己的工位做对照":"Check the ranking at your station"}</h2>
        <p>{zh?"习惯先看最长的录像，可以保留这个顺序。软件会另外列出信号排序选中的记录，交给同一组人复核。":"If you start with the longest runs, keep that order. VLARUX will also ask the same reviewers to check the runs selected only by signals."}</p>
        <div className="comparison-command"><Command code="vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --keep-duration -o compare" label={dict.modal.copyLabel} done={dict.modal.copiedLabel} fail={dict.modal.failedLabel}/></div>
        <p>{zh?"请两位同事各自在 compare/review.html 里复核。负责人合并意见后，把导出的 panel.json 放进 compare 文件夹。":"Have both reviewers open compare/review.html independently. The lead combines their reviews and saves panel.json inside compare."}</p>
        <div className="comparison-command"><Command code={"vlarux decide compare/report.json compare/panel.json -o compared --lang "+dict.locale} label={dict.modal.copyLabel} done={dict.modal.copiedLabel} fail={dict.modal.failedLabel}/></div>
        <p>{zh?"打开 compared/summary.txt，对比两份名单各找到了几次失手。两边看的录像一样多。日志里已经记下的重试单独必查。下一轮复测也要保留 --keep-duration。":"Open compared/summary.txt to see which list found more issues in the same number of runs. Logged retries are reviewed separately. Keep --keep-duration for the retest as well."}</p>
      </div>
      <div><p>{zh?"两批螺栓插孔记录，每批只看 10 条。第一批按夹爪信号排序看到 8 条疑似重抓，按时长看到了 6 条。第二批分别是 10 条和 8 条。":"Reviewing ten recordings from each of two bolt insertion batches, gripper ranking surfaced 8 then 10 possible retries. Duration surfaced 6 then 8."}</p>
      <p>{zh?"在另一项套环任务里，只看 10 条时，时长排序找到了 8 条，夹爪排序只找到 5 条。以上均为单次 AI 抽帧复核。等本地复核结果显示信号排序确实更好，再换顺序。":"On ring placement the longest ten contained 8 possible retries, the signal ranking only 5. These counts use one AI review of sampled frames. Start with duration and check local evidence before switching."}</p>
      <p>{zh?"在一批俯拍的真机测试中，42 次任务最后都成功了，其中 5 次抓了不止一遍。只看 10 条，优先看最长的能找到 4 次，综合排序找到 3 次。夹爪挡住了目标，跟踪没能补上这个差距。":"In an overhead test, 5 of 42 successful runs took multiple attempts. With ten slots, the longest runs revealed four retries. The combined ranking found three. The gripper obscured the target, so tracking could not close the gap."}</p>
      <div className="exports">
      <a className="text-link" href="https://github.com/vlarux/vlarux/blob/main/docs/screening-study/holdouts.zh.md">{zh?"两批新录像的定位测试":"Two more timing studies (Chinese)"}<ArrowUpRight/></a>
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
