import {Download} from "lucide-react"
import {tokens} from "../tokens"
import {VlaruxMark,Wordmark} from "../components/VlaruxMark"

export function BrandPage({zh}:{zh:boolean}){
  return <div className="measure">
    <section className="intro">
      <h1>{zh?"品牌资源":"Brand assets"}</h1>
      <p>{zh?"两道斜切，留出一道间隙。标志的右侧和字标的第一个字母沿用同一条切线。":"Two cuts leave a sliver of space. The symbol and the first letter of VLARUX share the same diagonal."}</p>
    </section>
    <section className="identity">
      <figure><VlaruxMark size={172}/></figure>
      <figure><Wordmark/></figure>
    </section>
    <section className="split downloads">
      {(["mark","wordmark"] as const).map(kind=><div key={kind}>
        <h2>{kind==="mark"?(zh?"图形标志":"Symbol"):(zh?"品牌字标":"Wordmark")}</h2>
        <p>{kind==="mark"?(zh?"用于标签页、头像和工具栏。缩到小尺寸时，保留两部分之间的空隙，避免加描边。":"Use the symbol in tabs, avatars and toolbars. Preserve the gap when scaling down and avoid outlines."):(zh?"用于报告封面、演讲和合作页面。直接使用矢量文件，保持原有长宽比与字距。":"For report covers, talks and partnerships. Use the vector artwork at its original aspect ratio and letter spacing.")}</p>
        <div>{["","-white"].map(suffix=><a className="text-link" key={suffix} href={"/"+kind+suffix+".svg"} download={"vlarux-"+kind+suffix+".svg"}>{suffix?(zh?"白色":"White"):(zh?"黑色":"Black")} SVG <Download/></a>)}</div>
      </div>)}
    </section>
    <section className="chap split">
      <div><h2>{zh?"用色与留白":"Color and spacing"}</h2>
        <p>{zh?"深色或克莱因蓝底使用白色标志，浅色底使用黑色标志。四周至少留出标志高度四分之一的空白，避开画面中的强光和复杂细节。":"Use white on black or Klein blue and black on light surfaces. Leave at least a quarter of the mark’s height clear on all sides and keep it away from highlights and busy details."}</p>
      </div>
      <div className="inks">
        {[tokens.color.blue,tokens.color.black,tokens.color.white].map(ink=><div key={ink} style={{background:ink,color:ink===tokens.color.white?tokens.color.black:tokens.color.white}}>{ink}</div>)}
      </div>
    </section>
  </div>
}
