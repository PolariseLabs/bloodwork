// The hero illustration as blood in motion. The SVG stays the source of the
// artwork and the fallback. Its strands are streamlines in one viscous fluid:
// every point is moved by the same smooth field, so strands cannot cross or
// come loose. Red cells ride the flow, fastest mid-stream, and surge with
// each heartbeat.
(() => {
  const art = document.querySelector('.art');
  const picture = art.querySelector('img');
  const canvas = art.querySelector('.vessels');
  const bed = art.querySelector('.bed');
  const trees = [...art.querySelectorAll('.tree')];
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const N = 128;                     // nodes along each strand
  const CELL = 16;                   // fluid grid spacing, artwork units
  const DRAG = 9, THICK = 5.5, RETURN = 2.6, FASTEST = 520;
  const LENS = 46, OPEN = .8;        // how the fluid opens around the pointer
  const SPEED = 660;                 // pulse speed, artwork units per second
  const REST = 5200;                 // ms between heartbeats

  let gl, scene, source = '';
  let frame = 0, timer = 0, last = 0, clock = 0, visible = false;
  let pulses = [], drops = [];
  const edits = [0,0,0];
  const surge = [0,0,0];
  let hovered = -1;
  const mouse = {x:0,y:0,sx:0,sy:0,vx:0,vy:0,on:false,force:0,press:0,light:0};

  /* Geometry */

  // Points at even distances along "M L C H", continuing straight past the end.
  function trace(d) {
    const n = d.match(/-?\d+(\.\d+)?/g).map(Number);
    const [x0,y0,x1,y1,ax,ay,bx,by,x2,y2,end] = n;
    const line = [[x0,y0],[x1,y1]];
    for (let i=1;i<=80;i++) {
      const t=i/80, q=1-t;
      line.push([q*q*q*x1+3*q*q*t*ax+3*q*t*t*bx+t*t*t*x2, q*q*q*y1+3*q*q*t*ay+3*q*t*t*by+t*t*t*y2]);
    }
    let length = 0;
    const at = line.map((p,i) => i ? length += Math.hypot(p[0]-line[i-1][0],p[1]-line[i-1][1]) : 0);
    return {line, at, pane:length, length:length+end-x2};
  }
  function sample({line,at,pane},s) {
    if (s>=pane) {const p=line[line.length-1]; return [p[0]+s-pane,p[1]]}
    let i=1;
    while (at[i]<s) i++;
    const f=(s-at[i-1])/(at[i]-at[i-1]);
    return [line[i-1][0]+f*(line[i][0]-line[i-1][0]), line[i-1][1]+f*(line[i][1]-line[i-1][1])];
  }

  function build(svg) {
    const [,,W,H] = svg.getAttribute('viewBox').split(' ').map(Number);
    const read = (kind,id) => {
      const found = [...svg.querySelectorAll(`path[stroke="url(#${id})"]`)];
      return found.map((path,i) => ({kind, bundle:Math.floor(i/(found.length/3)), ...trace(path.getAttribute('d')),
        width:+path.getAttribute('stroke-width'), alpha:+path.getAttribute('opacity')}));
    };
    const pale = read(1,'milk'), red = read(0,'strand'), strands = [...pale,...red];
    const S = strands.length, step = Math.max(...strands.map(s=>s.length))/(N-1);
    const x=new Float32Array(S*N), y=new Float32Array(S*N), nx=new Float32Array(S*N), ny=new Float32Array(S*N), lane=new Float32Array(S*N);
    strands.forEach((strand,k) => {
      const p = Array.from({length:N},(_,i) => sample(strand,i*step));
      p.forEach(([a,b],i) => {
        const [c,d]=p[Math.max(0,i-1)], [e,f]=p[Math.min(N-1,i+1)], l=Math.hypot(e-c,f-d), j=k*N+i;
        x[j]=a; y[j]=b; nx[j]=-(f-d)/l; ny[j]=(e-c)/l;
      });
      strand.first = !k || strands[k-1].bundle!==strand.bundle || strands[k-1].kind!==strand.kind;
      if (!strand.first) strands[k-1].last=false;
      strand.last = true;
    });
    // Distance from the middle of the bundle, so a pulse can swell it.
    for (let a=0;a<S;) {
      let b=a; while(!strands[b].last)b++;
      for (let k=a;k<=b;k++) for (let i=0;i<N;i++) {
        const j=k*N+i, m=a*N+i, o=b*N+i;
        lane[j]=(x[j]-(x[m]+x[o])/2)*nx[j]+(y[j]-(y[m]+y[o])/2)*ny[j];
      }
      a=b+1;
    }
    const panes = [...svg.querySelectorAll('rect[rx]')].slice(-3).map(r => ['x','y','width','height'].map(a=>+r.getAttribute(a)));
    return {W,H,strands,pale:pale.length,S,step,x,y,nx,ny,lane,panes,
      fluid:pool(W,H), cells:cells(strands,pale.length,W), pos:new Float32Array(S*N*4),
      glow:new Float32Array(3*N), edit:new Float32Array(S), editing:new Float32Array(S)};
  }

  function pool(W,H) {
    const w=Math.ceil(W/CELL)+5, h=Math.ceil(H/CELL)+5, make=() => new Float32Array(w*h);
    return {w,h,vx:make(),vy:make(),dx:make(),dy:make(),p:make(),div:make(),swap:make()};
  }
  function cells(strands,start,W) {
    const each=(strands.length-start)/3, count=W<600?14:28, list=[];
    for (let b=0;b<3;b++) for (let i=0;i<count;i++) {
      const across=((i*.618+b*.31)%1)*2-1;
      list.push({b, first:start+b*each, each, across:across*.9, s:(i+.5+.6*Math.sin(i*9.7+b))/count,
        spin:i*2.4+b, size:(W<600?3.3:6.3)*(.8+.36*((i*.37)%1))});
    }
    return list;
  }

  /* Drawing */

  const STRAND_VERTEX = `#version 300 es
    precision highp float;
    uniform sampler2D nodes;
    uniform vec2 size;
    uniform float px,halo,spacing;
    uniform int first;
    layout(location=0) in vec4 look;   // kind, opacity, width, length
    layout(location=1) in vec4 role;   // bundle, seed, edited, where the pane starts
    out float across,arc,glow;
    out vec2 at;
    flat out float reach;
    flat out vec4 vLook,vRole;
    void main(){
      int i=gl_VertexID/2;
      int row=first+gl_InstanceID;
      vec4 p=texelFetch(nodes,ivec2(i,row),0);
      vec2 a=texelFetch(nodes,ivec2(max(i-1,0),row),0).xy;
      vec2 b=texelFetch(nodes,ivec2(min(i+1,${N-1}),row),0).xy;
      vec2 t=normalize(b-a);
      glow=p.z;
      reach=mix(look.z*px*.5,max(4.,9.*px),halo);
      float swell=mix(reach*(1.+.45*glow)+1.,reach,halo);
      across=(gl_VertexID%2==0?-1.:1.)*swell;
      at=p.xy+vec2(-t.y,t.x)*across/px;
      arc=float(i)*spacing;
      vLook=look; vRole=role;
      gl_Position=vec4(at/size*vec2(2,-2)+vec2(-1,1),0,1);
    }`;
  const STRAND_FRAGMENT = `#version 300 es
    precision highp float;
    in float across,arc,glow;
    in vec2 at;
    flat in float reach;
    flat in vec4 vLook,vRole;
    uniform float halo,time,px;
    uniform vec3 surge,light;
    out vec4 color;
    vec3 ramp(float f,vec3 a,vec3 b,vec3 c,vec3 d,vec3 e){
      return f<.29?mix(a,b,f/.29):f<.49?mix(b,c,(f-.29)/.2):f<.7?mix(c,d,(f-.49)/.21):mix(d,e,(f-.7)/.3);
    }
    void main(){
      float over=arc-vLook.w;
      if(over>2.)discard;
      int b=int(vRole.x);
      float flow=b==0?surge.x:b==1?surge.y:surge.z;
      float others=max(max(surge.x,surge.y),surge.z)-flow;
      float near=light.z*exp(-dot(at-light.xy,at-light.xy)/9800.);
      // Cells ride inside the flow. They only show while blood is moving.
      float cell=fract((arc-time*${SPEED}.)/88.+vRole.y);
      cell=smoothstep(0.,.3,cell)*smoothstep(1.,.36,cell);
      float heat=glow*(.5+.5*cell)+flow*(.14+.3*cell)+near*.4;
      if(halo>.5){
        float soft=1.-abs(across)/reach;
        float a=soft*soft*.085*min(1.4,heat*heat)*smoothstep(2.,-30.,over);
        color=vec4(mix(vec3(1.,.05,.06),vec3(1.,.72,.55),vLook.x)*a,a);   // Never brighter than its alpha: WebKit shows that as green.
        return;
      }
      float f=clamp(arc/vLook.w,0.,1.);
      vec3 paint=vLook.x<.5
        ?ramp(f,vec3(.43,.012,.07),vec3(.82,.04,.075),vec3(.96,.15,.13),vec3(.87,.07,.09),vec3(.6,.03,.1))
        :ramp(f,vec3(.51,.45,.42),vec3(.85,.79,.71),vec3(1.,.95,.867),vec3(.92,.85,.76),vec3(.506,.376,.35));
      paint=mix(paint,vLook.x<.5?vec3(1.,.25,.2):vec3(1.,.97,.92),min(.86,heat*.8));
      float changed=vRole.z*smoothstep(-6.,30.,arc-vRole.w);
      paint=mix(paint,vec3(1.,.87,.62),changed);
      float a=clamp(reach*(1.+.45*glow)+.5-abs(across),0.,1.)*clamp(1.-over,0.,1.);
      a*=mix(min(1.,vLook.y+heat*.5),1.,changed)*(1.-.52*others*(1.-changed));
      color=vec4(paint*a,a);
    }`;
  const SHADOW_VERTEX = `#version 300 es
    layout(location=0) in vec3 p;
    uniform vec2 size;
    out float a;
    void main(){a=p.z;gl_Position=vec4(p.xy/size*vec2(2,-2)+vec2(-1,1),0,1);}`;
  const SHADOW_FRAGMENT = `#version 300 es
    precision highp float;
    in float a; out vec4 color;
    void main(){color=vec4(a);}`;
  const CELL_VERTEX = `#version 300 es
    layout(location=0) in vec4 cell;   // x, y, radius, opacity
    layout(location=1) in vec4 pose;   // direction, tilt, light
    uniform vec2 size;
    out vec2 q; out vec3 look;
    void main(){
      q=(vec2(gl_VertexID&1,gl_VertexID>>1)*2.-1.)*1.25;
      look=vec3(cell.w,pose.zw);
      vec2 d=pose.xy, at=cell.xy+(d*q.x+vec2(-d.y,d.x)*q.y)*cell.z;
      gl_Position=vec4(at/size*vec2(2,-2)+vec2(-1,1),0,1);
    }`;
  // A red cell is a disc, thin in the middle, seen at a changing tilt.
  const CELL_FRAGMENT = `#version 300 es
    precision highp float;
    in vec2 q; in vec3 look; out vec4 color;
    void main(){
      float thin=mix(.4,1.,abs(cos(look.y)));
      vec2 p=vec2(q.x,q.y/thin);
      float r=length(p), e=fwidth(r);
      float body=1.-smoothstep(1.-e,1.+e,r);
      float shade=1.-smoothstep(1.,1.25,r);
      float rim=smoothstep(.0,.66,r)*(1.-smoothstep(.72,1.02,r)*.6);
      float lit=dot(normalize(p+1e-4),vec2(-.45,-.9))*.5+.5;
      vec3 paint=mix(vec3(.45,.005,.04),vec3(.9,.07,.09),rim*(.45+.75*lit));
      paint+=vec3(1.,.55,.5)*pow(rim*lit,7.)*.5+vec3(.3,.04,.03)*look.z;
      float a=max(body,shade*.45)*look.x;
      color=vec4(min(paint,1.)*body*look.x,a);
    }`;
  // Drops add up in a soft height field, so nearby ones pull into each other.
  const FIELD_VERTEX = `#version 300 es
    layout(location=0) in vec4 drop;
    uniform vec2 size;
    out vec2 q; out float a;
    void main(){
      q=vec2(gl_VertexID&1,gl_VertexID>>1)*2.-1.; a=drop.w;
      gl_Position=vec4((drop.xy+q*drop.z*2.)/size*vec2(2,-2)+vec2(-1,1),0,1);
    }`;
  const FIELD_FRAGMENT = `#version 300 es
    precision highp float;
    in vec2 q; in float a; out vec4 color;
    void main(){float k=max(0.,1.-dot(q,q));color=vec4(k*k*a);}`;
  const LIQUID_VERTEX = `#version 300 es
    out vec2 uv;
    void main(){uv=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(2.*uv-1.,0,1);}`;
  const LIQUID_FRAGMENT = `#version 300 es
    precision highp float;
    in vec2 uv; uniform sampler2D field; out vec4 color;
    void main(){
      float h=texture(field,uv).r;
      if(h<.3)discard;
      vec2 t=1.5/vec2(textureSize(field,0));
      vec2 g=vec2(texture(field,uv+vec2(t.x,0)).r-texture(field,uv-vec2(t.x,0)).r,texture(field,uv+vec2(0,t.y)).r-texture(field,uv-vec2(0,t.y)).r);
      float body=smoothstep(.5,.5+max(fwidth(h)*1.4,.02),h);
      // Stacked blobs peak like a cone. Flatten the top so it lights as a dome.
      g*=min(1.,1.9*exp(-.9*h));
      vec3 n=normalize(vec3(-g*2.6,.42));
      float light=dot(n,normalize(vec3(-.4,.75,.6)));
      vec3 paint=mix(vec3(.3,.0,.03),vec3(.82,.035,.06),smoothstep(-.5,1.,light));
      paint+=vec3(1.,.8,.76)*pow(max(light,0.),26.)*.85;
      color=vec4(min(paint,1.),1.)*body;
    }`;

  function program(vertex,fragment) {
    const p = gl.createProgram();
    for (const [type,text] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]) {
      const s = gl.createShader(type);
      gl.shaderSource(s,text); gl.compileShader(s);
      if (!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(p,s);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(p));
    const at = {};
    for (let i=0;i<gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);i++) {
      const {name} = gl.getActiveUniform(p,i); at[name]=gl.getUniformLocation(p,name);
    }
    return {p,at};
  }
  function buffer(sizes,divisor) {
    const array=gl.createVertexArray(), data=gl.createBuffer(), stride=sizes.reduce((a,b)=>a+b)*4;
    gl.bindVertexArray(array); gl.bindBuffer(gl.ARRAY_BUFFER,data);
    let offset=0;
    sizes.forEach((n,i) => {
      gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i,n,gl.FLOAT,false,stride,offset);
      gl.vertexAttribDivisor(i,divisor); offset+=n*4;
    });
    return {array,data};
  }
  let kit;
  function start() {
    gl = canvas.getContext('webgl2',{alpha:true,antialias:false,depth:false});
    if (!gl) return false;
    kit = {strand:program(STRAND_VERTEX,STRAND_FRAGMENT), shadow:program(SHADOW_VERTEX,SHADOW_FRAGMENT), cell:program(CELL_VERTEX,CELL_FRAGMENT), field:program(FIELD_VERTEX,FIELD_FRAGMENT), liquid:program(LIQUID_VERTEX,LIQUID_FRAGMENT),
      strands:buffer([4,4],1), shadows:buffer([3],0), cells:buffer([4,4],1), drops:buffer([4],1), nodes:gl.createTexture(),
      empty:gl.createVertexArray(), height:gl.createTexture(), frame:gl.createFramebuffer(), deep:gl.getExtension('EXT_color_buffer_float')};
    gl.bindTexture(gl.TEXTURE_2D,kit.height);
    for (const [f,v] of [[gl.TEXTURE_MIN_FILTER,gl.LINEAR],[gl.TEXTURE_MAG_FILTER,gl.LINEAR],[gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE],[gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D,f,v);
    gl.bindTexture(gl.TEXTURE_2D,kit.nodes);
    for (const f of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D,f,gl.NEAREST);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
    return true;
  }
  function fill(target,data) {
    gl.bindVertexArray(target.array); gl.bindBuffer(gl.ARRAY_BUFFER,target.data);
    gl.bufferData(gl.ARRAY_BUFFER,data,gl.DYNAMIC_DRAW);
  }

  function draw() {
    const {W,H,S,strands,pale,step,x,y,nx,ny,pos,edit} = scene;
    const w = canvas.clientWidth;
    if (!w) return;
    const dpr = Math.min(devicePixelRatio,2), cw=Math.round(w*dpr), ch=Math.round(w*dpr*H/W), px=cw/W;
    if (canvas.width!==cw||canvas.height!==ch) {canvas.width=cw;canvas.height=ch}
    gl.viewport(0,0,cw,ch); gl.clearColor(0,0,0,0); gl.clear(gl.COLOR_BUFFER_BIT);

    const shadow = new Float32Array(3*(N*2+2)*3); let z=0;
    place();
    // Each red bundle hides the pale strands beneath it, up to its worktree.
    for (let a=pale;a<S;) {
      let b=a; while(!strands[b].last)b++;
      for (let i=0;i<N;i++) {
        const m=a*N+i,o=b*N+i,q=Math.min(1,Math.max(0,(strands[a].pane-i*step)/30));
        const side=Math.sign((x[o]-x[m])*nx[m]+(y[o]-y[m])*ny[m])*(W<600?3:5.5);
        const one=[pos[m*4]-nx[m]*side,pos[m*4+1]-ny[m]*side,q], two=[pos[o*4]+nx[o]*side,pos[o*4+1]+ny[o]*side,q];
        if(!i){shadow.set(one,z);z+=3}
        shadow.set(one,z);z+=3; shadow.set(two,z);z+=3;
        if(i===N-1){shadow.set(two,z);z+=3}
      }
      a=b+1;
    }
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D,kit.nodes);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA32F,N,S,0,gl.RGBA,gl.FLOAT,pos);
    const look = new Float32Array(S*8);
    strands.forEach((s,k) => look.set([s.kind,s.alpha,s.width,s.length,s.bundle,(k*.618)%1,edit[k],s.pane],k*8));
    fill(kit.strands,look);

    function pass(first,count,halo) {
      const {p,at}=kit.strand;
      gl.useProgram(p); gl.bindVertexArray(kit.strands.array); gl.bindBuffer(gl.ARRAY_BUFFER,kit.strands.data);
      gl.vertexAttribPointer(0,4,gl.FLOAT,false,32,first*32); gl.vertexAttribPointer(1,4,gl.FLOAT,false,32,first*32+16);
      gl.uniform1i(at.nodes,0); gl.uniform1i(at.first,first);
      gl.uniform2f(at.size,W,H); gl.uniform1f(at.px,px); gl.uniform1f(at.spacing,step); gl.uniform1f(at.halo,halo);
      gl.uniform1f(at.time,clock%1000); gl.uniform3fv(at.surge,surge); gl.uniform3f(at.light,mouse.x,mouse.y,mouse.light);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP,0,N*2,count);
    }
    pass(0,pale,0); pass(0,pale,1);
    fill(kit.shadows,shadow.subarray(0,z));
    gl.useProgram(kit.shadow.p); gl.uniform2f(kit.shadow.at.size,W,H);
    gl.blendFunc(gl.ZERO,gl.ONE_MINUS_SRC_ALPHA);   // Erase, so the glow behind stays.
    gl.drawArrays(gl.TRIANGLE_STRIP,0,z/3);
    gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
    pass(pale,S-pale,0); pass(pale,S-pale,1);
    const riders=ride();
    fill(kit.cells,riders);
    gl.useProgram(kit.cell.p); gl.uniform2f(kit.cell.at.size,W,H);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP,0,4,riders.length/8);
    if (drops.length) {
      const fw=Math.ceil(cw/2), fh=Math.ceil(ch/2);
      gl.bindTexture(gl.TEXTURE_2D,kit.height);
      if (kit.wide!==fw||kit.high!==fh) {
        gl.texImage2D(gl.TEXTURE_2D,0,kit.deep?gl.RGBA16F:gl.RGBA8,fw,fh,0,gl.RGBA,kit.deep?gl.HALF_FLOAT:gl.UNSIGNED_BYTE,null);
        kit.wide=fw; kit.high=fh;
      }
      gl.bindFramebuffer(gl.FRAMEBUFFER,kit.frame);
      gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,kit.height,0);
      gl.viewport(0,0,fw,fh); gl.clear(gl.COLOR_BUFFER_BIT); gl.blendFunc(gl.ONE,gl.ONE);
      fill(kit.drops,new Float32Array(drops.flatMap(d => [d.x,d.y,d.r,Math.min(1,d.life*3)])));
      gl.useProgram(kit.field.p); gl.uniform2f(kit.field.at.size,W,H);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP,0,4,drops.length);
      gl.bindFramebuffer(gl.FRAMEBUFFER,null);
      gl.viewport(0,0,cw,ch); gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
      gl.useProgram(kit.liquid.p); gl.uniform1i(kit.liquid.at.field,0); gl.bindVertexArray(kit.empty);
      gl.drawArrays(gl.TRIANGLES,0,3);
    }
  }

  /* Motion */

  // A thick, incompressible fluid on a coarse grid. The pointer drags it, it
  // keeps no bounce, and everything it carried eases back into place.
  function stir(dt) {
    const {w,h,vx,vy,dx,dy,p,div,swap}=scene.fluid;
    const speed=Math.hypot(mouse.vx,mouse.vy), cap=speed?FASTEST/(FASTEST+speed):0;
    const tx=mouse.vx*cap, ty=mouse.vy*cap, grip=(1-Math.exp(-DRAG*dt))*mouse.force;
    const slow=Math.exp(-THICK*dt), home=Math.exp(-RETURN*dt);
    for (let j=1;j<h-1;j++) for (let i=1;i<w-1;i++) {
      const n=j*w+i, a=(i-2)*CELL-mouse.sx, b=(j-2)*CELL-mouse.sy, g=grip*Math.exp(-(a*a+b*b)/5000);
      vx[n]=(vx[n]+(tx-vx[n])*g)*slow; vy[n]=(vy[n]+(ty-vy[n])*g)*slow;
    }
    const soften=(f,amount) => {
      swap.set(f);
      for (let j=1;j<h-1;j++) for (let i=1;i<w-1;i++) {
        const n=j*w+i; f[n]=swap[n]+amount*(swap[n-1]+swap[n+1]+swap[n-w]+swap[n+w]-4*swap[n]);
      }
    };
    const spread=Math.min(.22,9*dt); soften(vx,spread); soften(vy,spread);
    for (let j=1;j<h-1;j++) for (let i=1;i<w-1;i++) {const n=j*w+i; div[n]=(vx[n+1]-vx[n-1]+vy[n+w]-vy[n-w])/2}
    for (let k=0;k<14;k++) for (let j=1;j<h-1;j++) for (let i=1;i<w-1;i++) {
      const n=j*w+i; p[n]=(p[n-1]+p[n+1]+p[n-w]+p[n+w]-div[n])/4;
    }
    for (let j=1;j<h-1;j++) for (let i=1;i<w-1;i++) {
      const n=j*w+i;
      vx[n]-=(p[n+1]-p[n-1])/2; vy[n]-=(p[n+w]-p[n-w])/2;
      // The further the fluid has been carried, the less it gives.
      const give=1/(1+(dx[n]*dx[n]+dy[n]*dy[n])/420);
      dx[n]=(dx[n]+vx[n]*dt*give)*home; dy[n]=(dy[n]+vy[n]*dt*give)*home;
    }
    soften(dx,Math.min(.2,5*dt)); soften(dy,Math.min(.2,5*dt));
    const fade=Math.exp(-dt*14); mouse.vx*=fade; mouse.vy*=fade;
    const follow=1-Math.exp(-dt*18); mouse.sx+=(mouse.x-mouse.sx)*follow; mouse.sy+=(mouse.y-mouse.sy)*follow;
  }
  function place() {
    const {S,strands,step,x,y,nx,ny,lane,pos,glow}=scene, {w,dx,dy}=scene.fluid;
    const open=OPEN*Math.min(1.5,mouse.force+mouse.press);
    for (let k=0;k<S;k++) {
      const {bundle,pane}=strands[k];
      for (let i=0;i<N;i++) {
        const j=k*N+i, g=glow[bundle*N+i], o=lane[j]*g*.2, a=x[j]+nx[j]*o, b=y[j]+ny[j]*o;
        // Smooth (quadratic) sampling keeps the streamlines free of corners.
        const gx=a/CELL+2, gy=b/CELL+2, ci=Math.round(gx), cj=Math.round(gy), fx=gx-ci, fy=gy-cj;
        const ax=.5*(.5-fx)**2, bx=.75-fx*fx, cx=.5*(.5+fx)**2, ay=.5*(.5-fy)**2, by=.75-fy*fy, cy=.5*(.5+fy)**2;
        let n=(cj-1)*w+ci, mx=0, my=0;
        for (const q of [ay,by,cy]) {
          mx+=q*(ax*dx[n-1]+bx*dx[n]+cx*dx[n+1]); my+=q*(ax*dy[n-1]+bx*dy[n]+cx*dy[n+1]); n+=w;
        }
        // Worktrees hold their contents: movement is gentler inside them.
        const t=Math.min(1,Math.max(0,(i*step-pane+90)/150)), held=1-.62*t*t*(3-2*t);
        const ex=a-mouse.sx, ey=b-mouse.sy, lens=open*held*Math.exp(-(ex*ex+ey*ey)/(2*LENS*LENS));
        pos[j*4]=a+mx*held+ex*lens; pos[j*4+1]=b+my*held+ey*lens; pos[j*4+2]=g;
      }
    }
  }
  function ride() {
    const {cells,strands,pos,glow,step}=scene, out=new Float32Array(cells.length*8);
    cells.forEach((c,n) => {
      const lane=(c.across*.5+.5)*(c.each-1), k=Math.min(c.each-2,Math.floor(lane)), f=lane-k;
      const length=strands[c.first].pane+(W => W<600?150:330)(scene.W), at=c.s*length/step, i=Math.min(N-3,Math.floor(at)), t=at-i;
      const spot=(i) => {const a=((c.first+k)*N+i)*4,b=a+N*4; return [pos[a]+(pos[b]-pos[a])*f,pos[a+1]+(pos[b+1]-pos[a+1])*f]};
      const [ax,ay]=spot(i),[bx,by]=spot(i+1),l=Math.hypot(bx-ax,by-ay)||1;
      const others=Math.max(...surge)-surge[c.b];
      out.set([ax+(bx-ax)*t,ay+(by-ay)*t,c.size,Math.min(1,c.s*14,(1-c.s)*9)*(1-.6*others),(bx-ax)/l,(by-ay)/l,c.spin,glow[c.b*N+i]],n*8);
      c.at=i; c.length=length;
    });
    return out;
  }
  // Pulsatile and laminar: a surge with each beat, quickest in the middle.
  function flow(dt) {
    const {cells,glow}=scene;
    for (const c of cells) {
      const speed=(9+330*(glow[c.b*N+(c.at||0)]||0)+120*surge[c.b])*(1-.7*c.across*c.across);
      c.s+=speed*dt/(c.length||1500); if (c.s>1) c.s-=1;
      c.spin+=speed*dt*(.004+.016*Math.abs(c.across));
    }
  }

  const ease=(from,to,rate,dt) => Math.abs(to-from)<.004 ? to : from+(to-from)*(1-Math.exp(-rate*dt));
  function thump(b,power) {
    trees[b].querySelector('svg').animate([{transform:'none'},{transform:`scale(${1+.42*power})`,offset:.3},{transform:'none'}],{duration:440,easing:'cubic-bezier(.3,0,.3,1)'});
  }
  function update(dt) {
    const {glow,step,strands,pale,edit,editing,H,W} = scene;
    clock+=dt;
    stir(dt); flow(dt);
    mouse.press*=Math.exp(-dt*4);
    mouse.force=ease(mouse.force,mouse.on?1:0,mouse.on?7:4,dt);
    mouse.light=ease(mouse.light,mouse.on?1:0,6,dt);
    for (let b=0;b<3;b++) {
      const to=hovered===b?1:0; surge[b]=ease(surge[b],to,5,dt);
    }
    for (let k=0;k<edit.length;k++) edit[k]=ease(edit[k],editing[k],7,dt);
    glow.fill(0);
    pulses = pulses.filter(p => {
      if ((p.wait-=dt)>0) return true;
      p.s+=SPEED*dt;
      for (let b=0;b<3;b++) if (p.to<0||p.to===b) {
        const pane=strands[pale+b*(strands.length-pale)/3].pane;
        if (p.s-SPEED*dt<pane && p.s>=pane) thump(b,p.power);
        for (let i=0;i<N;i++) {
          const d=i*step-p.s, q=d>0?d/46:d/150;
          if (q<3.2 && q>-3.2) glow[b*N+i]=Math.min(1.3,glow[b*N+i]+p.power*Math.exp(-q*q));
        }
      }
      return p.s<N*step+480;
    });
    drops = drops.filter(d => {
      d.life-=dt;
      if (d.ahead) {
        const pull=1-Math.exp(-62*dt); d.x+=(d.ahead.x-d.x)*pull; d.y+=(d.ahead.y-d.y)*pull;
      } else {
        d.vy+=820*dt; d.vx*=1-1.4*dt; d.x+=d.vx*dt; d.y+=d.vy*dt;
      }
      return d.life>0 && d.y<H+30;
    });
  }

  function tick(now) {
    frame=0;
    if (!visible||document.hidden||!scene) return;
    const dt = last ? Math.min(.034,(now-last)/1000) : 1/60;
    last=now;
    update(dt);
    draw();
    frame=requestAnimationFrame(tick);
  }
  function wake() {
    if (!frame && scene && visible && !document.hidden) frame=requestAnimationFrame(tick);
  }
  function beat() {
    clearTimeout(timer);
    if (!scene||!visible||document.hidden) return;
    pulses.push({s:-60,to:-1,power:.85,wait:0},{s:-60,to:-1,power:.5,wait:.3});
    wake();
    timer=setTimeout(beat,REST);
  }

  /* Touch */

  function locate(e) {
    const r=art.getBoundingClientRect(), k=scene.W/r.width;
    return [(e.clientX-r.left)*k,(e.clientY-r.top)*k];
  }
  const inside=(x,y) => scene.panes.findIndex(([a,b,w,h]) => x>a&&x<a+w&&y>b&&y<b+h);
  function move(e) {
    if (!scene) return;
    const [x,y]=locate(e), now=e.timeStamp;
    if (mouse.on) {
      const dt=Math.max(8,now-mouse.time)/1000, cap=v=>Math.max(-2600,Math.min(2600,v));
      mouse.vx=cap(.5*mouse.vx+.5*(x-mouse.x)/dt); mouse.vy=cap(.5*mouse.vy+.5*(y-mouse.y)/dt);
    } else {
      mouse.vx=mouse.vy=0; mouse.on=true;
      if (mouse.force<.05) {mouse.sx=x; mouse.sy=y}
    }
    mouse.x=x; mouse.y=y; mouse.time=now;
    hovered=e.pointerType==='touch'?-1:inside(x,y);
    art.style.cursor=hovered<0?'':'pointer';
    wake();
  }
  function leave() {mouse.on=false; hovered=-1; wake()}
  function spill(x,y) {
    const {S,pos,strands,step,H,W} = scene;
    let best=1e9, node=0, strand=0;
    for (let j=0;j<S*N;j++) {
      const dx=pos[j*4]-x, dy=pos[j*4+1]-y, d=dx*dx+dy*dy;
      if (d<best && (j%N)*step<strands[Math.floor(j/N)].length) {best=d; node=j%N; strand=Math.floor(j/N)}
    }
    if (!mouse.on) {mouse.x=mouse.sx=x; mouse.y=mouse.sy=y}
    mouse.press=.7;
    if (best>90*90) return;
    pulses.push({s:node*step,to:strands[strand].bundle,power:1,wait:0});
    if (drops.length>105) return;
    // Surface tension: each drop is a bead whose tail closes up behind it,
    // so it rounds off as it slows and stretches as it falls.
    const size=W<600?.7:1;
    for (const big of [1,.68,.5,.36]) {
      const turn=-Math.PI/2+(Math.random()-.5)*2, fast=(150+Math.random()*190)*size;
      let ahead=null;
      for (let i=0;i<5;i++) {
        const d={x:x+(Math.random()-.5)*5,y:Math.min(y,H-20),vx:Math.cos(turn)*fast,vy:Math.sin(turn)*fast,
          r:size*big*(8.6-i*1.5),life:2.4,ahead};
        drops.push(d); ahead=d;
      }
    }
  }
  // Editing one worktree marks a strand there and leaves the other two alone.
  function change(b,y) {
    const near=[];
    if (scene) scene.strands.forEach((s,k) => {
      if (s.bundle===b && !scene.editing[k]) near.push([Math.abs(scene.y[k*N+N-1]-y),k]);
    });
    near.sort((p,q)=>p[0]-q[0]);
    if (near.length) scene.editing[near[0][1]]=1;
    edits[b]++;
    trees[b].querySelector('span').textContent = edits[b]===1 ? '1 private edit' : edits[b]+' private edits';
  }
  art.addEventListener('pointermove',move,{passive:true});
  art.addEventListener('pointerleave',leave);
  art.addEventListener('pointercancel',leave);
  art.addEventListener('pointerup',e => {if(e.pointerType==='touch')leave()});
  art.addEventListener('click',e => {
    let b=trees.indexOf(e.target.closest('.tree'));
    if (!scene) {if(b>=0)change(b,0); return}
    let [x,y]=locate(e);
    if (b<0) b=inside(x,y);
    if (b>=0) {
      const [left,top,,height]=scene.panes[b];
      if (!e.detail) {x=left+90; y=top+height*.6}
      change(b,y);
    }
    spill(x,y);
    wake();
  });

  /* Lifecycle */

  function stop() {
    cancelAnimationFrame(frame); clearTimeout(timer); frame=last=0;
    scene=undefined; source=''; pulses=[]; drops=[]; art.classList.remove('live');
  }
  async function prepare() {
    const url=picture.currentSrc;
    if (reduced.matches) return stop();
    if (!url||url===source) return;
    source=url;
    const response=await fetch(url);
    if (!response.ok) return;
    const svg=new DOMParser().parseFromString(await response.text(),'image/svg+xml').documentElement;
    if (url!==source) return;
    if (!kit && !start()) return;
    const next=build(svg);
    svg.querySelectorAll('svg > g').forEach(g=>g.remove());
    bed.style.backgroundImage=`url("data:image/svg+xml,${encodeURIComponent(new XMLSerializer().serializeToString(svg))}")`;
    scene=next; pulses=[]; drops=[];
    draw();
    art.classList.add('live');
    beat();
  }
  const load=() => prepare().catch(stop);   // The illustration stands on its own.
  picture.addEventListener('load',load);
  reduced.addEventListener('change',load);
  canvas.addEventListener('webglcontextlost',e => {e.preventDefault(); kit=undefined; stop()});
  canvas.addEventListener('webglcontextrestored',load);
  document.addEventListener('visibilitychange',() => document.hidden ? clearTimeout(timer) : beat());
  new IntersectionObserver(([entry]) => {visible=entry.isIntersecting; visible ? beat() : clearTimeout(timer)},{threshold:.15}).observe(art);
  new ResizeObserver(() => {if(scene)draw()}).observe(art);
  load();
})();
