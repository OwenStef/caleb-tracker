// Shared by index.html and compare.html.
const F={SL:730,GS:1010,DH:1250,SG:1190},N={SL:'Slalom',GS:'Giant slalom',DH:'Downhill',SG:'Super-G'},$=i=>document.getElementById(i);
const LEVEL={FIS:'FIS race',UNI:'College race',CHL:'FIS Challenge League',NAC:'NorAm Cup',ENL:'Entry League',NJR:'Junior race',NC:'National Championships'};
const day=s=>new Date(s+'T12:00:00'),fmt=(s,o)=>day(s).toLocaleDateString('en-US',o||{weekday:'short',month:'short',day:'numeric'});
const el=(t,x,c)=>{const e=document.createElement(t);if(x!=null)e.textContent=x;if(c)e.className=c;return e};
const svg=(t,a)=>{const e=document.createElementNS('http://www.w3.org/2000/svg',t);for(const k in a)e.setAttribute(k,a[k]);return e};
const secs=s=>{const p=s.trim().split(':').map(Number);return p.some(isNaN)||!s.trim()?NaN:p.reduce((a,b)=>a*60+b,0)};
const pc=x=>x<.01?'under 1%':x>.99?'over 99%':Math.round(x*100)+'%',row=(...c)=>{const t=el('tr');for(const x of c)t.append(x instanceof Node?x:el('td',x));return t};
const place=r=>/^\d+$/.test(r.pos)?r.pos+(r.of?' of '+r.of:''):r.pos.replace(/^(DNF|DSQ|DNS|DNQ)(\d)?$/,(m,k,n)=>({DNF:'Did not finish',DSQ:'Disqualified',DNS:'Did not start',DNQ:'Missed the second run'})[k]+(n&&k!=='DNQ'?' run '+n:''));
const list=a=>a.length<2?a.join(''):a.slice(0,-1).join(', ')+' and '+a[a.length-1];
const get=u=>fetch(u,{cache:'no-cache'}).then(r=>{if(!r.ok)throw Error(u);return r.json()});
const today=new Date().toLocaleDateString('en-CA',{timeZone:'America/New_York'});
// Predictions and comparisons are encrypted files in locked/ (see vault.py). The password never leaves the browser.
const bytes=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
const vault={key:null,
 async open(raw){const k=await crypto.subtle.importKey('raw',raw,'AES-GCM',false,['decrypt']);try{await vault.plain('lock',bytes(vault.lock.check),k);vault.key=k;return true}catch{return false}},
 plain:(name,b,k)=>crypto.subtle.decrypt({name:'AES-GCM',iv:b.slice(0,12),additionalData:new TextEncoder().encode(name)},k,b.slice(12)),
 // Opens with the key this device kept, if there is one and it still fits.
 async start(){let kept;try{kept=localStorage.getItem('tracker')}catch{}
  if(kept)try{vault.lock=await get('locked/lock.json');if(!await vault.open(bytes(kept)))localStorage.removeItem('tracker')}catch(e){console.error(e)}},
 async enter(word){vault.lock=vault.lock||await get('locked/lock.json');
  const p=await crypto.subtle.importKey('raw',new TextEncoder().encode(word.normalize('NFKC').trim()),'PBKDF2',false,['deriveBits']);
  const raw=new Uint8Array(await crypto.subtle.deriveBits({name:'PBKDF2',hash:'SHA-256',salt:bytes(vault.lock.salt),iterations:vault.lock.rounds},p,256));
  if(!await vault.open(raw))return false;localStorage.setItem('tracker',btoa(String.fromCharCode(...raw)));return true},
 async read(name){const r=await fetch('locked/'+name+'.bin',{cache:'no-cache'});if(!r.ok)throw Error(name);
  const b=await vault.plain(name,new Uint8Array(await r.arrayBuffer()),vault.key);return new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'))).json()},
 points(p,q={}){for(const k in q)p[k]={...p[k],...q[k]};return p},
 join(ix,more){for(const r of ix.racers){const {points,...x}=more.racers[r.slug]||{};Object.assign(r,x);vault.points(r.points,points)}
  return {...ix,group:more.group,college:more.college,racers:ix.racers.concat(more.benchmarks)}},
 async racer(r){if(r.file)return vault.read(r.file);const d=await get('racers/'+r.slug+'.json');if(!vault.key)return d;
  const {racer,points,races,...x}=await vault.read(r.slug);Object.assign(d,x);vault.points(d.points,points);
  for(const e of d.schedule.concat(d.extras))Object.assign(e,races[[e.date,e.event,e.disc,e.codex||''].join('|')]);return d}};
// The way in and out: the "more" button at the end of the page, or #more in the address.
function door(){const f=$('door'),i=f.querySelector('input'),say=f.querySelector('[role=status]');
 if(vault.key){const b=el('button','Lock on this device','btn plain');b.type='button';b.onclick=()=>{localStorage.removeItem('tracker');location.href='./'};f.replaceChildren(b)}
 const show=()=>{f.hidden=false;f.scrollIntoView({block:'center'});i.focus()};$('dot').onclick=()=>f.hidden?show():f.hidden=true;if(location.hash==='#more'&&!vault.key)show();
 f.onsubmit=async e=>{e.preventDefault();say.textContent='Checking…';try{if(await vault.enter(i.value)){location.hash==='#more'&&history.replaceState(null,'',location.pathname+location.search);location.reload()}else say.textContent="That didn't match."}catch(x){console.error(x);say.textContent="That didn't load. Try again."}}}
const GROUPS=[['Bates men',r=>!r.benchmark&&r.team==='Bates College'&&r.sex==='M','BM'],['Bates women',r=>!r.benchmark&&r.team==='Bates College'&&r.sex==='W','BW'],['Favorites',r=>!r.benchmark&&r.team!=='Bates College','F'],['Benchmarks for Caleb',r=>r.benchmark,'B']];
const picker=(sel,racers,value)=>{for(const [n,t] of GROUPS){const rs=racers.filter(t);if(!rs.length)continue;const g=el('optgroup');g.label=n;for(const r of rs){const o=el('option',r.name);o.value=r.slug;g.append(o)}sel.append(g)}sel.value=value};

function sentences(es,who){const W=who==='group',out=[];
 const when={'Early season, through December':'in November and December','January':'in January','February':'in February','March and April':'in March and April','The day after another race':'the day after another race','After a week or more off':'after a week or more without racing','Right after not finishing':'in the start right after not finishing','College races':'in college races','Strong fields':'in the stronger half of fields'};
 for(const e of es){if(e.strength==='none')continue;const a=Math.abs(e.diff),lead=e.strength==='clear'?'Clear: ':'Possible: ';let t;
  if(e.kind==='points')t=(W?'scores run about '+a.toFixed(0)+' points ':'scores average '+a.toFixed(0)+' points ')+(e.diff>0?'worse ':'better ')+when[e.name]+' than '+(W?'the rest of the year':'at other times')+(W?', for '+e.agree+' of '+e.racers+' racers':' ('+e.n+' scores)');
  else if(e.kind==='runs')t=W?null:'the '+(e.diff>0?'second':'first')+' run is usually the better one, in '+(e.diff>0?e.up:e.down)+' of '+e.n+' races';
  else if(e.name.startsWith('Slalom'))t=W?'slalom starts end in a finish '+(a*100).toFixed(0)+' percentage points '+(e.diff<0?'less':'more')+' often than giant slalom starts, for '+e.agree+' of '+e.racers+' racers':'finishes '+pc(e.with)+' of slaloms and '+pc(e.without)+' of giant slaloms';
  else t=W?'finishing is '+(a*100).toFixed(0)+' percentage points '+(e.diff<0?'less':'more')+' likely '+when[e.name]+', for '+e.agree+' of '+e.racers+' racers':'finishes '+pc(e.with)+' of races '+when[e.name]+', against '+pc(e.without)+' otherwise';
  if(t)out.push([e.strength==='clear'?0:1,lead+t+'.'])}
 return out.sort((a,b)=>a[0]-b[0]).map(x=>x[1])}

// raw: [date, series, points, hill, place, field size]. series: {key: [color, name]}. Lines are season medians.
function chart(raw,box,series){
 const pts=raw.map(r=>({t:+day(r[0]),d:r[1],v:r[2],at:r[3],pos:r[4],of:r[5],date:r[0]}));
 const draw=()=>{const W=Math.max(300,box.clientWidth),H=W<500?260:320,L=34,R=8,T=10,B=26;box.replaceChildren();
  const s=svg('svg',{viewBox:`0 0 ${W} ${H}`,role:'img','aria-label':'FIS points for every scored race. The season table below has the same story in numbers.'});box.append(s);
  const lo=Math.floor((Math.min(...pts.map(p=>p.v))-3)/20)*20,hi=Math.ceil((Math.max(...pts.map(p=>p.v))+3)/20)*20,t0=Math.min(...pts.map(p=>p.t))-12e8,t1=Math.max(...pts.map(p=>p.t))+12e8;
  const X=t=>L+(t-t0)/(t1-t0)*(W-L-R),Y=v=>T+(v-Math.max(0,lo))/(hi-Math.max(0,lo))*(H-T-B),step=hi-lo>160?40:20;
  for(let v=Math.max(0,lo);v<=hi;v+=step){s.append(svg('line',{x1:L,x2:W-R,y1:Y(v),y2:Y(v),stroke:'var(--rule)'}));const x=svg('text',{x:L-6,y:Y(v)+4,'text-anchor':'end'});x.textContent=v;s.append(x)}
  const se=p=>{const y=+p.date.slice(0,4);return p.date.slice(5,7)>='07'?y+1:y},ss=[...new Set(pts.map(se))].sort();
  ss.forEach(y=>{const g=pts.filter(p=>se(p)===y),a=Math.min(...g.map(p=>p.t)),b=Math.max(...g.map(p=>p.t));const x=svg('text',{x:Math.min(W-R-22,Math.max(L+16,(X(a)+X(b))/2)),y:H-8,'text-anchor':'middle'});x.textContent=W<500?"'"+String(y).slice(2):(y-1)+'/'+String(y).slice(2);s.append(x);
   for(const k in series){const q=g.filter(p=>p.d===k).map(p=>p.v).sort((m,n)=>m-n);if(q.length<3)continue;const m=q.length%2?q[(q.length-1)/2]:(q[q.length/2]+q[q.length/2-1])/2;s.append(svg('line',{x1:X(a)-6,x2:X(b)+6,y1:Y(m),y2:Y(m),stroke:series[k][0],'stroke-width':2,'stroke-linecap':'round'}))}});
  for(const p of pts)s.append(svg('circle',{cx:X(p.t),cy:Y(p.v),r:4,fill:series[p.d][0],'fill-opacity':.8,stroke:'var(--card)','stroke-width':1}));
  const ring=svg('circle',{r:7,fill:'none',stroke:'var(--ink)','stroke-width':2,visibility:'hidden'});s.append(ring);const tip=el('div',null,'tip');tip.hidden=true;box.append(tip);
  const off=()=>{tip.hidden=true;ring.setAttribute('visibility','hidden')};
  const on=e=>{const b=s.getBoundingClientRect(),mx=(e.clientX-b.left)*W/b.width,my=(e.clientY-b.top)*H/b.height;let best,bd=1600;for(const p of pts){const q=(X(p.t)-mx)**2+(Y(p.v)-my)**2;if(q<bd){bd=q;best=p}}
   if(!best)return off();const x=X(best.t),y=Y(best.v);ring.setAttribute('cx',x);ring.setAttribute('cy',y);ring.setAttribute('visibility','visible');
   tip.replaceChildren(el('div',fmt(best.date,{month:'short',day:'numeric',year:'numeric'})),el('div',best.at),el('div',series[best.d][1]+': '+best.v.toFixed(2)+' points, place '+place(best)));tip.hidden=false;
   tip.style.left=Math.min(Math.max(0,x-tip.offsetWidth/2),W-tip.offsetWidth)+'px';tip.style.top=(y>H/2?y-tip.offsetHeight-12:y+14)+'px'};
  s.addEventListener('pointermove',on);s.addEventListener('pointerdown',on);s.addEventListener('pointerleave',off)};
 draw();let w=box.clientWidth;box.watch?.disconnect();box.watch=new ResizeObserver(()=>{if(Math.abs(box.clientWidth-w)>4){w=box.clientWidth;draw()}});box.watch.observe(box);
}
