// Three.js 0.160.1 (r160). All positions are metres east / south of the route origin.
import * as T from "./vendor/three.module.min.js";
let scene;
export function create(container,data){
  dispose();
  scene=new DrivingView(container,data);
  scene.init();
}
export function update(state){scene?.update(state)}
export function impact(event){
  if(!scene)return;
  scene.event=event;
  if(event.result==="sent"&&scene.motion)scene.motion.brake=true;
  scene.dirty=true;
}
export function resize(){scene?.resize()}
export function ground(x,y){return scene?.ground(x,y)}
export function dispose(){const old=scene;scene=null;old?.dispose()}

const V=T.Vector3,teal=0x6fe0cf, Y=new V(0,1,0);
const clamp=x=>Math.max(0,Math.min(1,x));
function mesh(parent,geometry,material,x=0,y=0,z=0){
  const m=new T.Mesh(geometry,material);
  m.position.set(x,y,z);parent.add(m);return m;
}
// Procedural scenery only. The road and vehicle still use the supplied survey points.
function atmosphere(world){
  const sky=mesh(world,new T.SphereGeometry(360,48,24),new T.ShaderMaterial({
    side:T.BackSide,depthWrite:false,
    uniforms:{night:{value:0}},
    vertexShader:`varying vec3 direction;
      void main(){
        direction=position;
        gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
      }`,
    fragmentShader:`varying vec3 direction;
      uniform float night;
      float hash(vec2 p){return fract(sin(dot(p,vec2(41.37,75.19)))*8173.19);}
      void main(){
        vec3 d=normalize(direction);
        float h=max(0.,d.y);
        vec3 lightDir=normalize(vec3(.68,.134,-.73));
        float sun=length(d-lightDir);
        vec3 col=mix(vec3(.94,.54,.36),vec3(.22,.33,.51),smoothstep(0.,.30,h));
        col=mix(col,vec3(.035,.085,.17),smoothstep(.20,.69,h));
        col=mix(col,vec3(.19,.25,.36)*exp(-h*4.)+vec3(.018,.034,.07),night);
        vec2 stars=d.xz/(d.y+1.1)*295.;
        col+=step(.996,hash(floor(stars)))*(1.-smoothstep(.03,.26,length(fract(stars)-.5)))*smoothstep(.17,.55,h)*(.24+.5*night);
        col+=mix(vec3(.85,.49,.23),vec3(.23,.4,.58),night)*(.48*exp(-sun*6.)+.58*exp(-sun*28.));
        col=mix(col,mix(vec3(1.,.965,.82),vec3(.85,.94,1.),night),1.-smoothstep(.026,.028,sun));
        float a=atan(d.x,d.z);
        for(int i=0;i<3;i++){
          float f=float(i),x=a+f*8.;
          float ridge=.077-f*.021+.022*sin(8.*x)+.014*sin(19.*x)+.006*sin(65.*x)+.002*sin(177.*x);
          vec3 hills=mix(vec3(.47,.39,.44),vec3(.16,.22,.29),f*.5);
          col=mix(col,hills*(1.-night*.62),1.-smoothstep(ridge,ridge+.001,d.y));
        }
        gl_FragColor=vec4(col,1.);
      }`
  }));
  sky.renderOrder=-10;
  return sky;
}

function glowMap(){
  const canvas=document.createElement("canvas");canvas.width=canvas.height=96;
  const ctx=canvas.getContext("2d"),g=ctx.createRadialGradient(48,48,0,48,48,48);
  for(const [stop,opacity] of [[0,1],[.1,.76],[.3,.34],[.65,.078],[1,0]])
    g.addColorStop(stop,"rgba(255,255,255,"+opacity+")");
  ctx.fillStyle=g;ctx.fillRect(0,0,96,96);
  return new T.CanvasTexture(canvas);
}
function glow(texture,color,opacity){
  return new T.MeshBasicMaterial({map:texture,color,transparent:true,opacity,
    blending:T.AdditiveBlending,depthWrite:false,side:T.DoubleSide});
}
function asphalt(){
  const c=document.createElement("canvas");c.width=256;c.height=512;
  const ctx=c.getContext("2d"),image=ctx.createImageData(c.width,c.height);
  let seed=179;
  for(let i=0;i<image.data.length;i+=4){
    seed=(Math.imul(1664525,seed)+1013904223)>>>0;
    const x=(i/4)%256, track=Math.pow(Math.cos((x-30)*Math.PI/57),8);
    const v=51+((seed>>>24)-128)*.16-track*7;
    image.data.set([v-9,v,v+12,255],i);
  }
  ctx.putImageData(image,0,0);
  const t=new T.CanvasTexture(c);t.colorSpace=T.SRGBColorSpace;
  t.wrapS=t.wrapT=T.RepeatWrapping;t.anisotropy=4;
  return t;
}

// One instanced draw per material for the visible route corridor.
function corridor(streets){
  const root=streets.root;
  function pool(geo,mat,count){
    const m=new T.InstancedMesh(geo,mat,count);m.frustumCulled=false;
    m.count=0;root.add(m);return m;
  }
  const plain=color=>new T.MeshBasicMaterial({color});
  const box=new T.BoxGeometry();
  const poles=pool(box,plain(0x344451),240);
  const luminaire=pool(box,plain(0xffecc8),48);
  const haze=pool(new T.PlaneGeometry(),glow(streets.glow,0xffbd72,.6),96);
  const pools=pool(new T.PlaneGeometry(),glow(streets.glow,0xffc184,.21),48);
  const rail=pool(box,plain(0x83919b),1200);
  const foot=pool(box,plain(0x44525c),1200);
  const reflectors=pool(box,plain(0xffc06a),180);
  const trunks=pool(box,plain(0x18222a),320);
  const leaves=pool(new T.IcosahedronGeometry(1,0),new T.MeshLambertMaterial({color:0x244038,flatShading:true}),1050);
  const all=[poles,luminaire,haze,pools,rail,foot,reflectors,trunks,leaves];
  const temp=new T.Object3D();
  function build(pos){
    for(const m of all)m.count=0;
    let distance=0;
    for(let i=1;i<streets.path.length;i++){
      const a=streets.path[i-1],b=streets.path[i],len=a.distanceTo(b);
      const start=distance;distance+=len;
      if(len<.001||Math.min(pos.distanceTo(a),pos.distanceTo(b))>345+len)continue;
      const dx=(b.x-a.x)/len,dz=(b.z-a.z)/len,yaw=Math.atan2(dx,dz);
      function put(m,t,side,y,w,h,l,rot=0,pitch=0){
        if(m.count>=m.instanceMatrix.count)return;
        temp.position.set(a.x+t*dx-side*dz,y,a.z+t*dz+side*dx);
        temp.rotation.set(pitch,yaw+rot,0,"YXZ");temp.scale.set(w,h,l);
        temp.updateMatrix();m.setMatrixAt(m.count++,temp.matrix);
      }
      function every(step,offset,fn){
        for(let n=Math.ceil((start-offset)/step);n*step+offset<distance;n++)
          fn(n*step+offset-start,n);
      }
      put(rail,len/2,6.33,.64,.12,.2,len+.12);
      put(foot,len/2,6.33,.19,.22,.42,len+.12);
      every(6,1,(t,n)=>{
        put(foot,t,6.33,.48,.13,.75,.14);
        put(reflectors,t,6.257,.66,.035,.095,.24);
        if(n%2===0)put(reflectors,t,-2,.023,.094,.03,.22);
      });
      every(38,16,(t,n)=>{
        const side=n%2===0?-3.45:6.86,sign=Math.sign(1.85-side),x=side+sign*2.5;
        put(poles,t,side,3.85,.13,7.9,.13);
        put(poles,t,side+sign*1.25,7.73,2.65,.105,.13);
        put(luminaire,t,x,7.65,.84,.105,.36);
        put(haze,t,x,7.61,5.5,4,1);
        put(haze,t,x,7.61,5.5,4,1,Math.PI/2);
        put(pools,t,x+sign*1.2,.022,12,23,1,0,-Math.PI/2);
      });
      every(5,2,(t,n)=>{
        const rand=k=>Math.abs(Math.sin(n*13.19+k*7.36));
        for(const sign of [-1,1]){
          const side=1.85+sign*(11+rand(sign)*20),h=3+rand(4+sign)*6;
          put(trunks,t,side,h*.33,.34,h*.7,.34);
          for(let k=0;k<3;k++){
            put(leaves,t+k*.6,side+k-1,h*(k===1 ? .83:.63),h*.34,h*.37,h*.33,rand(k)*3);
          }
        }
      });
    }
    for(const m of all)m.instanceMatrix.needsUpdate=true;
  }
  return {build,all,leaves,pools,haze};
}

function sedan(parent,texture){
  const body=new T.Group();parent.add(body);
  const shell=new T.MeshStandardMaterial({color:0xb6c9db,roughness:.25,metalness:.33});
  const glass=new T.MeshStandardMaterial({color:0x102139,roughness:.28});
  glass.transparent=true;glass.opacity=.87;
  const rubber=new T.MeshLambertMaterial({color:0x101217});
  const lit=color=>new T.MeshBasicMaterial({color});
  const brake=lit(0xc42332),amber=lit(0xffac30),lamp=lit(0xe1ffff);
  const cube=new T.BoxGeometry();
  function box(mat,x,y,z,w,h,l){
    const m=mesh(body,cube,mat,x,y,z);m.scale.set(w,h,l);m.castShadow=true;return m;
  }
  // Cross sections taper the hood, shoulder, glasshouse and trunk.
  function hull(mat,rows){
    const vertices=[],indices=[];
    for(const [i,[y,w,front,rear]] of rows.entries()){
      for(const [x,z] of [[-w+.14,front],[w-.14,front],[w,front+.2],[w,rear-.2],
        [w-.14,rear],[-w+.14,rear],[-w,rear-.2],[-w,front+.2]])vertices.push(x,y,z);
      if(i)for(let j=0;j<8;j++){
        const a=(i-1)*8+j,b=(i-1)*8+(j+1)%8;
        indices.push(a,a+8,b,b,a+8,b+8);
      }
    }
    const end=(rows.length-1)*8;
    for(let j=1;j<7;j++)indices.push(end,end+j+1,end+j);
    const g=new T.BufferGeometry();
    g.setAttribute("position",new T.Float32BufferAttribute(vertices,3));g.setIndex(indices);
    const flat=g.toNonIndexed();g.dispose();flat.computeVertexNormals();
    mesh(body,flat,mat).castShadow=true;
  }
  hull(shell,[[.23,.86,-2.16,2.15],[.55,.94,-2.32,2.27],[.8,.93,-2.26,2.25],[.94,.84,-1.29,1.99]]);
  hull(glass,[[.91,.86,-1.34,1.76],[1.43,.69,-.55,.92]]);
  hull(shell,[[1.42,.71,-.57,.94],[1.49,.64,-.47,.82]]);
  box(rubber,0,.37,2.224,1.55,.15,.1);
  box(rubber,0,.73,2.253,1.72,.15,.042);
  box(brake,0,.76,2.28,1.61,.032,.025);
  box(brake,0,1.405,1.005,.54,.04,.04);
  box(rubber,0,.52,-2.29,1.18,.23,.1);
  const metal=lit(0x8799a8), trim=lit(0x10161f),plate=lit(0xd5dbd6);
  box(trim,0,.94,2.003,1.57,.046,.11);
  box(trim,0,.525,2.272,.58,.178,.032);
  box(plate,0,.53,2.292,.49,.119,.017);
  box(trim,0,.285,2.19,1.45,.103,.088);
  box(glass,0,1.492,.2,1.07,.014,1.06);
  for(let i=-3;i<=3;i++)box(trim,i*.057,.535,2.304,.026,.064,.012);
  const tail=glow(texture,0xff2020,.53);
  const beams=glow(texture,0xc1e6ff,.39);
  // Floor pan, sills and rear axle remain visible in a roof-down rest.
  box(rubber,0,.232,0,1.67,.075,4.12);
  box(trim,0,.19,0,1.19,.044,2.97);
  for(const z of [-1.43,1.43])box(metal,0,.198,z,1.58,.067,.106);
  for(const x of [-.67,.67])box(trim,x,.186,0,.085,.055,3.43);
  const wheels=[],spill=[];
  for(const sign of [-1,1]){
    box(trim,sign*.938,.374,0,.038,.095,2.16);
    box(metal,sign*.936,.75,.77,.025,.034,.21);
    box(metal,sign*.936,.75,-.09,.025,.034,.21);
    box(brake,sign*.699,.695,2.296,.038,.13,.016);
    box(trim,sign*.64,.33,2.236,.34,.103,.042);
    box(metal,sign*.64,.33,2.261,.24,.045,.021);
    box(lit(0xffb6aa),sign*.625,.765,2.313,.28,.018,.013);
    const bloom=mesh(body,new T.PlaneGeometry(1.88,.68),tail,sign*.65,.73,2.33);
    bloom.rotation.x=-.24;
    const reflection=mesh(body,new T.PlaneGeometry(1.6,3.6),tail,sign*.66,.043,2.79);
    reflection.rotation.x=-Math.PI/2;
    const beam=mesh(body,new T.PlaneGeometry(6.7,20),beams,sign*.9,.037,-9.5);
    beam.rotation.x=-Math.PI/2;spill.push(beam,reflection);
    box(glass,sign*1.005,1,-.88,.21,.12,.23);
    box(shell,sign*.775,1.17,.18,.05,.55,.09).rotation.z=sign*.315;
    box(lamp,sign*.62,.72,-2.308,.34,.1,.045);
    box(brake,sign*.642,.725,2.288,.38,.087,.04);
    box(amber,sign*.811,.84,2.189,.136,.058,.079);
    box(amber,sign*.81,.64,-2.295,.105,.056,.05);
    for(const z of [-1.45,1.45]){
      const wheel=new T.Group();body.add(wheel);wheels.push(wheel);
      wheel.position.set(sign*.87,.345,z);
      function disc(r,h,m,x){
        mesh(wheel,new T.CylinderGeometry(r,r,h,20),m,x).rotation.z=Math.PI/2;
      }
      disc(.34,.246,rubber,0);disc(.215,.025,glass,sign*.125);
      for(let i=0;i<5;i++){
        const spoke=mesh(wheel,cube,shell,sign*.142);
        spoke.scale.set(.02,.38,.035);spoke.rotation.x=i*Math.PI/5;
      }
    }
  }
  const puff=mesh(body,new T.SphereGeometry(.21,12,8),
    new T.MeshBasicMaterial({color:0xffffff,transparent:true,depthWrite:false}),-.31,1.17,-.52);
  const ring=mesh(parent,new T.RingGeometry(2.85,3,64),
    new T.MeshBasicMaterial({color:0xff565d,transparent:true,depthWrite:false,side:T.DoubleSide}),0,.045);
  ring.rotation.x=-Math.PI/2;
  return {body,tail,beams,lamp,spill,brake,amber,wheels,puff,ring};
}

// Static road batches. Refill only when the vehicle leaves the central tile.
class Streets{
  constructor(root,texture){
    this.glow=texture;
    this.root=root;this.parts=new Map();this.temp=new T.Object3D();this.corridor=corridor(this);
  }
  setRoute(points,roads){
    this.origin=points[0];
    this.path=points.map(p=>this.local(p));
    this.lines=[];
    for(const line of roads){
      let a=this.local(line[0]);
      for(let i=1;i<line.length;i++){
        const b=this.local(line[i]);
        this.lines.push([a,b]);a=b;
      }
    }
    this.center=null;
  }
  local(p){return new V((p[1]-this.origin[1])*111000*.94,0,(this.origin[0]-p[0])*111000)}
  geo(p){return [this.origin[0]-p.z/111000,this.origin[1]+p.x/(111000*.94)]}
  batch(name,color,capacity){
    if(!this.parts.has(name)){
      const m=new T.InstancedMesh(new T.BoxGeometry(),new T.MeshBasicMaterial({color}),capacity);
      if(name==="road"){
        m.material.color.set(0xffffff);m.material.map=asphalt();
        m.material.onBeforeCompile=shader=>{
          shader.vertexShader=shader.vertexShader.replace("#include <uv_vertex>","#include <uv_vertex>\n vMapUv.y*=length(instanceMatrix[2].xyz)/16.;");
        };
      }
      this.root.add(m);m.frustumCulled=false;this.parts.set(name,m);
    }
    const m=this.parts.get(name);m.count=0;return m;
  }
  draw(pos){
    if(this.center&&this.center.distanceTo(pos)<95)return;
    this.center=pos.clone();this.corridor.build(pos);
    const asphalt=this.batch("road",0x333d47,1700),line=this.batch("line",0xb9c5ca,2150);
    const local=this.batch("side",0x28363c,2200),posts=this.batch("post",0x8e9ca2,160);
    const guide=this.batch("guide",0x3ba89d,850),tips=this.batch("tips",teal,160);
    const obj=this.temp;
    function rect(m,x,y,z,w,h,l,angle){
      if(m.count>=m.instanceMatrix.count)return;
      obj.position.set(x,y,z);obj.rotation.y=angle;obj.scale.set(w,h,l);obj.updateMatrix();
      m.setMatrixAt(m.count++,obj.matrix);
    }
    function segment(a,b,main,offset=0){
      const dx=b.x-a.x,dz=b.z-a.z,len=Math.hypot(dx,dz);
      if(len<.001)return 0;
      const t=clamp(((pos.x-a.x)*dx+(pos.z-a.z)*dz)/(len*len));
      if(Math.hypot(a.x+t*dx-pos.x,a.z+t*dz-pos.z)>(main?350:265))return len;
      const yaw=Math.atan2(dx,dz);
      function strip(m,side,y,w,l=len+.12,at=len/2,h=.006){
        rect(m,a.x+(dx*at-dz*side)/len,y,a.z+(dz*at+dx*side)/len,w,h,l,yaw);
      }
      if(!main){strip(local,0,-.055,5);return len}
      strip(asphalt,1.85,-.006,8.6,len+.35);
      for(const side of [-1.96,5.66])strip(line,side,.006,.12);
      strip(guide,0,.009,.14);
      for(let i=-(offset%10);i<len;i+=10){
        const start=Math.max(0,i),end=Math.min(i+3.5,len);
        if(end>start)strip(line,1.85,.01,.14,end-start,(end+start)/2);
      }
      for(let i=(20-offset%20)%20;i<len;i+=20)for(const side of [-2.85,6.55]){
        strip(posts,side,.42,.12,.12,i,.92);strip(tips,side,.79,.135,.14,i,.09);
      }
      return len;
    }
    for(const [a,b] of this.lines)segment(a,b,false);
    let length=0;
    for(let i=1;i<this.path.length;i++)length+=segment(this.path[i-1],this.path[i],true,length);
    // Extend the pavement only at the ends, keeping the guide on the actual route.
    for(const [a,b] of [[this.path[0],this.path[1]],[this.path.at(-1),this.path.at(-2)]]){
      const d=a.clone().sub(b).normalize(),side=a===this.path[0]?-1:1;
      rect(asphalt,a.x+12*d.x-side*1.85*d.z,-.008,a.z+12*d.z+side*1.85*d.x,8.6,.006,24.1,Math.atan2(d.x,d.z));
    }
    for(const m of this.parts.values())m.instanceMatrix.needsUpdate=true;
  }
}

// Side cutaway of the restraint system, rendered by the existing WebGL context.
function cockpit(){
  const world=new T.Scene(),camera=new T.OrthographicCamera(-1.35,1.35,1,-1,.05,16);
  world.background=new T.Color(0x12191f);
  camera.position.set(2.7,1.95,-3.6);camera.lookAt(0,.95,.02);
  world.add(new T.HemisphereLight(0xffffff,0x748799,1.85));
  const key=new T.DirectionalLight(0xdff3ff,2);key.position.set(3,4,-3);world.add(key);
  const cube=new T.BoxGeometry(),foam=new T.SphereGeometry(1,24,16);
  const mat=color=>new T.MeshStandardMaterial({color,roughness:.68});
  const charcoal=mat(0x283641),leather=mat(0x526676),metal=mat(0x9cacb7);
  const harness=mat(teal),lock=mat(0xff623a),fabric=mat(0xf4fbff);
  function block(m,x,y,z,w,h,d,rx=0){
    const part=mesh(world,cube,m,x,y,z);part.scale.set(w,h,d);part.rotation.x=rx;return part;
  }
  block(charcoal,0,.16,.04,1.26,.12,1.92);
  block(charcoal,0,.36,.37,.8,.34,.76);
  block(leather,0,.54,.28,.88,.18,.81);
  block(charcoal,0,1,.66,.87,1,.23,.15);
  block(leather,0,1,.53,.68,.89,.18,.15);
  for(const x of [-1,1]){
    block(metal,x*.15,1.5,.71,.035,.28,.035);
    block(leather,x*.375,1,.47,.13,.85,.23,.15);
  }
  block(leather,0,1.69,.7,.57,.29,.22,.13);
  const buckle=block(lock,-.46,.67,.11,.12,.18,.14);
  const strap=block(harness,0,0,0,1,1,1);
  const lap=block(harness,0,.665,.112,.94,.071,.055);
  const down=new V(0,1,0);
  const rim=mesh(world,new T.TorusGeometry(.32,.034,8,32),metal,0,1.03,-.58);
  rim.rotation.x=-.3;
  block(charcoal,0,1.03,-.58,.59,.08,.08);
  block(charcoal,0,1.03,-.58,.25,.22,.12);
  block(charcoal,0,.88,-.79,.14,.13,.46,-.62);
  const bag=mesh(world,foam,fabric,0,1.08,-.4);
  function update(belt,deploy,amount,tension){
    const a=new V(.49,1.55,.41),b=belt?new V(-.45,.68,.1):new V(.49,.57,.41);
    b.z+=belt?tension*.1:0;
    strap.position.lerpVectors(a,b,.5);
    strap.scale.set(.085,a.distanceTo(b),.044);
    strap.quaternion.setFromUnitVectors(down,a.sub(b).normalize());
    buckle.material=belt?harness:lock;lap.visible=belt;
    bag.visible=deploy;
    bag.scale.set(.46*amount,.43*amount,.37*amount);
    bag.position.z=-.53+.35*amount;
  }
  return {world,camera,update};
}

// All effects are visual. Only the vehicle's decision unlocks crash effects.
function vehicleFX(parent,texture){
  const rubber=new T.MeshBasicMaterial({color:0x0c1016,transparent:true,opacity:.78,depthWrite:false});
  const tracks=new T.Group();parent.add(tracks);
  for(const x of [-.87,.87]){
    const mark=mesh(tracks,new T.PlaneGeometry(.225,1),rubber,x,.029,0);
    mark.rotation.x=-Math.PI/2;
  }
  const hole=new T.Group();parent.add(hole);
  for(let i=0;i<3;i++){
    const rim=mesh(hole,new T.CircleGeometry(1,19),new T.MeshBasicMaterial({color:[0x737177,0x382f2c,0x0c1013][i]}),0,.032+.003*i);
    rim.rotation.x=-Math.PI/2;rim.scale.set(.57-i*.09,.76-i*.11,1);
    const points=rim.geometry.attributes.position;
    for(let j=1;j<points.count;j++){
      const k=1+.12*Math.sin((j%19)*31.4+j*2.8);
      points.setXYZ(j,points.getX(j)*k,points.getY(j)*k,0);
    }
  }
  const dust=[];
  for(let i=0;i<14;i++){
    const material=new T.SpriteMaterial({map:texture,color:0xc6d1d8,transparent:true,depthWrite:false});
    const puff=new T.Sprite(material);parent.add(puff);dust.push(puff);
  }
  const fragments=[],stone=new T.IcosahedronGeometry(.05,0);
  const shard=new T.MeshLambertMaterial({color:0x706e67});
  for(let i=0;i<14;i++)fragments.push(mesh(parent,stone,shard));
  return {tracks,hole,dust,fragments};
}

function animateVehicle(view,now){
  const {car:c,state:s,event:e,fx}=view;
  const age=e?Math.max(0,(now-e.at)/1000):0;
  const crash=e?.result==="possible crash",low=e?.result==="below threshold";
  const braking=low&&e.preset==="Hard braking",pot=low&&e.preset==="Pothole";
  const data=e?.data||s,side=data.direction,roll=crash&&data.rollover;
  const impactX=side==="Left"?-1:side==="Right"?1:0;
  const impactZ=side==="Front"?-1:side==="Rear"?1:0;
  const motion=!s.reduced;
  const strength=Math.min(1,.25+(data.g||0)/12);
  const pulse=(start,duration)=>motion?Math.sin(Math.PI*clamp((age-start)/duration)):0;
  const travel=clamp(age/1.15);
  const rollSign=side==="Left"?-1:1;
  const turn=roll?rollSign*Math.PI*(motion?travel*travel*(3-2*travel):1):0;
  const bump=low&&!braking?(pulse(0,.26)+.68*pulse(.29,.27)):0;
  const pitSide=impactX||1;
  const jolt=crash&&motion?strength*Math.sin(age*8)*Math.exp(-age*3.6):0;
  const dive=braking?pulse(0,.88):e?.result==="sent"&&e.preset!=="Pothole"?pulse(0,.4)*.4:0;
  const pitch=-.095*dive+.042*bump+.11*impactZ*jolt;
  const lean=turn+.105*bump*pitSide-.16*impactX*jolt;
  const spin=crash?(.21*(impactX||impactZ)*strength*(motion?clamp(age*3):1)):0;
  c.body.rotation.set(pitch,spin,lean,"YXZ");
  view.contact.position.x=-rollSign*(roll?1.32*Math.abs(turn)/Math.PI:0);
  const sine=Math.abs(Math.sin(turn)),cosine=Math.cos(turn);
  const lift=Math.max(.94*sine-.2*cosine,.7*sine-1.49*cosine,0);
  c.body.position.set(-impactX*jolt*1.35-rollSign*(roll?1.32*Math.abs(turn)/Math.PI:0),
    lift+.08*bump+(roll ? .17*pulse(0,1.15)+.06*pulse(1.15,.35):0),-impactZ*jolt*1.15);
  for(const [i,wheel] of c.wheels.entries()){
    wheel.rotation.x=view.wheelAngle;
    const compression=roll?0:pitch*wheel.position.z-lean*wheel.position.x;
    wheel.position.y=.345+compression-c.body.position.y*(roll?0:1);
    if(pot&&Math.sign(wheel.position.x)===pitSide)wheel.position.y-=.075*pulse(i%2 ? .29:0,.2);
  }
  const stopping=braking||crash||(e?.result==="sent"&&e.preset!=="Pothole");
  const lights=stopping&&age<1.65;
  const engine=s.engine;
  // The engine switch is a signal, never a command to change route speed.
  const idle=motion&&engine&&!e&&!s.playing&&now-view.ignition<850;
  if(idle)c.body.position.y+=.014*Math.sin((now-view.ignition)*.048)*Math.exp(-(now-view.ignition)/340);
  c.lamp.color.set(engine?0xe1ffff:0x384047);
  c.tail.opacity=lights ? .92:engine ? .47:0;
  c.brake.color.set(lights?0xff5144:engine?0xb6202d:0x49151c);
  c.amber.color.set(crash&&(s.reduced||age%1<.5)?0xffae27:0x492a23);
  for(const light of c.spill)light.visible=(!roll||age<.13)&&(light.material===c.beams?engine:true);
  c.ring.visible=crash;c.ring.material.opacity=s.reduced ? .54:.48+.15*Math.cos(age*4);
  const deployed=crash&&data.airbag;
  const amount=motion?clamp(age*6.5)*(1-.42*clamp((age-1)/1.7)):1;
  c.puff.visible=!!deployed;c.puff.scale.setScalar(amount*1.15);c.puff.material.opacity=.95;
  const stopLength=Math.min(16,(data.speed/3.6)**2/17);
  fx.tracks.visible=!!(braking||crash)&&stopLength>.2;
  const length=stopLength*(motion?1-(1-clamp(age/.7))**2:1);
  fx.tracks.scale.z=Math.max(.001,length);fx.tracks.position.z=1.45+length/2;
  fx.hole.visible=!!pot;
  fx.hole.position.set(pitSide*.93,0,motion?-1.46+4.74*clamp(age/.5):3.28);
  for(let i=0;i<fx.dust.length;i++){
    const dust=fx.dust[i],t=age-i*.036;
    dust.visible=!!(motion&&fx.tracks.visible&&t>=0&&t<1.36);
    if(dust.visible){
      const r=.54+t*1.94;
      dust.scale.set(r,r,1);dust.material.opacity=.48*(1-t/1.36);
      dust.position.set((i%2?1:-1)*(.88+.52*t),.17+t*(.51+.21*Math.sin(i)),1.51+t*2+i*.14);
    }
    const chip=fx.fragments[i],u=age*(1.2+.06*i);
    chip.visible=!!(motion&&pot&&u<1);
    if(chip.visible)chip.position.set(pitSide*(1+u*.87)+Math.sin(i)*u,.07+1.5*u*(1-u),1.34+u*(1+i*.14));
  }
  view.cabin.update(crash?data.belt:s.belt,deployed,amount,stopping?pulse(0,.5):0);
  view.showCabin=crash||s.camera==="Cabin"||now<view.previewUntil;
  view.cabinLabel=(crash?data.belt:s.belt)?"Belt fastened":"Belt open";
  if(deployed)view.cabinLabel+=" / Airbag deployed";
  else if(!crash&&s.airbag)view.cabinLabel+=" / Airbag armed";
}

function renderCabin(view){
  const {renderer:r,cabin,host,state:s}=view;
  const w=host.clientWidth,h=host.clientHeight,full=s.camera==="Cabin";
  const visible=view.showCabin&&(full||(w>515&&h>440));
  view.caption.hidden=!visible;
  if(!visible)return;
  const width=full?w:Math.round(Math.min(216,w*.29)),height=full?h:Math.round(width*.74);
  const onRight=!full&&view.event?.result==="possible crash"&&view.event.data?.rollover&&view.event.data.direction!=="Left";
  const x=full?0:onRight?w-width-16:16,y=full?0:120;
  view.caption.style.left=onRight?"auto":"16px";
  view.caption.style.right=onRight?"16px":"auto";
  if(view.caption.textContent!==view.cabinLabel)view.caption.textContent=view.cabinLabel;
  view.caption.style.width=full?"auto":width+"px";
  view.caption.style.bottom=full?"94px":"88px";
  const aspect=width/height,span=Math.max(1.11,1.35/aspect)*(full?1.48:1);
  Object.assign(cabin.camera,{left:-aspect*span,right:aspect*span,top:span,bottom:-span});
  cabin.camera.updateProjectionMatrix();
  r.setScissorTest(true);r.setScissor(x,y,width,height);r.setViewport(x,y,width,height);
  r.render(cabin.world,cabin.camera);
  r.setScissorTest(false);r.setViewport(0,0,w,h);
}

class DrivingView{
  constructor(host,data){
    this.host=host;this.data=data;
    this.fail=()=>{if(scene===this)data.onFailure()};
    this.visibility=()=>{
      cancelAnimationFrame(this.frame);
      this.last=null;this.dirty=true;
      if(!document.hidden)this.frame=requestAnimationFrame(this.loop);
    };
    this.loop=now=>{
      try{
        if(document.hidden||scene!==this)return;
        const elapsed=this.last?now-this.last:16;
        this.last=now;
        if(!this.low){
          this.slow=elapsed>1000/35?(this.slow||0)+elapsed:Math.max(0,(this.slow||0)-2*elapsed);
          if(this.slow>1800){
            this.low=true;this.renderer.shadowMap.enabled=false;this.world.fog.near=30;
            this.world.fog.far=125;this.streets.corridor.haze.visible=false;this.resize();
          }
        }
        if(this.state)this.render(now,Math.min(.08,elapsed/1000));
        this.frame=requestAnimationFrame(this.loop);
      }catch{this.fail()}
    };
  }
  init(){
    const r=this.renderer=new T.WebGLRenderer({antialias:true,alpha:false,powerPreference:"high-performance"});
    r.domElement.addEventListener("webglcontextlost",this.fail);
    r.debug.onShaderError=()=>{throw Error("Shader unavailable")};
    this.host.append(r.domElement);
    this.world=new T.Scene();
    this.sky=atmosphere(this.world);this.glow=glowMap();
    this.world.fog=new T.Fog(0x344556,27,206);
    this.camera=new T.PerspectiveCamera(48,1,.15,460);
    this.aim=new V();
    this.hemi=new T.HemisphereLight(0xb4d7ff,0x695c5a,1.64);this.world.add(this.hemi);
    const sun=this.sun=new T.DirectionalLight(0xffd4ad,2.65);
    sun.castShadow=true;sun.shadow.mapSize.set(512,512);
    Object.assign(sun.shadow.camera,{left:-6,right:6,top:6,bottom:-6,near:.1,far:40});
    sun.shadow.normalBias=.035;
    this.world.add(sun,sun.target);r.shadowMap.enabled=true;
    this.floor=mesh(this.world,new T.PlaneGeometry(900,900),new T.MeshBasicMaterial({color:0x142521}),0,-.092);
    this.floor.rotation.x=-Math.PI/2;
    this.shadow=mesh(this.world,new T.PlaneGeometry(15,15),new T.ShadowMaterial({opacity:.4}));
    this.shadow.rotation.x=-Math.PI/2;this.shadow.receiveShadow=true;
    this.root=new T.Group();this.world.add(this.root);
    this.car=sedan(this.root,this.glow);
    this.fx=vehicleFX(this.root,this.glow);
    this.cabin=cockpit();this.previewUntil=0;
    this.caption=document.createElement("div");
    this.caption.className="restraint";this.caption.hidden=true;this.host.append(this.caption);
    const contact=this.contact=mesh(this.root,new T.CircleGeometry(1,32),new T.MeshBasicMaterial({color:0x080d11,transparent:true,opacity:.6}),0,.028);
    contact.rotation.x=-Math.PI/2;contact.scale.set(1.12,2.35,1);
    this.streets=new Streets(this.world,this.glow);
    this.trail=new T.InstancedMesh(new T.BoxGeometry(.15,.004,1),new T.MeshBasicMaterial({color:teal}),256);
    this.trail.frustumCulled=false;this.world.add(this.trail);
    this.resize();
    document.addEventListener("visibilitychange",this.visibility);this.visibility();
  }
  resize(){
    const w=this.host.clientWidth,h=this.host.clientHeight;
    if(!w||!h)return;
    this.dirty=true;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio||1,this.low ? .8 : 1.5));
    this.renderer.setSize(w,h,false);this.camera.aspect=w/h;this.camera.updateProjectionMatrix();
  }
  update(s){
    this.dirty=true;
    const night=s.night;
    this.sky.material.uniforms.night.value=night?1:0;
    this.world.fog.color.set(night?0x122032:0x344556);
    this.sun.intensity=night?1.12:2.65;
    this.sun.color.set(night?0x92bdff:0xffd4ad);
    this.hemi.intensity=night ? .95:1.64;
    this.streets.corridor.pools.material.opacity=night ? .42:.21;
    this.car.beams.opacity=night ? .7:.39;
    const prev=this.state;this.state=s;
    if(prev&&!prev.engine&&s.engine)this.ignition=performance.now();
    if(prev&&(prev.belt!==s.belt||prev.airbag!==s.airbag))this.previewUntil=performance.now()+4000;
    if(!prev||s.revision!==prev.revision){
      this.previewUntil=0;
      this.event=null;this.snap=true;
      this.streets.setRoute(s.path,this.data.roads);
      this.wheelAngle=0;
    }
    if(s.manual||this.snap||prev?.pos!==s.pos){
      const end=this.streets.local(s.pos);
      const start=s.manual||this.snap?end:this.root.position.clone();
      this.motion={start,end,at:performance.now(),duration:s.speed?Math.min(700,3600*start.distanceTo(end)/s.speed):0};
    }
  }
  ground(x,y){
    const r=this.renderer.domElement.getBoundingClientRect(),ray=new T.Raycaster();
    ray.setFromCamera({x:2*(x-r.left)/r.width-1,y:1-2*(y-r.top)/r.height},this.camera);
    const p=ray.ray.intersectPlane(new T.Plane(Y,0),new V());
    return p&&this.streets.geo(p);
  }
  render(now,dt){
    const s=this.state,{start,end,at,duration}=this.motion,root=this.root;
    const reduced=s.reduced, e=this.event,age=e?(now-e.at)/1000:Infinity;
    const crash=e?.result==="possible crash";
    const fraction=reduced||!duration?1:clamp((now-at)/duration);
    // Decelerate into the final measured position on an accepted impact.
    const progress=this.motion.brake ? 1-(1-fraction)**3 : fraction;
    if(!(now-this.ignition<900)&&!this.dirty&&progress===1&&age>3&&(!crash||reduced)&&!this.previewUntil)return;
    if(now>=this.previewUntil)this.previewUntil=0;
    const p=start.clone().lerp(end,progress);
    if(!this.snap&&!s.manual)this.wheelAngle-=root.position.distanceTo(p)/.34;
    root.position.copy(p);root.rotation.y=-s.angle;
    this.streets.draw(p);
    // Only colour the actual route behind the vehicle, including bends.
    const trail=this.trail, segment=this.streets.temp;
    trail.count=0;
    let tail=p;
    if(!s.manual)for(let i=s.index-1;i>=0&&trail.count<256;i--){
      const head=this.streets.path[i],len=head.distanceTo(tail);
      if(len>.001){
        segment.position.lerpVectors(head,tail,.5);segment.position.y=.021;
        segment.rotation.y=Math.atan2(tail.x-head.x,tail.z-head.z);
        segment.scale.set(1,1,len);segment.updateMatrix();
        trail.setMatrixAt(trail.count++,segment.matrix);
      }
      if(head.distanceTo(p)>195)break;
      tail=head;
    }
    trail.instanceMatrix.needsUpdate=true;
    const c=this.car;
    for(const wheel of c.wheels)wheel.rotation.x=this.wheelAngle;
    animateVehicle(this,now);
    this.floor.position.set(p.x,-.092,p.z);this.shadow.position.set(p.x,.018,p.z);
    this.sun.position.copy(p).add(new V(6,12,-5));this.sun.target.position.copy(p);
    const top=s.camera==="Top",cine=s.camera==="Cinematic";
    const shake=!reduced&&progress<1&&s.speed>105 ? .014*Math.sin(now*.022):0;
    const offset=top?new V(0,60,.08):new V(cine?5.45:0,(cine?1.94:3.15)+shake,cine?5.7:9.3);
    offset.applyAxisAngle(Y,-s.angle);
    const target=new V(0,top?0:.68,top?0:cine?-.7:-4.55).applyAxisAngle(Y,-s.angle);
    const ease=this.snap||reduced?1:1-Math.exp(-dt*7);
    this.offset=(this.offset||new V()).lerp(offset,ease);
    this.aim.lerp(target,ease);
    this.camera.position.copy(p).add(this.offset);
    this.camera.lookAt(p.clone().add(this.aim));
    this.dirty=progress<1||this.offset.distanceToSquared(offset)>.0000001||this.aim.distanceToSquared(target)>.0000001;
    this.snap=false;
    this.sky.position.copy(this.camera.position);
    this.renderer.render(this.world,this.camera);
    renderCabin(this);
  }
  dispose(){
    cancelAnimationFrame(this.frame);
    document.removeEventListener("visibilitychange",this.visibility);
    const r=this.renderer;
    if(!r)return;
    r.domElement.removeEventListener("webglcontextlost",this.fail);
    const resources=new Set();
    this.caption?.remove();
    for(const world of [this.world,this.cabin?.world])world?.traverse(o=>{
      if(o.geometry)resources.add(o.geometry);
      if(o.material)resources.add(o.material);
      if(o.material?.map)resources.add(o.material.map);
      if(o.isInstancedMesh)resources.add(o);
    });
    resources.forEach(v=>v.dispose());
    this.sun?.shadow.dispose();r.dispose();r.forceContextLoss();r.domElement.remove();
  }
}
