import {tokens} from "../tokens"

export const symbol = "M0 0H23L48 55 37 79ZM78 0H100L60 90H38Z"
export const lettering = [
  symbol,
  "M107 0H128V71H178L168.5 90H107Z",
  "M176 90 221 0H241L286 90H263L231 24 199 90ZM216 71 224 54H237L245 71Z",
  "M293 0H344C363 0 377 10 377 29Q377 51 355 57L380 90H354L320 43H342Q356 43 356 30Q356 17 342 17H314V90H293Z",
  "M387 0H408V50C408 66 416 73 431 73S454 66 454 50V0H475V51C475 78 458 92 431 92S387 78 387 51Z",
  "M483 0H509L533 30 556 0H581L545 44 582 90H556L520 45ZM483 90 515 51 527.5 66 508 90Z",
].join(" ")
export const paths={symbol,lettering}
export function svgText(kind:keyof typeof paths, fill:string=tokens.color.black){
  return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '+(kind==="symbol"?"100 90":"582 92")+'"><path fill="'+fill+'" d="'+paths[kind]+'"/></svg>'
}
export function Wordmark(){
  return <svg className="word" role="img" aria-label="VLARUX" viewBox="0 0 582 92"><path fill="currentColor" d={lettering}/></svg>
}
export function VlaruxMark({size=42,stroke="currentColor"}:{size?:number;stroke?:string;accent?:string}){
  return <svg className="symbol" aria-hidden="true" width={size} viewBox="0 0 100 90"><path fill={stroke} d={symbol}/></svg>
}
