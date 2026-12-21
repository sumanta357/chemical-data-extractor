'use client';
import {useRef,useState} from 'react';

export type Geometry={atoms:[string,number,number,number][]; bonds:number[][]};
const colors:Record<string,string>={H:'#f4f8fb',C:'#647889',N:'#4c87ff',O:'#f85562',F:'#84d780',Cl:'#32be83',S:'#ebbd47',P:'#f59440',Br:'#bf6b47'};

export default function Molecule({model}:{model:Geometry}){
  const [[ax,ay],turn]=useState([-.32,.45]);
  const [zoom,scale]=useState(1);
  const drag=useRef<{x:number;y:number}|null>(null);
  const radius=Math.max(1,...model.atoms.map(([,x,y,z])=>Math.hypot(x,y,z)));
  const factor=125/radius*zoom;
  const atoms=model.atoms.map(([el,x,y,z],id)=>{
    const x1=x*Math.cos(ay)+z*Math.sin(ay),z1=z*Math.cos(ay)-x*Math.sin(ay);
    return {id,el,x:250+x1*factor,y:155+(y*Math.cos(ax)-z1*Math.sin(ax))*factor,
      z:y*Math.sin(ax)+z1*Math.cos(ax),r:Math.min(19,factor*(el==='H'?.2:.35))};
  });
  const layers=model.bonds.map(([a,b,order],i)=>{
    const p=atoms[a],q=atoms[b],dx=q.x-p.x,dy=q.y-p.y,len=Math.hypot(dx,dy)||1;
    const offsets=order===3?[-6,0,6]:order>1?[-3,3]:[0];
    return {z:(p.z+q.z)/2, item:<g key={'b'+i}>{offsets.map(d=><line key={d}
      x1={p.x-d*dy/len} x2={q.x-d*dy/len} y1={p.y+d*dx/len} y2={q.y+d*dx/len}
      stroke="#b8c9d5" strokeWidth={order>1?3:5} strokeDasharray={order===1.5&&d>0?'4,3':undefined} />)}</g>};
  });
  for(const a of atoms) layers.push({z:a.z+.22,item:<g key={'a'+a.id}><title>{a.el} {a.id+1}</title>
    <circle cx={a.x} cy={a.y} r={a.r} fill={colors[a.el]||'#ae84d9'} stroke="#0c2638" strokeWidth=".6"/>
    <circle cx={a.x} cy={a.y} r={a.r} fill="url(#shine)"/></g>});
  return <div>
    <svg className="molCanvas" viewBox="0 0 500 310" role="img" aria-label="Calculated conformer. Drag to rotate."
      onPointerDown={e=>{e.currentTarget.setPointerCapture(e.pointerId);drag.current={x:e.clientX,y:e.clientY}}}
      onPointerMove={e=>{
        if(!drag.current||!e.currentTarget.hasPointerCapture(e.pointerId))return;
        const dx=e.clientX-drag.current.x,dy=e.clientY-drag.current.y;
        drag.current={x:e.clientX,y:e.clientY};
        if(dx||dy)turn(([x,y])=>[x+dy*.013,y+dx*.013]);
      }}
      onPointerUp={()=>{drag.current=null}}
      onPointerCancel={()=>{drag.current=null}}
      onLostPointerCapture={()=>{drag.current=null}}>
      <defs><radialGradient id="shine" cx=".32" cy=".25" r=".78"><stop stopColor="white" stopOpacity=".74"/><stop offset=".42" stopColor="white" stopOpacity="0"/><stop offset="1" stopColor="#061b28" stopOpacity=".6"/></radialGradient></defs>
      {layers.sort((a,b)=>a.z-b.z).map(l=>l.item)}
    </svg>
    <div className="labTools"><button onClick={()=>turn([ax,ay+.4])}>Rotate</button><button onClick={()=>turn([ax+.4,ay])}>Tilt</button>
      <input type="range" aria-label="Zoom" min=".6" max="2" step=".1" value={zoom} onChange={e=>scale(+e.target.value)}/>
      <button onClick={()=>{turn([-.32,.45]);scale(1)}}>Reset</button></div>
    <small>Drag to rotate · RDKit ETKDGv3, seed 42 · One generated conformer. No experimental pose or binding inference.</small>
  </div>;
}
