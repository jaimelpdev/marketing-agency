// crea los efectos por código (sin derechos), los coloca donde pasa cada cosa y los mezcla con tu música
const fs=require('fs'),path=require('path'),{abre,ff,AQUI}=require('./comun.cjs'),SR=48000,TAU=2*Math.PI;let sem=7;const rnd=()=>{sem=(sem*16807)%2147483647;return sem/1073741823.5-1;};
const crea=(d,f)=>{const n=Math.round(d*SR),x=new Float32Array(n);for(let i=0;i<n;i++)x[i]=f(i/SR,i/n,i);return x;};
// ruido filtrado con un barrido de frecuencia: es un «whoosh»
const viento=(d,f0,f1,f2,Q,pico)=>{let l=0,b=0;return crea(d,(t,k)=>{const f=k<pico?f0*Math.pow(f1/f0,k/pico):f1*Math.pow(f2/f1,(k-pico)/(1-pico)),w=2*Math.sin(Math.PI*Math.min(f,9000)/SR),h=rnd()-l-b/Q;b+=w*h;l+=w*b;const e=k<pico?Math.pow(k/pico,2):Math.pow(1-(k-pico)/(1-pico),2.2);return b*e;});};
const S={aire:{x:viento(.62,220,1500,320,1.1,.45),p:.28},swoosh:{x:viento(.4,400,3600,700,1.5,.42),p:.168},
 pop:{x:crea(.13,t=>Math.sin(TAU*(420*t+38*(1-Math.exp(-t*60))/6))*Math.exp(-t*42)*Math.min(1,t*900)),p:.004},
 clic:{x:crea(.06,t=>(Math.sin(TAU*2300*t)*.5+rnd()*.5)*Math.exp(-t*260)+.35*Math.sin(TAU*320*t)*Math.exp(-t*120)),p:.001},
 tecla:{x:crea(.05,t=>rnd()*.6*Math.exp(-t*330)+Math.sin(TAU*1250*t)*.35*Math.exp(-t*220)+.3*Math.sin(TAU*240*t)*Math.exp(-t*130)),p:.001},
 golpe:{x:crea(.9,t=>Math.sin(TAU*(46*t+70*(1-Math.exp(-t*26))/26))*Math.exp(-t*5.2)*Math.min(1,t*700)+rnd()*.05*Math.exp(-t*50)),p:.01},
 corte:{x:(()=>{const a=viento(.3,1800,7500,2600,2.4,.2);return crea(.3,(t,k,i)=>a[i]+.25*Math.sin(TAU*5200*t)*Math.exp(-t*34));})(),p:.05},
 subida:{x:viento(.9,180,3400,3000,2.2,.94),p:.84}};
for(const k in S){let m=0;for(const v of S[k].x)m=Math.max(m,Math.abs(v));S[k].x=S[k].x.map(v=>v/m);}
const mide=(y,a,b)=>{let s=0;for(let i=a*2;i<b*2;i++)s+=y[i]*y[i];return Math.sqrt(s/Math.max(1,(b-a)*2));};
(async()=>{const{b,p,info}=await abre(),E=await p.evaluate('sonidos()'),G=await p.evaluate('GUION.musica||null');await b.close();const N=Math.round(info.DUR*SR),fx=new Float32Array(N*2);
 for(const e of E){const q=S[e.s];if(!q){console.log('sonido desconocido:',e.s);continue;}const a=Math.pow(10,e.db/20),n=Math.floor(q.x.length/e.tono),s0=Math.round((e.t-q.p/e.tono)*SR);for(let i=0;i<n;i++){const j=s0+i;if(j<0||j>=N)continue;const u=i*e.tono,k=Math.floor(u),v=(q.x[k]+(q.x[Math.min(k+1,q.x.length-1)]-q.x[k])*(u-k))*a;fx[j*2]+=v*Math.min(1,1-e.pan);fx[j*2+1]+=v*Math.min(1,1+e.pan);}}
 const M=path.join(AQUI,'material'),mf=fs.readdirSync(M).find(f=>/^musica\.(mp3|wav|m4a|aac|flac|ogg)$/i.test(f)),y=new Float32Array(N*2);
 if(mf){const r=ff(['-ss',String(G?.desde||0),'-t',String(info.DUR),'-i',path.join(M,mf),'-ac','2','-ar',String(SR),'-f','f32le','-']),m=new Float32Array(r.buffer.slice(r.byteOffset,r.byteOffset+r.length-r.length%8)),L=Math.min(N,m.length/2);if(L<N-SR/2)console.log(`AVISO: la música dura ${(L/SR).toFixed(1)} s y el vídeo ${info.DUR.toFixed(1)} s.`);
  const k=Math.pow(10,(G?.volumen??-20)/20)/(mide(m,0,L)||1);let env=0;const ca=Math.exp(-1/(.09*SR));for(let i=0;i<L;i++){env=Math.max(Math.abs(fx[i*2]),Math.abs(fx[i*2+1]),env*ca);const t=i/SR,f=Math.min(1,t/.2,(L/SR-t)/1.3)*k/(1+1.1*env);y[i*2]=m[i*2]*f;y[i*2+1]=m[i*2+1]*f;}}else console.log('Sin música: pon material/musica.mp3 si quieres.');
 for(let i=0;i<y.length;i++)y[i]+=fx[i];ff(['-f','f32le','-ar',String(SR),'-ac','2','-i','-','-af','alimiter=limit=0.501:attack=3:release=60:level=false',path.join(AQUI,'_cache/mezcla.wav')],{input:Buffer.from(y.buffer)});console.log(`Sonido listo: ${E.length} efectos.`);})().catch(e=>{console.error('FALLO',e.message);process.exit(1);});
