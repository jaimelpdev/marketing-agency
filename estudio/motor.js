// MOTOR · no hace falta tocarlo. Las escenas están en escenas.js y el vídeo se define en guion.js
const FORMATOS={horizontal:[1920,1080],vertical:[1080,1920],cuadrado:[1080,1080],retrato:[1080,1350]};
const G0=window.GUION,MAT=window.MATERIAL||{clips:{},fotos:{}},[W,H]=FORMATOS[G0.formato]||FORMATOS.horizontal,FPS=G0.fps||60,CX=W/2,CY=H/2,ALTO=H>=W;
const NEG=G0.negro||'#0B0B0D',AZUL=G0.entrada||'#8DB4F5',SIS='#0A84FF',GRIS='#8e8e93',IRIS=G0.colores||['#2b5bff','#7a3cff','#ff4fa0','#ff9a3d'];
const cv=document.createElement('canvas');cv.width=W;cv.height=H;let g=cv.getContext('2d');
// ---------- curvas
const cl=(x,a=0,b=1)=>Math.min(b,Math.max(a,x)),P=(t,a,b)=>cl((t-a)/(b-a)),mix=(a,b,k)=>a+(b-a)*k;
const outExpo=x=>x>=1?1:1-Math.pow(2,-10*x),inExpo=x=>x<=0?0:Math.pow(2,10*x-10),outCub=x=>1-(1-x)**3,inCub=x=>x**3,io=x=>x<.5?16*x**5:1-(-2*x+2)**5/2,ioS=x=>x*x*(3-2*x);
// muelle(t, rapidez, freno): la curva de Apple. Se pasa un poco y vuelve
const muelle=(t,f=2.2,z=.66)=>{if(t<=0)return 0;const w=f*2*Math.PI,d=w*Math.sqrt(1-z*z);return 1-Math.exp(-z*w*t)*(Math.cos(d*t)+z*w/d*Math.sin(d*t));};
const pulso=(t,a,b)=>Math.sin(Math.PI*P(t,a,b)),ruido=i=>{const s=Math.sin(i*127.1+311.7)*43758.5453;return s-Math.floor(s);};
const hex=h=>[1,3,5].map(i=>parseInt(h.slice(i,i+2),16)),tinte=(a,b,k)=>{a=hex(a);b=hex(b);return'#'+a.map((v,i)=>Math.round(mix(v,b[i],cl(k))).toString(16).padStart(2,'0')).join('');};
const iris=u=>{const n=IRIS.length,q=((u%1)+1)%1*n,a=Math.floor(q)%n;return tinte(IRIS[a],IRIS[(a+1)%n],q-Math.floor(q));};
// ---------- dibujo
const LETRA=`${G0.fuente?'Mia, ':''}-apple-system, BlinkMacSystemFont, "SF Pro Display", Inter, "Segoe UI", sans-serif`,fnt=(s,w=600)=>`${w} ${s}px ${LETRA}`;
const con=f=>{g.save();f();g.restore();},rr=(x,y,w,h,r)=>{g.beginPath();g.roundRect(x,y,w,h,Math.max(0,Math.min(r,w/2,h/2)));},blanco=()=>{g.fillStyle=G0.fondo||'#fff';g.fillRect(0,0,W,H);};
const sombra=(b=40,y=16,a=.22)=>{g.shadowColor=`rgba(0,0,0,${a})`;g.shadowBlur=b;g.shadowOffsetY=y;},IMG={};
function cover(im,x,y,w,h,cx=.5,cy=.42,z=1){const iw=im.width,ih=im.height,s=Math.max(w/iw,h/ih)*z,sw=w/s,sh=h/s;g.drawImage(im,cl(cx*iw-sw/2,0,iw-sw),cl(cy*ih-sh/2,0,ih-sh),sw,sh,x,y,w,h);}
const caja=(x,y,w,h,r,f)=>con(()=>{rr(x,y,w,h,r);g.clip();f();});
const mide=(s,size,w=600)=>{g.save();g.font=fnt(100,w);const m=g.measureText(s).width;g.restore();return m*size/100;};
const cabe=(s,ancho,max,w=600)=>Math.min(max,ancho/Math.max(1,mide(s,100,w))*100); // tamaño para que la frase quepa siempre
const parte=(s,size,ancho,w=600)=>{const L=[''];for(const p of s.split(' ')){const q=(L[L.length-1]+' '+p).trim();if(mide(q,size,w)>ancho&&L[L.length-1])L.push(p);else L[L.length-1]=q;}return L;};
const texto=(s,x,y,size,c=NEG,w=600,al='center')=>{g.save();g.font=fnt(size,w);g.textAlign=al;g.fillStyle=c;g.fillText(s,x,y);g.restore();};
// ---------- letra viva: entra letra a letra en arco, con una ola de grosor (y de color si iris:1)
const AN={};const an=(c,w)=>{const k=c+'|'+Math.round(w/20);if(AN[k]===undefined)AN[k]=mide(c,200,Math.round(w/20)*20)/200;return AN[k];};
function letra(t,s,o){const{x=CX,y=CY,size=120,t0=0,t1=1e9,st=.03,c0=AZUL,c1=NEG,peso=600,ola=1,color=0,vueltas=[t0+.1],dy=size*.6,sal=.012,hasta=1e9}=o,n=s.length,v=Math.max(14,n/.9);
 const ws=[...s].map((c,i)=>{let e=0;for(const q of vueltas)e+=Math.exp(-(((i-(t-q)*v)/2.1)**2));return cl(peso+e*260*ola,200,900);});
 const as=ws.map((w,i)=>(i<n-1?an(s[i]+s[i+1],w)-an(s[i+1],w):an(s[i],w))*size-size*.028),tot=as.reduce((a,b)=>a+b,0);let X=x-tot/2;
 [...s].forEach((c,i)=>{const k=t-t0-i*st,q=inCub(P(t,t1+i*sal,t1+i*sal+.24));if(k>0&&q<1&&c!=' '&&i<hasta)con(()=>{const e=muelle(k,2.2,.64),lv=Math.exp(-(((i-(t-vueltas[vueltas.length-1])*v)/3)**2)),z=mix(.6,1,e);
  g.globalAlpha*=P(k,0,.14)*(1-q);g.translate(X+as[i]/2,y+(1-e)*dy-q*dy*1.5);g.rotate((1-e)*.38-q*.3);g.scale(z,z);let col=tinte(c0,c1,P(k,.08,.45));if(color)col=tinte(col,iris(i/n*1.3-t*.8),lv);g.font=fnt(size,Math.round(ws[i]/10)*10);g.textAlign='center';g.fillStyle=col;g.fillText(c,0,0);});X+=as[i];});return tot;}
// bloque de líneas centrado que siempre cabe
function bloque(t,lineas,o={}){const{y=CY,max=ALTO?170:210,ancho=W*.84,t0=0,color=-1}=o,z=lineas.map((l,i)=>cabe(l,ancho,max*(i==color?1.25:1))),alto=z.reduce((a,b)=>a+b*1.04,0);let Y=y-alto/2,q=t0;lineas.forEach((l,i)=>{Y+=z[i]*1.04;const st=Math.min(.034,.55/l.length);letra(t,l,{...o,y:Y-z[i]*.24,size:z[i],t0:q,st,color:i==color?1:0,vueltas:i==color?[q+.1,q+.75]:[q+.1]});q+=Math.min(.42,l.length*st*.7);});return q;}
// ---------- cursores, luces y cristal
function flecha(x,y,s=1.4,pr=0){con(()=>{g.translate(x,y);g.scale(s*(1-pr*.18),s*(1-pr*.18));g.beginPath();[[0,0],[0,34],[8,27],[14,41],[21,38],[15,24.5],[26,24]].forEach((p,i)=>i?g.lineTo(...p):g.moveTo(...p));g.closePath();sombra(8,4,.35);g.lineJoin='round';g.lineWidth=5;g.strokeStyle='#fff';g.stroke();g.shadowColor='transparent';g.fillStyle='#000';g.fill();});}
function mano(x,y,s=1.5,pr=0){con(()=>{g.translate(x,y);g.scale(s*(1-pr*.16),s*(1-pr*.16));g.translate(-13,0);const f=()=>{g.beginPath();g.roundRect(8,0,10,36,5);g.roundRect(17,16,9.5,24,4.7);g.roundRect(25.5,18,9.5,24,4.7);g.roundRect(34,21,8.5,22,4.2);g.roundRect(8,27,34.5,26,11);g.moveTo(10,44);g.lineTo(-3,31);g.quadraticCurveTo(-5,25,2,25);g.lineTo(13,33);g.closePath();};g.lineJoin='round';f();sombra(8,4,.35);g.strokeStyle='#000';g.lineWidth=5;g.stroke();g.shadowColor='transparent';f();g.fillStyle='#fff';g.fill();g.fillStyle='#000';for(const a of[17.3,25.8,34])g.fillRect(a,32,1.3,11);});}
const conico=(x,y,t)=>{const c=g.createConicGradient(t*2.6,x,y);for(let i=0;i<=8;i++)c.addColorStop(i/8,tinte(iris(i/8),'#ffffff',.42));return c;};
function halo(x,y,w,h,r,t,a){if(a>.003)con(()=>{g.globalAlpha=a*.8;g.filter='blur(20px)';g.fillStyle=conico(x,y,t);rr(x-w/2-13,y-h/2-13,w+26,h+26,r+10);g.fill();});}
function borde(t,a,w=46){if(a>.003)con(()=>{g.globalAlpha=a;g.strokeStyle=conico(CX,CY,t);for(const[b,l]of[[60,w*1.7],[16,w*.45]]){g.filter=`blur(${b}px)`;g.lineWidth=l;rr(-6,-6,W+12,H+12,70);g.stroke();}});}
function onda(x,y,r,w,a,t){if(a>.003)con(()=>{g.globalAlpha=a;g.filter=`blur(${w*.35}px)`;g.strokeStyle='#bcd4ff';g.lineWidth=w;g.beginPath();for(let i=0;i<=90;i++){const q=i/90*2*Math.PI,m=1+.09*Math.sin(q*3+t*3)+.06*Math.sin(q*5-t*4)+.035*Math.sin(q*9+t*6);g[i?'lineTo':'moveTo'](x+Math.cos(q)*r*m,y+Math.sin(q)*r*m);}g.closePath();g.stroke();});}
const cristal=(x,y,w,h,r,pinta)=>con(()=>{g.save();sombra(26,10,.28);rr(x,y,w,h,r);g.fillStyle='rgba(255,255,255,.2)';g.fill();g.restore();rr(x,y,w,h,r);g.save();g.clip();g.filter='blur(16px) brightness(1.12)';pinta();g.filter='none';g.fillStyle='rgba(255,255,255,.26)';g.fillRect(x,y,w,h);g.restore();rr(x,y,w,h,r);g.strokeStyle='rgba(255,255,255,.75)';g.lineWidth=2.5;g.stroke();});
const semaforo=(x,y,s=1)=>['#FF5F57','#FEBC2E','#28C840'].forEach((c,i)=>{g.fillStyle=c;g.beginPath();g.arc(x+i*26*s,y,8*s,0,7);g.fill();});
// ventana de Mac: sombra, blanco y semáforo
function ventana(x,y,w,h,r=34,c='#fff'){con(()=>{sombra(80,34,.2);rr(x,y,w,h,r);g.fillStyle=c;g.fill();});rr(x,y,w,h,r);g.strokeStyle='rgba(0,0,0,.1)';g.lineWidth=1.5;g.stroke();semaforo(x+40,y+40,1.25);}
// icono de app: 'logo' = tu logo (material/logo.png) o tu inicial. También vale el nombre de una foto, o un símbolo de SIMB
const SIMB={musica:['#ff5d73','#ff2d55'],mensaje:['#6fe07a','#30c552'],correo:['#5fb6ff','#1a7bff'],fotos:['#ffffff','#f1f1f4'],video:['#8e8bff','#5a4bff'],notas:['#ffe07a','#ffc52e']};
function icono(q,x,y,s,f){con(()=>{g.translate(x,y);g.scale(s/100,s/100);const R=23;rr(-50,-50,100,100,R);
 if(SIMB[q]){const d=g.createLinearGradient(0,-50,0,50);d.addColorStop(0,SIMB[q][0]);d.addColorStop(1,SIMB[q][1]);g.fillStyle=d;g.fill();g.shadowColor='transparent';g.fillStyle='#fff';g.strokeStyle='#fff';g.lineWidth=6;g.lineCap=g.lineJoin='round';g.beginPath();
  if(q=='musica'){g.ellipse(-14,20,10,8,0,0,7);g.ellipse(18,14,10,8,0,0,7);g.fill();g.beginPath();g.moveTo(-6,20);g.lineTo(-6,-20);g.lineTo(26,-26);g.lineTo(26,13);g.stroke();}
  if(q=='mensaje'){g.ellipse(0,-3,30,24,0,0,7);g.fill();g.beginPath();g.moveTo(-20,12);g.lineTo(-25,28);g.lineTo(-4,20);g.fill();}
  if(q=='correo'){rr(-30,-21,60,42,7);g.stroke();g.beginPath();g.moveTo(-27,-16);g.lineTo(0,6);g.lineTo(27,-16);g.stroke();}
  if(q=='fotos')for(let i=0;i<6;i++){g.save();g.rotate(i*Math.PI/3);g.globalAlpha=.86;g.fillStyle=['#ff9d2e','#ffd02e','#5bc85b','#36a3f7','#9a6bff','#ff5c8a'][i];rr(-9,-36,18,30,9);g.fill();g.restore();}
  if(q=='video'){g.moveTo(-13,-22);g.lineTo(24,0);g.lineTo(-13,22);g.closePath();g.fill();g.stroke();}
  if(q=='notas')for(let i=0;i<4;i++){g.moveTo(-26,-18+i*13);g.lineTo(i==3?4:26,-18+i*13);g.stroke();}}
 else{const im=IMG[q];g.fillStyle=im?'#fff':(f||(q=='logo'?IRIS[0]:NEG));g.fill();g.shadowColor='transparent';if(im)caja(-50,-50,100,100,R,()=>cover(im,-50,-50,100,100,.5,.5));else{const s=(q=='logo'?(G0.marca||'A')[0]:q[0]||'A').toUpperCase();texto(s,0,21,60,'#fff',700);}}
 rr(-49.5,-49.5,99,99,R);g.strokeStyle='rgba(0,0,0,.1)';g.lineWidth=1;g.stroke();});}
// ---------- vídeos: se leen fotograma a fotograma (los prepara prepara.cjs)
const CLIPS=Object.keys(MAT.clips),cache=new Map(),faltan=new Set();let DRY=false,FT=0;const N_CLIP=CLIPS.length||12,nombre=q=>typeof q=='number'?CLIPS[((q%N_CLIP)+N_CLIP)%N_CLIP]:q;
const hueco=document.createElement('canvas');hueco.width=9;hueco.height=16;
// sin material todavía: bolas de color en movimiento, para probar el ritmo
function falso(i,tt){return enLienzo('falso'+i,540,960,()=>{const a=i*.37;const d=g.createLinearGradient(0,0,540,960);d.addColorStop(0,tinte(iris(a),'#ffffff',.55));d.addColorStop(1,tinte(iris(a+.3),'#ffffff',.2));g.fillStyle=d;g.fillRect(0,0,540,960);for(let k=0;k<3;k++){g.fillStyle=`rgba(255,255,255,${.28+.2*k})`;g.beginPath();g.arc(270+Math.sin(tt*1.3+k*2+i)*150,430+Math.cos(tt*1.1+k*1.6+i)*200,170-k*45,0,7);g.fill();}});}
function V(q,tt=FT){const c=nombre(q),m=MAT.clips[c];if(!m){const i=typeof q=='number'?((q%12)+12)%12:7;return falso(i,tt);}const n=m.n,T=Math.max(1,2*n-2);let f=((Math.floor(tt*30)%T)+T)%T;if(f>=n)f=T-f;const k=c+'/'+String(f+1).padStart(3,'0'),b=cache.get(k);if(b){cache.delete(k);cache.set(k,b);return b;}faltan.add(k);return hueco;}
async function prepara(t){FT=t;DRY=true;for(let v=0;v<3;v++){faltan.clear();for(const d of[0,.4/FPS,.84/FPS])dibuja(t+d);if(!faltan.size)break;await Promise.all([...faltan].map(async k=>{const i=new Image();i.src='_cache/v/'+encodeURI(k)+'.jpg';await i.decode();cache.set(k,await createImageBitmap(i));}));}DRY=false;while(cache.size>150){const k=cache.keys().next().value;cache.get(k).close();cache.delete(k);}}
const lienzos={};function enLienzo(id,w,h,f){let c=lienzos[id];if(!c){c=lienzos[id]=document.createElement('canvas');c.width=w;c.height=h;}const o=g;g=c.getContext('2d');g.save();try{f();}finally{g.restore();g=o;}return c;}
// ---------- 3D: tarjetas con perspectiva, sombra y esquinas redondas
const c3=document.createElement('canvas');c3.width=W;c3.height=H;const G=c3.getContext('webgl2',{alpha:true,premultipliedAlpha:true,antialias:false});let PR,VB;const vivos={};
function prog(gl,v,f){const p=gl.createProgram();[[gl.VERTEX_SHADER,v],[gl.FRAGMENT_SHADER,f]].forEach(([k,s])=>{const x=gl.createShader(k);gl.shaderSource(x,'#version 300 es\n'+s);gl.compileShader(x);if(!gl.getShaderParameter(x,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(x));gl.attachShader(p,x);});gl.linkProgram(p);return p;}
function subeTex(t,src){G.bindTexture(G.TEXTURE_2D,t);G.pixelStorei(G.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);G.texImage2D(G.TEXTURE_2D,0,G.RGBA,G.RGBA,G.UNSIGNED_BYTE,src);G.generateMipmap(G.TEXTURE_2D);}
function textura(src){const t=G.createTexture();subeTex(t,src);G.texParameteri(G.TEXTURE_2D,G.TEXTURE_MIN_FILTER,G.LINEAR_MIPMAP_LINEAR);G.texParameteri(G.TEXTURE_2D,G.TEXTURE_WRAP_S,G.CLAMP_TO_EDGE);G.texParameteri(G.TEXTURE_2D,G.TEXTURE_WRAP_T,G.CLAMP_TO_EDGE);const x=G.getExtension('EXT_texture_filter_anisotropic');if(x)G.texParameterf(G.TEXTURE_2D,x.TEXTURE_MAX_ANISOTROPY_EXT,16);return t;}
// textura que se repinta en cada fotograma. src() devuelve una imagen o un lienzo
function texV(id,src){const e=vivos[id]||(vivos[id]={ft:-1,ar:1,t:textura(hueco)});if(DRY){src();return e;}if(e.ft!==FT){const s=src();e.ar=s.width/s.height;subeTex(e.t,s);e.ft=FT;}return e;}
// Q: lista de {tex,x,y,z,rx,ry,rz,w,h,r,som,ord}; x,y desde el centro de la pantalla
function pinta3D(Q){if(!Q.length)return;Q.sort((a,b)=>(a.ord||0)-(b.ord||0));G.viewport(0,0,W,H);G.clearColor(0,0,0,0);G.clear(G.COLOR_BUFFER_BIT);G.useProgram(PR);G.enable(G.BLEND);G.blendFunc(G.ONE,G.ONE_MINUS_SRC_ALPHA);G.bindBuffer(G.ARRAY_BUFFER,VB);G.enableVertexAttribArray(0);G.enableVertexAttribArray(1);G.vertexAttribPointer(0,4,G.FLOAT,false,24,0);G.vertexAttribPointer(1,2,G.FLOAT,false,24,16);const u=n=>G.getUniformLocation(PR,n),D=1500,QQ=[];
 for(const q of Q){if(q.som)QQ.push({...q,w:q.w*1.28,h:q.h*1.22,y:q.y+q.h*.05,sm:q.som});QQ.push(q);}
 for(const q of QQ){const cx=Math.cos(q.rx||0),sx=Math.sin(q.rx||0),cy=Math.cos(q.ry||0),sy=Math.sin(q.ry||0),cz=Math.cos(q.rz||0),sz=Math.sin(q.rz||0),v=[];let fuera=false;
  for(const[a,b]of[[-1,-1],[1,-1],[-1,1],[1,1]]){let x=a*q.w/2,y=b*q.h/2,z=q.off||0;[x,y]=[x*cz-y*sz,x*sz+y*cz];[y,z]=[y*cx-z*sx,y*sx+z*cx];[x,z]=[x*cy+z*sy,-x*sy+z*cy];x+=q.x;y+=q.y;z+=q.z||0;if(z>D*.96)fuera=true;v.push(x/CX,-y/CY,0,(D-z)/D,(a+1)/2,(b+1)/2);}if(fuera)continue;
  let c=q.crop;if(!c){const ar=q.w/q.h,ta=q.tex.ar;let w=1,h=1;if(ar>ta)h=ta/ar;else w=ar/ta;c=[.5-w/2,cl((q.cy??.42)-h/2,0,1-h),w,h];}
  G.bufferData(G.ARRAY_BUFFER,new Float32Array(v),G.DYNAMIC_DRAW);G.bindTexture(G.TEXTURE_2D,q.tex.t);G.uniform4f(u('c'),...c);G.uniform2f(u('s'),q.w,q.h);G.uniform1f(u('r'),q.r||0);G.uniform1f(u('b'),q.b??1);G.uniform1f(u('sm'),q.sm||0);G.uniform1f(u('m'),q.r>0?1:0);G.drawArrays(G.TRIANGLE_STRIP,0,4);}
 g.drawImage(c3,0,0);}
// ---------- desenfoque de movimiento real: varias tomas por fotograma, sumadas en luz lineal
const out=document.createElement('canvas');out.width=W;out.height=H;const A=out.getContext('webgl2',{preserveDrawingBuffer:true,antialias:false});let PA,PO,TA,FB,TF;
function montaAcum(){if(!A.getExtension('EXT_color_buffer_float')||!A.getExtension('EXT_float_blend'))throw Error('Esta tarjeta gráfica no permite el desenfoque real');const vs='out vec2 u;void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);u=p;gl_Position=vec4(p*2.-1.,0,1);}';
 PA=prog(A,vs,'precision highp float;in vec2 u;out vec4 o;uniform sampler2D t;uniform float k;void main(){vec3 c=texture(t,vec2(u.x,1.-u.y)).rgb;o=vec4(pow(c,vec3(2.2))*k,1.);}');
 PO=prog(A,vs,'precision highp float;in vec2 u;out vec4 o;uniform sampler2D t;float h(vec2 p){return fract(sin(dot(p,vec2(12.9898,78.233)))*43758.5453);}void main(){vec3 c=pow(texture(t,u).rgb,vec3(1./2.2));o=vec4(c+(h(gl_FragCoord.xy)-.5)/255.,1.);}');
 const nn=()=>{for(const p of[A.TEXTURE_MIN_FILTER,A.TEXTURE_MAG_FILTER])A.texParameteri(A.TEXTURE_2D,p,A.NEAREST);};TA=A.createTexture();A.bindTexture(A.TEXTURE_2D,TA);nn();TF=A.createTexture();A.bindTexture(A.TEXTURE_2D,TF);A.texStorage2D(A.TEXTURE_2D,1,A.RGBA32F,W,H);nn();
 FB=A.createFramebuffer();A.bindFramebuffer(A.FRAMEBUFFER,FB);A.framebufferTexture2D(A.FRAMEBUFFER,A.COLOR_ATTACHMENT0,A.TEXTURE_2D,TF,0);A.viewport(0,0,W,H);}
function fotograma(n,N){A.bindFramebuffer(A.FRAMEBUFFER,FB);A.clearColor(0,0,0,0);A.clear(A.COLOR_BUFFER_BIT);A.useProgram(PA);A.enable(A.BLEND);A.blendFunc(A.ONE,A.ONE);A.uniform1f(A.getUniformLocation(PA,'k'),1/N);
 for(let i=0;i<N;i++){dibuja((n+(i/N)*.85)/FPS);A.bindTexture(A.TEXTURE_2D,TA);A.texImage2D(A.TEXTURE_2D,0,A.RGBA,A.RGBA,A.UNSIGNED_BYTE,cv);A.drawArrays(A.TRIANGLES,0,3);}
 A.bindFramebuffer(A.FRAMEBUFFER,null);A.disable(A.BLEND);A.useProgram(PO);A.bindTexture(A.TEXTURE_2D,TF);A.drawArrays(A.TRIANGLES,0,3);return out;}
// ---------- orden de las escenas
let LISTA=[],DUR=0;
function dibuja(t){g.setTransform(1,0,0,1,0,0);g.globalAlpha=1;g.filter='none';g.textAlign='left';g.shadowColor='transparent';blanco();let e=LISTA.find(e=>t<e.fin)||LISTA[LISTA.length-1];g.save();e.f.dibuja(t-e.ini,e.d,e);g.restore();}
window.carga=async()=>{if(G0.fuente){const f=new FontFace('Mia',`url("material/${encodeURI(G0.fuente)}")`,{weight:'100 900'});await f.load();document.fonts.add(f);}
 for(const[k,s]of Object.entries(MAT.fotos)){const i=new Image();i.src='material/'+encodeURI(s);await i.decode();IMG[k]=await createImageBitmap(i);}
 DUR=0;LISTA=G0.escenas.map((e,i)=>{const f=ESC[e.tipo];if(!f)throw Error(`La escena ${i+1} es de tipo «${e.tipo}» y no existe. Hay: ${Object.keys(ESC).join(', ')}`);const d=Math.max(e.dura||f.dura,f.min||.5);const x={...e,f,d,ini:DUR,fin:DUR+d,i};DUR+=d;return x;});
 PR=prog(G,'layout(location=0)in vec4 p;layout(location=1)in vec2 q;out vec2 u;void main(){u=q;gl_Position=p;}','precision highp float;in vec2 u;out vec4 o;uniform sampler2D t;uniform vec4 c;uniform vec2 s;uniform float r,b,m,sm;void main(){if(sm>0.){vec2 q=abs(u-.5)*2.;vec2 e=smoothstep(vec2(1.),vec2(.62),q);o=vec4(0,0,0,.26*sm*e.x*e.y);return;}vec4 k=texture(t,c.xy+u*c.zw);float a=1.;if(m>.5)k.rgb=mix(vec3(1.),k.rgb,b);else k.rgb*=b;if(m>.5){vec2 d=abs((u-.5)*s)-s*.5+r;float f=length(max(d,0.))+min(max(d.x,d.y),0.)-r;float fw=max(fwidth(f),1e-4);k.rgb*=mix(1.,.88,smoothstep(-2.2,-1.2,f/fw));a=1.-smoothstep(-.5,.5,f/fw);}o=vec4(k.rgb,k.a)*a;}');VB=G.createBuffer();
 montaAcum();return{W,H,FPS,DUR,oscuro:!!G0.fondo,total:Math.round(DUR*FPS),escenas:LISTA.map(e=>({tipo:e.tipo,ini:e.ini,fin:e.fin}))};};
const aTexto=(c,tipo)=>new Promise(r=>c.toBlob(b=>{const f=new FileReader();f.onload=()=>r(f.result.split(',')[1]);f.readAsDataURL(b);},tipo,.95));
const chico=document.createElement('canvas');chico.width=48;chico.height=27;const chx=chico.getContext('2d',{willReadFrequently:true});
// saca un fotograma. Si sale negro o se pierde la gráfica, avisa para que se repita
window.saca=async(n,N,tipo='image/png')=>{await prepara(n/FPS);const c=fotograma(n,N);if(G.isContextLost()||A.isContextLost())throw Error('grafica-perdida');chx.drawImage(c,0,0,48,27);const d=chx.getImageData(0,0,48,27).data;let m=0;for(let i=0;i<d.length;i+=4)m=Math.max(m,d[i],d[i+1],d[i+2]);return{negro:m<8,b:await aTexto(c,tipo)};};
// hoja de contactos: varios momentos en una sola imagen
window.hoja=async(ts,cols,N,ancho)=>{const w=ancho,h=Math.round(w*H/W),c=document.createElement('canvas');c.width=cols*(w+6);c.height=Math.ceil(ts.length/cols)*(h+6);const x=c.getContext('2d');x.fillStyle='#e33';x.fillRect(0,0,c.width,c.height);x.imageSmoothingQuality='high';for(let i=0;i<ts.length;i++){const n=Math.min(Math.round(ts[i]*FPS),Math.round(DUR*FPS)-1);await prepara(n/FPS);const a=i%cols*(w+6),b=Math.floor(i/cols)*(h+6);x.drawImage(fotograma(n,N),a,b,w,h);x.font='600 15px sans-serif';x.fillStyle='#e33';x.fillText((n/FPS).toFixed(2),a+6,b+18);}return aTexto(c,'image/jpeg');};
// sonidos de cada escena, colocados en el tiempo del vídeo
window.sonidos=()=>LISTA.flatMap(e=>(e.f.sonidos?e.f.sonidos(e.d,e):[]).map(([t,s,db=-16,tono=1,pan=0])=>({t:t+e.ini,s,db,tono,pan})));
