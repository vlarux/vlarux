#!/usr/bin/env node
// Run after build:all. Vite serves the same clean URLs, cached static files and byte ranges as preview.
import { preview } from "vite"
import { spawn } from "node:child_process"

const server = await preview({preview:{host:"127.0.0.1",port:0,open:false}})
const {port}=server.httpServer.address()
const base="http://127.0.0.1:"+port
function run(script,...args){
  return new Promise((resolve,reject)=>{
    const child=spawn(process.execPath,["scripts/"+script+".mjs",...args],{
      stdio:"inherit",
      env:{...process.env,VLARUX_PREVIEW:base,VLARUX_VIEW:"night",VLARUX_RECORD_DIR:process.env.VLARUX_RECORD_DIR??"qa/night"}
    })
    child.on("error",reject)
    child.on("exit",code=>code===0?resolve():reject(new Error(script+" exited with "+code)))
  })
}
try{
  await run("verify-night")
  await run("check-motion",base+"/zh",base+"/en")
  await run("record-tiles")
}finally{
  await server.close()
}
