// Use one clock per visible illustration. Touch scrolling stays native.
(() => {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  function animate(element, setup) {
    const canvas = element.querySelector('canvas');
    const mouse = { x: .5, y: .5, heat: 0, press: -10 };
    let frame = 0, visible = false, last = 0, t = 0, draw;
    function schedule() {
      cancelAnimationFrame(frame);
      last = 0;
      if (visible && !document.hidden) {
        frame = requestAnimationFrame(tick);
      } else if (reduced.matches) {
        canvas.width = canvas.width;
      }
    }
    function tick(now) {
      if (!draw) draw = setup(canvas);
      if (!draw) return;
      if (now - last > 30 || reduced.matches) {
        const dt = last ? Math.min(.05, (now - last) / 1000) : 0;
        t += dt;
        last = now;
        draw(reduced.matches ? 0 : t, mouse, dt);
        mouse.heat *= Math.exp(-dt * 1.7);
      }
      if (!reduced.matches) frame = requestAnimationFrame(tick);
    }
    function point(e) {
      const r = canvas.getBoundingClientRect();
      mouse.x = (e.clientX - r.left) / r.width;
      mouse.y = (e.clientY - r.top) / r.height;
      mouse.heat = 1;
    }
    element.addEventListener('pointermove', point, {passive:true});
    element.addEventListener('pointerdown', e => {point(e); mouse.press = t}, {passive:true});
    new IntersectionObserver(([entry]) => {visible = entry.isIntersecting; schedule()}).observe(element);
    new ResizeObserver(schedule).observe(element);
    document.addEventListener('visibilitychange', schedule);
    reduced.addEventListener('change', schedule);
  }

  // A slowly folding field of crimson ink, with a clear area for the
  // original Blood wordmark. The logo and credit work without WebGL.
  animate(document.querySelector('.signature'), canvas => {
    const gl = canvas.getContext('webgl2',{alpha:false, antialias:false, depth:false});
    if(!gl) return;
    const program=gl.createProgram();
    function shader(type,source){
      const s=gl.createShader(type);
      gl.shaderSource(s,source);
      gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(program,s);
      gl.deleteShader(s);
    }
    shader(gl.VERTEX_SHADER,`#version 300 es
      out vec2 uv;
      void main(){
        uv = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
        gl_Position = vec4(2.*uv-1.,0.,1.);
      }`);
    shader(gl.FRAGMENT_SHADER,`#version 300 es
      precision highp float;
      in vec2 uv;
      out vec4 color;
      uniform float time,aspect;
      uniform vec4 point;
      float random(vec2 p){
        vec3 h=fract(vec3(p.xyx)*.1031);
        h+=dot(h,h.yzx+33.33);
        return fract((h.x+h.y)*h.z);
      }
      float noise(vec2 p){
        vec2 i=floor(p),f=fract(p);
        f=f*f*(3.-2.*f);
        return mix(mix(random(i),random(i+vec2(1,0)),f.x),
                   mix(random(i+vec2(0,1)),random(i+1.),f.x),f.y);
      }
      float ink(vec2 p){
        float sum=0.,amp=.55;
        for(int i=0;i<5;i++){
          sum+=amp*noise(p);
          p=mat2(1.67,1.22,-1.22,1.67)*p+vec2(11.,4.);
          amp*=.5;
        }
        return sum;
      }
      void main(){
        vec2 d=(uv-point.xy)*vec2(aspect,1.);
        float r=length(d);
        vec2 p=(uv-.5)*vec2(aspect,1.)*2.4;
        float t=time*.16;
        p+=vec2(d.y,-d.x)*point.z*2.8*exp(-5.*r);
        p+=d/(r+.001)*.22*exp(-70.*pow(abs(r-point.w*.55),2.)-2.*point.w);
        vec2 q=vec2(ink(p+vec2(t*.5,t)),ink(p+vec2(6.-t*.33,9.)));
        vec2 z=p+q*2.4+vec2(0.,t);
        vec2 w=vec2(ink(z),ink(z+vec2(9.1,1.7)-t*.8));
        float body=ink(p+w*3.8+vec2(t*.44,-t*.37));
        float rim=pow(max(0.,1.-abs(body-.54)*7.),4.);
        float plume=smoothstep(.24,.93,body)*.7+.29*rim+.09*w.y;
        float distanceFromLogo=length((uv-.5)*vec2(1.92,1.18));
        float border=smoothstep(.26,.93,distanceFromLogo);
        float grain=random(gl_FragCoord.xy);
        vec3 red=vec3(.78,.044,.135);
        vec3 paint=vec3(.035)+border*red*plume*(.88+.24*grain);
        color=vec4(paint+(grain-.5)*(.019+border*.045),1.);
      }`);
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    const loc=name=>gl.getUniformLocation(program,name);
    const time=loc('time'),point=loc('point'),aspect=loc('aspect');
    return (t,mouse)=>{
      const {clientWidth:w,clientHeight:h}=canvas;
      if(!w||!h)return;
      const scale=Math.min(devicePixelRatio,Math.sqrt(680000/(w*h)));
      const x=Math.round(w*scale),y=Math.round(h*scale);
      if(canvas.width!==x||canvas.height!==y){canvas.width=x;canvas.height=y;gl.viewport(0,0,x,y)}
      gl.uniform1f(time,t);
      gl.uniform1f(aspect,w/h);
      gl.uniform4f(point,mouse.x,1-mouse.y,mouse.heat,Math.min(10,t-mouse.press));
      gl.drawArrays(gl.TRIANGLES,0,3);
    };
  });
})();
