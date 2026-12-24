// piezas comunes: encuentra Chrome y ffmpeg en Mac, Windows o Linux
const fs=require('fs'),path=require('path'),{execFileSync,spawnSync}=require('child_process'),{pathToFileURL}=require('url');
const falta=m=>{console.error('\n'+m+'\n');process.exit(1);};
exports.AQUI=__dirname;
exports.ffmpeg=(()=>{try{const f=require('ffmpeg-static');if(f&&fs.existsSync(f))return f;}catch{}return spawnSync('ffmpeg',['-version']).status===0?'ffmpeg':null;})();
exports.pideFfmpeg=()=>exports.ffmpeg||falta('Falta ffmpeg. Ejecuta «npm install» en esta carpeta.');
exports.ff=(a,o={})=>execFileSync(exports.pideFfmpeg(),['-v','error','-y',...a],{maxBuffer:1<<30,...o});
const donde=()=>{const e=process.env,L=[e.CHROME,'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',path.join(e.HOME||'','Applications/Google Chrome.app/Contents/MacOS/Google Chrome'),'/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',...[e.PROGRAMFILES,e['PROGRAMFILES(X86)'],e.LOCALAPPDATA].filter(Boolean).flatMap(p=>[path.join(p,'Google/Chrome/Application/chrome.exe'),path.join(p,'Microsoft/Edge/Application/msedge.exe')]),'/usr/bin/google-chrome','/usr/bin/chromium','/usr/bin/chromium-browser'];return L.find(p=>p&&fs.existsSync(p))||falta('No encuentro Google Chrome. Instálalo o indica su ruta con la variable CHROME.');};
exports.abre=async()=>{let pp;try{pp=require('puppeteer-core');}catch{falta('Falta puppeteer-core. Ejecuta «npm install» en esta carpeta.');}
 if(!fs.existsSync(path.join(__dirname,'_cache/material.js')))falta('Primero ejecuta: node prepara.cjs');
 const b=await pp.launch({executablePath:donde(),headless:'new',protocolTimeout:900000,args:[...(process.platform=='darwin'?['--use-angle=metal']:[]),...(process.env.SIN_GPU||(process.platform=='linux'&&!fs.existsSync('/dev/dri'))?['--use-angle=swiftshader','--use-gl=angle','--enable-unsafe-swiftshader']:[]),'--enable-gpu','--ignore-gpu-blocklist','--allow-file-access-from-files','--force-color-profile=srgb','--hide-scrollbars','--disable-background-timer-throttling','--disable-renderer-backgrounding']});
 const p=await b.newPage();p.on('pageerror',e=>console.error('ERROR en la página:',e.message));p.on('console',m=>{if(m.type()=='error')console.error('AVISO:',m.text());});await p.goto(pathToFileURL(path.join(__dirname,'index.html')).href);const info=await p.evaluate('carga()');return{b,p,info};};
