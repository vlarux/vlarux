import {
  LinearFilter, LinearMipmapLinearFilter, Mesh, OrthographicCamera, RepeatWrapping, Scene,
  ShaderMaterial, SphereGeometry, TextureLoader, WebGLRenderer, type Texture,
} from "three"

// A real spherical mesh behind the contact line, UVs fixed to its rotating surface.
// The hand is a still art plate. It is never rigged, displaced or deformed.
const vertexShader = `
varying vec2 globe;
varying vec3 surface;
void main(){
  globe = uv;
  surface = normalMatrix * normal;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.);
}`
const fragmentShader = `
varying vec2 globe;
varying vec3 surface;
uniform sampler2D earthMap;
uniform sampler2D cloudMap;
uniform sampler2D darkMap;
uniform float time;
uniform float variant;
void main(){
  vec3 n = normalize(surface);
  float rim = pow(1. - max(n.z,0.), 3.);
  vec3 tex = texture2D(earthMap,globe).rgb;
  float contact = smoothstep(.916,1.,abs(n.y))*exp(-n.x*n.x*15.);
  vec3 colour;
  if(variant==1.){
    vec3 lamp = normalize(vec3(.32,.62,.93));
    float diffuse = max(dot(n,lamp),0.);
    float ink = 1.-smoothstep(.08,.89,tex.r);
    vec3 porcelain = mix(vec3(.665,.604,.563),vec3(1.,.978,.932),pow(diffuse,.46));
    vec3 pigment = mix(vec3(.013,.047,.38),vec3(.024,.20,.868),diffuse);
    colour = mix(porcelain,pigment,ink);
    colour += .13 * pow(max(dot(n,normalize(lamp+vec3(0.,0.,1.))),0.),75.);
    colour += .064*rim;
    colour *= 1.-contact*.72;
  }else{
    bool dusk = variant>1.;
    vec3 light = normalize(dusk?vec3(-.84,.67,-.34):vec3(-.74,.57,.58));
    float sun=dot(light,n);
    vec3 sky=vec3(.10,.45,1.);
    float clouds=texture2D(cloudMap,globe+vec2(.00093*time,.0)).r;
    vec3 albedo=mix(tex,vec3(.987,.998,1.),clamp(clouds*1.19,0.,1.));
    float terminator = smoothstep(-.14,.14,sun);
    vec3 lit = albedo*(.36+.81*max(0.,sun));
    vec3 night=dusk ? texture2D(darkMap,globe).rgb*vec3(1.4,1.26,1.15) : vec3(.004,.016,.067);
    vec3 shade = night + albedo*vec3(.085,.14,dusk?.40:.21);
    colour = mix(shade,lit,terminator);
    colour += sky*(rim*.93+pow(1.-n.z,1.45)*.20)*(.52+.52*terminator);
    if(dusk)colour += vec3(.75,.91,1.)*rim*max(0.,sun);
    else colour*=1.-contact*.64;
  }
  gl_FragColor=vec4(colour,1.);
}`

export async function mountGlobe(host:HTMLElement, kind:string, signal:AbortSignal, paused:()=>boolean, asset:(file:string)=>string){
  const loader=new TextureLoader()
  const day=loader.loadAsync(asset(kind==="b"?"land.png":"2k_earth_daymap.jpg"))
  const maps:Texture[]=await Promise.all([day,...(kind==="b"?[]:[loader.loadAsync(asset("2k_earth_clouds.jpg"))]),...(kind==="c"?[loader.loadAsync(asset("2k_earth_nightmap.jpg"))]:[])])
  if(signal.aborted){maps.forEach(x=>x.dispose());return}
  maps.forEach(m=>{
    m.wrapS=RepeatWrapping
    m.generateMipmaps=true
    m.minFilter=LinearMipmapLinearFilter
    m.magFilter=LinearFilter
    m.needsUpdate=true
  })
  const scene=new Scene()
  const camera=new OrthographicCamera(-1,1,1,-1,.1,8)
  camera.position.z=3
  const uniforms={earthMap:{value:maps[0]},cloudMap:{value:maps[1]??maps[0]},darkMap:{value:maps[2]??maps[0]},time:{value:0},variant:{value:"abc".indexOf(kind)}}
  const globe=new Mesh(new SphereGeometry(1,160,104),new ShaderMaterial({uniforms,vertexShader,fragmentShader}))
  scene.add(globe)
  const renderer=new WebGLRenderer({alpha:true,antialias:true,powerPreference:"low-power"})
  renderer.setPixelRatio(Math.min(2,Math.max(1.5,devicePixelRatio)))
  host.appendChild(renderer.domElement)
  let now=0, prev=performance.now(), req=0, force=true, visible=true
  const resize=new ResizeObserver(()=>{force=true;wake()})
  resize.observe(host)
  const watch=new IntersectionObserver(list=>{visible=list[0].isIntersecting;if(visible)wake()})
  watch.observe(host)
  function tick(t:number){
    const elapsed=Math.min(.05,(t-prev)/1000)
    prev=t
    if(visible&&!document.hidden&&(force||!paused())){
      if(force)renderer.setSize(Math.max(1,host.clientWidth),Math.max(1,host.clientHeight),false)
      if(!paused())now+=elapsed
      const scroll=paused()?0:Math.min(1,scrollY/innerHeight)
      const atlas=kind==="b", night=kind==="c"
      const angle=atlas?-1.88:night?2.22:-2.47
      globe.rotation.set(atlas?.31:.22,angle+now*(atlas?.29:night?.205:.248)+scroll*(atlas?1.66:.34),night?-.19:.043,"ZXY")
      uniforms.time.value=now
      renderer.render(scene,camera)
      host.dataset.live="true"
      force=false
    }
    req = visible && !paused() ? requestAnimationFrame(tick) : 0
  }
  const wake=()=>{if(!req)req=requestAnimationFrame(tick)}
  host.addEventListener("resume",wake,{signal})
  wake()
  signal.addEventListener("abort",()=>{
    cancelAnimationFrame(req);resize.disconnect();watch.disconnect()
    maps.forEach(x=>x.dispose());globe.geometry.dispose();globe.material.dispose()
    renderer.dispose();renderer.domElement.remove()
  },{once:true})
}
