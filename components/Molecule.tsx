'use client';
import {useRef,useState,useEffect} from 'react';

export type Geometry={atoms:[string,number,number,number][]; bonds:number[][]};
const colors:Record<string,string>={H:'#f4f8fb',C:'#647889',N:'#4c87ff',O:'#f85562',F:'#84d780',Cl:'#32be83',S:'#ebbd47',P:'#f59440',Br:'#bf6b47'};

export default function Molecule({model,example=false}:{model:Geometry;example?:boolean}){
  const [[ax,ay],turn]=useState(example ? [-.52,.13] : [-.32,.45]);
  const animation=useRef(0);
  function rotate(x:number,y:number){
    cancelAnimationFrame(animation.current);
    if(!example || matchMedia('(prefers-reduced-motion: reduce)').matches){turn([x,y]);return}
    const start=performance.now();
    function frame(t:number){
      const f=Math.min(1,Math.max(0,(t-start)/620));
      const k=1-(1-f)**3;
      turn([ax+(x-ax)*k,ay+(y-ay)*k]);
      if(f<1)animation.current=requestAnimationFrame(frame);
    }
    animation.current=requestAnimationFrame(frame);
  }
  useEffect(()=>()=>cancelAnimationFrame(animation.current),[]);
  const [zoom,scale]=useState(1);
  const drag=useRef<{x:number;y:number}|null>(null);
  const radius=Math.max(1,...model.atoms.map(([,x,y,z])=>Math.hypot(x,y,z)));
  // Fit the example in its viewBox at every angle, including after a drag.
  const height = example ? Math.max(...model.atoms.map(([,x,y,z])=>
    Math.abs(y*Math.cos(ax)-(z*Math.cos(ay)-x*Math.sin(ay))*Math.sin(ax)))) : 0;
  const factor=example ? Math.min(39, 141 / height) : 125/radius*zoom;
  const atoms=model.atoms.map(([el,x,y,z],id)=>{
    const x1=x*Math.cos(ay)+z*Math.sin(ay),z1=z*Math.cos(ay)-x*Math.sin(ay);
    return {id,el,x:250+x1*factor,y:155+(y*Math.cos(ax)-z1*Math.sin(ax))*factor,
      z:y*Math.sin(ax)+z1*Math.cos(ax),r:example ? (el==='H'?10:el==='O'?18:19)+.7*z1 : Math.min(19,factor*(el==='H'?.2:.35))};
  });
  const layers=model.bonds.map(([a,b,order],i)=>{
    const p=atoms[a],q=atoms[b],dx=q.x-p.x,dy=q.y-p.y,len=Math.hypot(dx,dy)||1;
    if(example){
      const width=order===2?5:10;
      const angle=Math.atan2(dy,dx)*180/Math.PI;
      return {z:(p.z+q.z)/2,item:<g key={'b'+i} transform={`translate(${p.x} ${p.y}) rotate(${angle})`}>
        {(order===2?[-5,5]:[0]).map(offset=><rect key={offset} x="5" y={offset-width/2}
          width={Math.max(0,len-10)} height={width} fill="url(#model-bond)" />)}
      </g>};
    }
    const offsets=order===3?[-6,0,6]:order>1?[-3,3]:[0];
    return {z:(p.z+q.z)/2, item:<g key={'b'+i}>{offsets.map(d=><line key={d}
      x1={p.x-d*dy/len} x2={q.x-d*dy/len} y1={p.y+d*dx/len} y2={q.y+d*dx/len}
      stroke="#b8c9d5" strokeWidth={order>1?3:5} strokeDasharray={order===1.5&&d>0?'4,3':undefined} />)}</g>};
  });
  for(const a of atoms) layers.push({z:a.z+(example ? .62 : .22),item:<g key={'a'+a.id}><title>{a.el+' '+(a.id+1)}</title>
    <circle cx={a.x} cy={a.y} r={a.r} fill={example?'url(#model-'+a.el+')':colors[a.el]||'#ae84d9'}
      stroke={example?'none':'#0c2638'} strokeWidth=".6"/>
    <circle cx={a.x} cy={a.y} r={a.r} fill={example?'url(#model-glint)':'url(#shine)'}/></g>});
  return <div className={example?'modelDemo':undefined}>
    <svg className={example?'demoCanvas':'molCanvas'} viewBox="0 0 500 310" role="img"
      aria-label={example?'Generated aspirin conformer. Drag to rotate.':'Calculated conformer. Drag to rotate.'}
      onPointerDown={e=>{cancelAnimationFrame(animation.current);e.currentTarget.setPointerCapture(e.pointerId);drag.current={x:e.clientX,y:e.clientY}}}
      onPointerMove={e=>{
        if(!drag.current||!e.currentTarget.hasPointerCapture(e.pointerId))return;
        const dx=e.clientX-drag.current.x,dy=e.clientY-drag.current.y;
        drag.current={x:e.clientX,y:e.clientY};
        if(dx||dy)turn(([x,y])=>[x+dy*.013,y+dx*.013]);
      }}
      onPointerUp={()=>{drag.current=null}}
      onPointerCancel={()=>{drag.current=null}}
      onLostPointerCapture={()=>{drag.current=null}}>
      {example?<defs>
        <linearGradient id="model-bond" x2="0" y2="1">
          <stop stopColor="#506f9a"/><stop offset=".25" stopColor="#e0eeff"/>
          <stop offset=".62" stopColor="#7c9bc1"/><stop offset="1" stopColor="#324975"/>
        </linearGradient>
        {Object.entries({C:['#629bff','#2057cc','#123688','#071c50','#2a60bf'],
          O:['#ffb1a8','#ff645c','#d13140','#871831','#f15552'],
          H:['#fff','#f6faff','#d4e2f6','#8ba4cb','#ceddf7']}).map(([symbol,stops])=>
          <radialGradient key={symbol} id={'model-'+symbol} cx=".34" cy=".26" r=".79">
            {stops.map((color,i)=><stop key={color} offset={[0,.34,.63,.87,1][i]} stopColor={color}/>)}
          </radialGradient>)}
        <radialGradient id="model-glint" cx=".31" cy=".22" r=".39">
          <stop stopColor="white" stopOpacity=".94"/><stop offset=".22" stopColor="white" stopOpacity=".53"/>
          <stop offset=".52" stopColor="white" stopOpacity=".1"/><stop offset="1" stopColor="white" stopOpacity="0"/>
        </radialGradient>
      </defs>:<defs><radialGradient id="shine"  cx=".32" cy=".25" r=".78"><stop stopColor="white" stopOpacity=".74"/><stop offset=".42" stopColor="white" stopOpacity="0"/><stop offset="1" stopColor="#061b28" stopOpacity=".6"/></radialGradient></defs>}
      {layers.sort((a,b)=>a.z-b.z).map(l=>l.item)}
    </svg>
    {example?<div className="modelControls">
      <span>Aspirin <span aria-hidden="true">·</span> C₉H₈O₄</span>
      <button type="button" aria-label="Rotate aspirin model" title="Rotate aspirin model" onClick={()=>rotate(ax,ay+.92)}>
        <svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M15 4l-3 3 3 3M12 7C5 7 2 9 2 12s4 5 10 5 10-2 10-5c0-2-1-3-3-4"/></svg>
      </button>
    </div>:<>
    <div className="labTools"><button onClick={()=>turn([ax,ay+.4])}>Rotate</button><button onClick={()=>turn([ax+.4,ay])}>Tilt</button>
      <input type="range" aria-label="Zoom" min=".6" max="2" step=".1" value={zoom} onChange={e=>scale(+e.target.value)}/>
      <button onClick={()=>{turn([-.32,.45]);scale(1)}}>Reset</button></div>
    <small>Drag to rotate · RDKit ETKDGv3, seed 42 · One generated conformer. No experimental pose or binding inference.</small></>}
  </div>;
}
