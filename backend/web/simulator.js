(() => {
"use strict";
const $ = id => document.getElementById(id);
const canvas = $("map"), ctx = canvas.getContext("2d");
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
let auth, config, roads, path, pos, index, last, manual = false, playing = false;
let queue = Promise.resolve(), pending = 0, sending = false, revision = 0;
const numbers = ["speed","g","accuracy"];
const controls = ["network","belt","engine","airbag","rollover"];
const sideButtons = [...$("sides").querySelectorAll("button")];

function status(text, error=false) {
  $("status").classList.toggle("error",error);
  $("status").textContent=text;
}
function connection(text, className="") {
  $("connection").textContent=text;
  $("connection").className=className;
}
async function api(url, body) {
  const options={headers:{Authorization:"Bearer "+auth},cache:"no-store",redirect:"error"};
  if(body){
    options.method="POST";
    options.headers["Content-Type"]="application/json";
    options.body=JSON.stringify(body);
  }
  const result=await fetch(url,options);
  if(!result.ok) throw result.status;
  if(body)return result.json();
  return url==="/console/map" ? result.text() : result.json();
}
const point = p => Array.isArray(p) && p.length===2 && p.every(Number.isFinite)
  && Math.abs(p[0])<=90 && Math.abs(p[1])<=180;

$("login").onsubmit=async event=>{
  event.preventDefault();
  if($("connect").disabled)return;
  auth=$("token").value.trim();
  $("token").value="";
  if(!auth){$("notice").textContent="Enter a simulator token.";return}
  $("connect").disabled=true;
  $("notice").className="muted";
  $("notice").textContent="Loading scenarios and roads…";
  connection("Connecting");
  try{
    if(/^\d{8}$/.test(auth)){
      const r=await fetch("/pair/exchange",{method:"POST",headers:{"Content-Type":"application/json"},
        redirect:"error",cache:"no-store",body:JSON.stringify({page:"simulator",code:auth})});
      if(!r.ok)throw 401;
      auth=(await r.json()).session;
    }
    config=await api("/signals/config");
    const routes=Object.entries(config.routes).filter(([name,points])=>
      name && Array.isArray(points) && points.length>1 && points.every(point));
    const presets=Object.entries(config.presets).filter(([name,v])=>name && Array.isArray(v)
      && Number.isFinite(v[0]) && Number.isFinite(v[1]) && typeof v[2]==="boolean");
    if(!routes.length || !presets.length || !Number.isFinite(config.accuracy))throw "empty";
    const lines=await api("/console/map");
    roads=lines.split(/\r?\n/).filter(line=>line.startsWith("W|"))
      .map(line=>line.trim().split("|").pop().split(";").map(pair=>pair.split(",").map(Number)))
      .filter(road=>road.length>1 && road.every(point));
    if(!roads.length)throw "empty";
    $("route").replaceChildren(...routes.map(([name])=>new Option("Route "+name,name)));
    $("presets").replaceChildren(...presets.map(([name])=>{
      const b=document.createElement("button");
      b.textContent=name;
      b.onclick=()=>preset(name);
      return b;
    }));
    $("accuracy").value=config.accuracy;
    $("login").hidden=true;
    $("deck").hidden=false;
    preset(presets[0][0]);
    summary();
    restart();
    connection("Connected","ok");
    loadView();
  }catch(e){
    auth="";
    $("notice").textContent=e===401||e===403?"Invalid or expired code or token.":
      e==="empty"?"No usable routes, roads or scenarios. Check the configuration.":
      "Could not load the simulator. Check the service and try again.";
    $("notice").className="error";
    connection("Disconnected","error");
    $("token").focus();
  }finally{$("connect").disabled=false}
};

function summary(){
  $("summary").textContent=[$("accuracy").value+" m",$("response").selectedOptions[0].text,
    $("network").checked?"Online":"Offline"].join(" · ");
}
function validate(){
  let message="";
  for(const id of numbers){
    const el=$(id);
    const invalid=!el.validity.valid || !Number.isFinite(el.valueAsNumber) || (id==="accuracy" && el.valueAsNumber<=0);
    el.setAttribute("aria-invalid",String(invalid));
    if(invalid && !message)message={speed:"Enter a speed from 0 to 240 km/h.",g:"Enter an impact force from 0 to 100 g.",
      accuracy:"GPS error must be above 0 and at most 1000 m."}[id];
  }
  if(message){pause();status(message,true)}
  return !message;
}
function sync(){
  for(const id of ["speed","g"])$(id+"Range").value=$(id).value;
  $("live").textContent=$("speed").validity.valid?String(+$("speed").valueAsNumber.toFixed(2)):"—";
}
function selectPreset(name){
  for(const b of $("presets").children)b.setAttribute("aria-pressed",String(b.textContent===name));
  $("custom").hidden=!!name;
}
function preset(name){
  const [speed,g,airbag]=config.presets[name];
  $("speed").value=speed;$("g").value=g;$("airbag").checked=airbag;$("rollover").checked=false;
  selectPreset(name);sync();
  if(validate() && !sending)status(playing?"Playing":"Ready");
}
for(const id of ["speed","g"]){
  $(id+"Range").oninput=()=>{$(id).value=$(id+"Range").value;$(id).oninput()};
  $(id).oninput=()=>{
    selectPreset(null);sync();
    if(validate() && !sending)status(playing?"Playing":"Ready");
  };
}
for(const id of ["airbag","rollover"])$(id).onchange=()=>selectPreset(null);
for(const b of sideButtons)b.onclick=()=>{
  for(const side of sideButtons)side.setAttribute("aria-pressed",String(side===b));
};
$("accuracy").oninput=()=>{summary();if(validate()&&!sending)status(playing?"Playing":"Ready")};
$("response").onchange=summary;
$("network").onchange=()=>{summary();publish(false)};
$("conditions").ontoggle=()=>{
  const scroller=$("conditions").parentElement;
  scroller.scrollTop=$("conditions").open?scroller.scrollHeight:0;
};

// Only route samples update pos. Animation has a separate display coordinate.
let projection, frame, shown, ring, tween, angle=0;
const base=document.createElement("canvas");
const bg=base.getContext("2d");
const color=name=>getComputedStyle(document.documentElement).getPropertyValue("--"+name).trim();
const xy=p=>[projection.x+(p[1]-projection.lon)*projection.scale*.94,
  projection.y-(p[0]-projection.lat)*projection.scale];
function stroke(c,points,ink,width){
  c.beginPath();c.lineCap="round";c.lineJoin="round";c.strokeStyle=ink;c.lineWidth=width;
  points.forEach((p,i)=>i?c.lineTo(...xy(p)):c.moveTo(...xy(p)));
  c.stroke();
}
function dot(c,p,r,fill){
  c.beginPath();c.arc(...xy(p),r,0,Math.PI*2);c.fillStyle=fill;c.fill();
}
function resize(){
  if(!path)return;
  const w=canvas.clientWidth,h=canvas.clientHeight;
  if(!w||!h)return;
  const dpr=window.devicePixelRatio||1;
  for(const c of [canvas,base]){
    c.width=Math.round(w*dpr);c.height=Math.round(h*dpr);
    c.getContext("2d").setTransform(c.width/w,0,0,c.height/h,0,0);
  }
  const lat=path.map(p=>p[0]),lon=path.map(p=>p[1]);
  const north=Math.max(...lat),south=Math.min(...lat),east=Math.max(...lon),west=Math.min(...lon);
  projection={x:w/2,y:h/2,lat:(north+south)/2,lon:(east+west)/2,
    scale:Math.min((w-80)/Math.max(.00001,(east-west)*.94),(h-200)/Math.max(.00001,north-south))};
  for(const [ink,width] of [[color("road"),5],[color("street"),3]])
    for(const r of roads)stroke(bg,r,ink,width);
  stroke(bg,path,color("street"),11);
  stroke(bg,path,color("future"),6);
  for(const p of [path[0],path.at(-1)]){
    dot(bg,p,10,color("paper"));dot(bg,p,7,color("teal"));
  }
  paint();
}
function paint(now=performance.now()){
  cancelAnimationFrame(frame);
  if(!projection)return;
  if(tween){
    const t=reduced.matches?1:Math.min(1,Math.max(0,(now-tween.at)/210));
    shown=tween.from.map((v,i)=>v+(pos[i]-v)*t);
    if(t===1)tween=null;
  }
  const w=canvas.clientWidth,h=canvas.clientHeight;
  ctx.clearRect(0,0,w,h);ctx.drawImage(base,0,0,w,h);
  const teal=color("teal");
  if(!manual)stroke(ctx,[...path.slice(0,index),shown],teal,7);
  if(ring){
    const t=(now-ring.at)/240;
    if(t>=1||reduced.matches)ring=null;
    else{
      ctx.save();ctx.globalAlpha=1-t;ctx.beginPath();ctx.arc(...xy(ring.p),24+24*t,0,Math.PI*2);
      ctx.strokeStyle=teal;ctx.lineWidth=3;ctx.stroke();ctx.restore();
    }
  }
  ctx.save();ctx.translate(...xy(shown));ctx.rotate(angle);
  ctx.fillStyle=teal;ctx.strokeStyle=color("on");ctx.lineWidth=3;
  ctx.beginPath();ctx.roundRect(-11,-20,22,40,8);ctx.fill();ctx.stroke();
  ctx.fillStyle=color("on");ctx.beginPath();ctx.moveTo(0,-15);ctx.lineTo(7,-5);
  ctx.lineTo(-7,-5);ctx.closePath();ctx.fill();ctx.fillRect(-6,8,12,4);
  ctx.restore();
  if(tween||ring)frame=requestAnimationFrame(paint);
}
function position(animate=false){
  $("fix").textContent=pos.map(x=>x.toFixed(5)).join(", ");
  $("manual").hidden=!manual;
  if(!manual){
    const a=path[index-1],b=path[Math.min(index,path.length-1)];
    if(a!==b)angle=Math.atan2(.94*(b[1]-a[1]),b[0]-a[0]);
  }
  tween=animate&&shown&&!reduced.matches?{from:shown,at:performance.now()}:null;
  if(!tween)shown=pos;
  paint();
  refresh3d();
}
new ResizeObserver(resize).observe(canvas);
window.addEventListener("resize",resize);


function manualPoint(x,y){
  if(sending||!validate())return;
  const {scale,lat,lon}=projection;
  pause();manual=true;
  pos=[lat-(y-projection.y)/scale,lon+(x-projection.x)/scale/.94];
  position();publish(false);
}
canvas.onclick=e=>{
  const r=canvas.getBoundingClientRect();
  manualPoint((e.clientX-r.left)*canvas.clientWidth/r.width,(e.clientY-r.top)*canvas.clientHeight/r.height);
};
canvas.onkeydown=e=>{
  const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
  if(!delta||e.repeat)return;
  e.preventDefault();
  const [x,y]=xy(pos);
  manualPoint(Math.max(16,Math.min(canvas.clientWidth-16,x+delta[0]*12)),
    Math.max(24,Math.min(canvas.clientHeight-24,y+delta[1]*12)));
};
function setPlaying(on){
  playing=on;
  $("playIcon").setAttribute("d",on?"M5 3H10V21H5ZM14 3H19V21H14Z":"M6 3L21 12 6 21Z");
  $("play").title=on?"Pause route":"Play route";
  $("play").setAttribute("aria-label",$("play").title);
}
function pause(){setPlaying(false)}
function restart(){
  lastImpact=null;$("decision").textContent="";revision++;pause();manual=false;ring=null;
  path=config.routes[$("route").value];pos=path[0];index=1;
  position();resize();
  if(validate()&&!sending)status("Ready");
}
$("route").onchange=restart;
$("reset").onclick=restart;
$("play").onclick=()=>{
  if(playing){pause();status("Paused");return}
  if(!validate()||sending)return;
  if(manual||index===path.length)restart();
  setPlaying(true);last=performance.now();status("Playing");
};
function advance(speed){
  const now=performance.now();
  let left=(now-last)*speed/3600;last=now;
  while(left>0&&index<path.length){
    const p=path[index],d=Math.hypot(p[0]-pos[0],.94*(p[1]-pos[1]))*111000;
    if(left>=d){left-=d;pos=p;index++}
    else{pos=pos.map((v,i)=>v+(p[i]-v)*left/d);break}
  }
  if(index===path.length){pause();status("Route finished")}
  position(true);
}

let lastImpact;
async function readDecision(id){
  lastImpact=id;
  if(!id)return;
  for(let attempt=0;attempt<20;attempt++){
    await new Promise(resolve=>setTimeout(resolve,400));
    if(lastImpact!==id)return;
    try{
      const feedback=await api("/signals/"+encodeURIComponent(id)+"/result");
      if(lastImpact!==id)return;
      if(feedback.result){
        if(effect?.id===id)event3d(feedback.result);
        $("decision").textContent="Car · "+feedback.result+" — "+feedback.reason;
        return;
      }
    }catch{break}
  }
  if(lastImpact===id)$("decision").textContent="Car decision unavailable";
}
// Capture the payload immediately, then serialize writes. Never retry an impact.
function publish(impact){
  if((impact&&sending)||!validate())return;
  const effectPreset=impact?document.querySelector("#presets [aria-pressed=true]")?.textContent:null;
  const data={impact};
  for(const id of numbers)data[id]=$(id).valueAsNumber;
  for(const id of controls)data[id]=$(id).checked;
  data.direction=sideButtons.find(b=>b.getAttribute("aria-pressed")==="true").textContent;
  data.response=$("response").value;
  if(playing)advance(data.speed);
  data.lat=pos[0];data.lon=pos[1];
  const run=revision;
  if(impact){
    lastImpact=null;$("decision").textContent="";pause();sending=true;$("fire").disabled=true;
    status("Sending impact…");
  }
  pending++;
  queue=queue.then(async()=>{
    try{
      const receipt=await api("/signals",data);
      connection("Connected","ok");
      if(impact){
        status("Impact sent. Check the car screen.");
        readDecision(receipt.id);
        if(run===revision)event3d("sent",data,receipt.id,effectPreset);
        if(run===revision && !reduced.matches){ring={at:performance.now(),p:[data.lat,data.lon]};paint()}
      }else if(!sending&&run===revision && !playing && index<path.length && validate()){
        status(manual?"Manual position":"Signals sent");
      }
    }catch(e){
      pause();
      connection(e===401||e===403?"Access denied":"Request failed","error");
      if(impact||!sending)status(e===401||e===403?"Token rejected. Reload to reconnect.":
        impact?"Impact unconfirmed. Check the connection.":"Signal failed. Check the connection.",true);
    }finally{
      pending--;
      if(impact){sending=false;$("fire").disabled=false}
    }
  });
}
setInterval(()=>{if(playing&&!pending)publish(false)},700);
$("fire").onclick=()=>publish(true);
document.addEventListener("keydown",e=>{
  if(e.key!=="Enter"||$("deck").hidden||e.isComposing||e.defaultPrevented)return;
  if(e.repeat){e.preventDefault();return}
  if(e.target.closest("input,select,button,summary,textarea,a,[tabindex],[role=switch],[contenteditable]"))return;
  e.preventDefault();publish(true);
});
// Bridge only: animation never writes vehicle state. Top clicks use the map's placement path.
let view,active=false,chosen=false,effect=null;
const host=$("world");
function changeView(on){
  active=on;
  host.hidden=!on;
  canvas.style.visibility=on?"hidden":"";
  $("camera").hidden=!on;
  $("lightMode").hidden=!on;
  $("drive").setAttribute("aria-pressed",String(on));
  $("flat").setAttribute("aria-pressed",String(!on));
  if(!on){
    try{view?.dispose()}catch{}
    host.replaceChildren();
    resize();
    return;
  }
  try{
    view.create(host,{roads,onFailure:fallback});
    refresh3d();
    if(effect?.revision===revision)view.impact(effect);
  }catch{fallback()}
}
function fallback(){
  $("drive").disabled=true;
  $("drive").title="3D unavailable. Map active.";
  changeView(false);
}
async function loadView(){
  try{
    view=await import("/console/static/simulator3d.js");
    $("drive").disabled=false;
    if(!chosen)changeView(true);
  }catch{fallback()}
}
function refresh3d(){
  if(effect?.revision!==revision)effect=null;
  const g=$("airbag").checked||$("rollover").checked?" Severe impact signal set.":"";
  const scene=`Driving view, ${$("live").textContent} km/h on ${$("route").value} route. Impact set to ${$("g").value} g from the ${
    sideButtons.find(b=>b.getAttribute("aria-pressed")==="true")?.textContent.toLowerCase()}.${g}${
    effect?" Impact sent.":""} In Top camera use arrow keys to move.`;
  if(host.getAttribute("aria-label")!==scene)host.setAttribute("aria-label",scene);
  if(!active)return;
  try{
    const camera=$("camera").value;
    host.classList.toggle("top",camera==="Top");
    view.update({path,pos,index,angle,manual,revision,playing,camera,night:$("lightMode").getAttribute("aria-pressed")==="true",
      airbag:$("airbag").checked,belt:$("belt").checked,engine:$("engine").checked,rollover:$("rollover").checked,
      speed:Number($("speed").value)||0,reduced:reduced.matches});
  }catch{fallback()}
}
function event3d(result,data,id,preset){
  effect={result,preset:data?preset:effect?.preset,at:performance.now(),revision,id:id||effect?.id,data:data||effect?.data};
  if(active)try{view.impact(effect)}catch{fallback()}
}
$("drive").onclick=()=>{chosen=true;if(!active)changeView(true)};
$("flat").onclick=()=>{chosen=true;if(active)changeView(false)};
$("camera").onchange=refresh3d;
for(const id of ["belt","engine","airbag","rollover"])$(id).addEventListener("change",refresh3d);
$("presets").addEventListener("click",refresh3d);
$("lightMode").onclick=()=>{
  const button=$("lightMode"),night=button.getAttribute("aria-pressed")!=="true";
  button.setAttribute("aria-pressed",String(night));
  refresh3d();
};
host.onclick=e=>{
  if(!active||$("camera").value!=="Top"||!projection)return;
  let point;
  try{point=view.ground(e.clientX,e.clientY)}catch{fallback();return}
  if(point)manualPoint(...xy(point));
};
host.tabIndex=0;
host.onkeydown=e=>{if($("camera").value==="Top")canvas.onkeydown(e)};
new ResizeObserver(()=>{if(active)try{view.resize()}catch{fallback()}}).observe(host);
reduced.addEventListener("change",refresh3d);
window.addEventListener("pagehide",()=>{if(active)changeView(false)});

})();
