import {PotCase} from "../components/PotCase"
import {BasketCase} from "../components/BasketCase"

export function DemoPage({zh}:{zh:boolean}){
  return <>
    <section className="measure intro">
      <h1>{zh?"成功之前，机器人试了几次？":"How many tries did it take?"}</h1>
      <div className="exports">
        <a className="text-link" href="#case">{zh?"端锅 · 对比两次抓取":"Pot · compare two attempts"}</a>
        <a className="text-link" href="#basket-case">{zh?"装药盒 · 筛查 100 次成功记录":"Eye drops · screen 100 successes"}</a>
      </div>
      <p>{zh?"我们从 Mobile ALOHA 的同一条真机录像中截出两次抓取，各 4.6 秒。VLARUX 比较两次手指开合的记录，把画面停在差别开始出现的地方。":"Both 4.6-second clips come from the same Mobile ALOHA recording. VLARUX compared the gripper readings and paused the clips where a sustained difference first appeared."}</p>
    </section>
    <PotCase zh={zh} full/>
    <BasketCase zh={zh}/>
  </>
}
