// foto de muchos momentos para revisar.  node hoja.cjs salida.jpg [desde] [hasta] [cuántos] [columnas]
const fs=require('fs'),{abre}=require('./comun.cjs');const[,,sal='hoja.jpg',a='0',b,n='24',c]=process.argv;
(async()=>{const x=await abre(),{info:i}=x,A=+a,B=b?+b:i.DUR,N=+n,co=+c||(i.H>i.W?8:4),ts=Array.from({length:N},(_,k)=>A+(B-A)*(k+.5)/N);
 fs.writeFileSync(sal,Buffer.from(await x.p.evaluate(`hoja(${JSON.stringify(ts)},${co},5,${i.H>i.W?230:480})`),'base64'));await x.b.close();
 console.log(`${sal} · el vídeo dura ${i.DUR.toFixed(1)} s`);i.escenas.forEach((e,k)=>console.log(`${k+1}. ${e.tipo}  ${e.ini.toFixed(2)}–${e.fin.toFixed(2)}`));})().catch(e=>{console.error('FALLO',e.message);process.exit(1);});
