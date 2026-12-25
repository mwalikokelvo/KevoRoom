// Real DOM audit: thumb targets >=48px, glass backdrop-filter surface
// count, and rAF frame times while scrolling. Headless Chromium via CDP.
// Usage: CHROME=/path/to/chrome node tools/dom_audit.mjs [width] [dark]
import {spawn} from 'node:child_process';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {extname, join} from 'node:path';
const root = new URL('../kevoroom/static/', import.meta.url).pathname;
const types = {'.html':'text/html','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml','.png':'image/png','.webmanifest':'application/manifest+json'};
const server = createServer(async (req,res)=>{
  let name = req.url==='/' ? 'index.html' : decodeURIComponent(req.url.slice(1).split('?')[0]);
  if(name.includes('..')||name.includes('/')){res.writeHead(403);res.end();return;}
  try{ const body = await readFile(join(root,name));
    res.writeHead(200,{'Content-Type':types[extname(name)]||'text/plain'}); res.end(body);
  }catch{ res.writeHead(404); res.end(); }
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const port = server.address().port;
const chrome = process.env.CHROME || 'chromium';
const width = Number(process.argv[2]||1280), dark = process.argv[3]==='dark';
const proc = spawn(chrome,['--headless','--disable-gpu','--no-sandbox',
  '--remote-debugging-port=0',`--window-size=${width},900`,'about:blank'],
  {stdio:['ignore','pipe','pipe']});
const wsUrl = await new Promise((resolve,reject)=>{
  let buf=''; proc.stderr.on('data',d=>{buf+=d;
    const m=buf.match(/DevTools listening on (ws:\/\/\S+)/); if(m) resolve(m[1]);});
  proc.on('exit',()=>reject(new Error('chrome exited: '+buf.slice(-400))));
  setTimeout(()=>reject(new Error('chrome start timeout')),15000);
});
const ws = new WebSocket(wsUrl); await new Promise(r=>ws.onopen=r);
let id=0; const pending=new Map();
ws.onmessage=e=>{const m=JSON.parse(e.data);
  if(m.id&&pending.has(m.id)){pending.get(m.id)(m);pending.delete(m.id);}};
const send=(method,params={},sessionId)=>new Promise(r=>{
  const i=++id; pending.set(i,r);
  ws.send(JSON.stringify({id:i,method,params,...(sessionId?{sessionId}:{})}));});
const {result:{targetId}} = await send('Target.createTarget',{url:'about:blank'});
const {result:{sessionId}} = await send('Target.attachToTarget',{targetId,flatten:true});
const S=(m,p)=>send(m,p,sessionId);
await S('Page.enable'); await S('Runtime.enable');
if(dark) await S('Emulation.setEmulatedMedia',{features:[{name:'prefers-color-scheme',value:'dark'}]});
await S('Emulation.setDeviceMetricsOverride',{width,height:900,deviceScaleFactor:1,mobile:width<640});
await S('Page.navigate',{url:`http://127.0.0.1:${port}/`});
await new Promise(r=>setTimeout(r,2500));
const expr = `(async()=>{
  const els=[...document.querySelectorAll('button,a,input,select,textarea,[role=button]')];
  const bad=[],seen=new Set();
  for(const el of els){const r=el.getBoundingClientRect();
    const cs=getComputedStyle(el);
    if(r.width===0||r.height===0||cs.visibility==='hidden'||cs.display==='none')continue;
    if(el.type==='checkbox'||el.type==='radio')continue;
    if(r.width<47.5||r.height<47.5)bad.push({tag:el.tagName,cls:el.className,id:el.id,
      text:(el.textContent||el.value||'').trim().slice(0,30),
      w:Math.round(r.width),h:Math.round(r.height)});}
  const glass=[...document.querySelectorAll('*')].filter(el=>{
    const f=getComputedStyle(el).backdropFilter;return f&&f!=='none';})
    .map(el=>el.tagName+'.'+(el.className||el.id));
  const frames=[];let last=performance.now();
  await new Promise(done=>{let n=0;const step=t=>{frames.push(t-last);last=t;
    window.scrollBy(0,120);if(++n<60)requestAnimationFrame(step);else done();};
    requestAnimationFrame(step);});
  frames.shift();frames.sort((a,b)=>a-b);
  return {width:innerWidth,interactive:els.length,thumb_failures:bad,
    glass_surfaces:glass,glass_count:glass.length,
    frame_ms_median:frames[Math.floor(frames.length/2)],
    frame_ms_p95:frames[Math.floor(frames.length*.95)]};
})()`;
const {result} = await S('Runtime.evaluate',{expression:expr,awaitPromise:true,returnByValue:true});
if(result.exceptionDetails){console.error(JSON.stringify(result.exceptionDetails));process.exit(2);}
console.log(JSON.stringify(result.result.value,null,1));
ws.close(); proc.kill(); server.close();
if(result.result.value.thumb_failures.length) process.exitCode=1;
