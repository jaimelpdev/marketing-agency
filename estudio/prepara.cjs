// lee la carpeta material/ y deja los vídeos listos. Los originales no se tocan.  node prepara.cjs [segundos por vídeo]
const fs=require('fs'),path=require('path'),{ff,AQUI}=require('./comun.cjs'),M=path.join(AQUI,'material'),C=path.join(AQUI,'_cache'),SEG=+process.argv[2]||4;
fs.mkdirSync(M,{recursive:true});fs.mkdirSync(path.join(C,'v'),{recursive:true});const out={clips:{},fotos:{}},F=fs.readdirSync(M).filter(f=>!f.startsWith('.')).sort((a,b)=>a.localeCompare(b,'es',{numeric:true}));
for(const f of F){const e=path.extname(f).toLowerCase(),n=path.basename(f,path.extname(f)).replace(/[^\p{L}\p{N}_-]+/gu,'-');
 if(['.png','.jpg','.jpeg','.webp','.svg'].includes(e))out.fotos[n]=f;
 else if(['.mp4','.mov','.m4v','.webm','.mkv'].includes(e)){const d=path.join(C,'v',n),src=path.join(M,f),sello=path.join(d,'sello.txt'),s=`${fs.statSync(src).size}-${fs.statSync(src).mtimeMs}-${SEG}`;
  if(!fs.existsSync(sello)||fs.readFileSync(sello,'utf8')!=s){fs.rmSync(d,{recursive:true,force:true});fs.mkdirSync(d,{recursive:true});ff(['-i',src,'-t',String(SEG),'-an','-vf',"fps=30,scale='if(gt(iw,ih),-2,min(1080,iw))':'if(gt(iw,ih),min(1080,ih),-2)'",'-q:v','2',path.join(d,'%03d.jpg')]);fs.writeFileSync(sello,s);}
  const k=fs.readdirSync(d).filter(x=>x.endsWith('.jpg')).length;if(k)out.clips[n]={n:k};console.log('vídeo',n,k,'fotogramas');}}
fs.writeFileSync(path.join(C,'material.js'),'window.MATERIAL='+JSON.stringify(out,null,1));
console.log(`Listo: ${Object.keys(out.clips).length} vídeos y ${Object.keys(out.fotos).length} fotos.`+(out.fotos.logo?'':' Sin logo.png: se usará la inicial de la marca.')+(Object.keys(out.clips).length?'':' Sin vídeos: se verán bolas de color de prueba.'));
