'use client';
import {useState} from 'react';
import {authHeaders} from '@/lib/billing';

type Room={record:{query:string;search_id:string;coverage:{relations:Record<string,number>}};comments:{author:string;text:string;time:string}[];expires:number};

export default function ReviewRoom({id}:{id?:string}){
  const [code,setCode]=useState(''), [room,setRoom]=useState<Room>(), [author,name]=useState(''), [text,edit]=useState('');
  const [busy,setBusy]=useState(false),[message,tell]=useState('');
  async function act(action:'join'|'share'|'post'|'close'){
    setBusy(true);tell('');
    try{
      const base='/api/search/'+encodeURIComponent(id||'')+'/review';
      let token=code.trim();
      if(action==='share'||action==='close'){
        const r=await fetch(base,{method:action==='share'?'POST':'DELETE',headers:await authHeaders()});
        if(!r.ok)throw Error('Only the owner of a completed run can manage reviews.');
        if(action==='close'){setRoom(undefined);setCode('');tell('Review closed. Comments deleted.');return}
        token=(await r.json()).code;setCode(token);
      }
      const r=await fetch('/api/review',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Code':token},
        body:action==='post'?JSON.stringify({author:author.trim(),text:text.trim()}):undefined});
      if(!r.ok)throw Error(r.status===404?'Invalid, expired or closed review.':'Could not update this review.');
      setRoom(await r.json());if(action==='post')edit('');
    }catch(e){tell((e as Error).message)}finally{setBusy(false)}
  }
  return <details className="reviewBox">
    <summary>Lab review · {room?room.record.query:'Join or share a discussion'}</summary>
    <p>Anyone with the code can read this run’s query, evidence counts and file hashes, and comment for 24 hours. No raw files or private notes. Display names are unverified. Use public research only.</p>
    <fieldset disabled={busy}>
      <div className="labTools">
        <input className="field" aria-label="Review code" value={code} placeholder="Paste a review code" onChange={e=>{setCode(e.target.value);setRoom(undefined)}}/>
        <button disabled={!code.trim()} onClick={()=>act('join')}>{room?'Refresh':'Join'}</button>
        {id&&<button onClick={()=>act('share')}>Create or rotate code</button>}
        {id&&<button onClick={()=>{if(window.confirm('Close this run’s review and delete all its comments?'))act('close')}}>Close this run’s review</button>}
      </div>
      {room&&<div className="roomBody">
        <h3>{room.record.query} · {room.record.search_id}</h3>
        <small>Expires {new Date(room.expires*1000).toLocaleString()} · Copy the code above to invite reviewers on this server.</small>
        <p>{Object.entries(room.record.coverage.relations).map(([k,v])=>k+' '+v).join(' · ')}</p>
        {room.comments.map((c,i)=><blockquote key={i}><b>{c.author}</b> · {new Date(c.time).toLocaleString()}<br/>{c.text}</blockquote>)}
        <input className="field" placeholder="Display name" aria-label="Display name" value={author} maxLength={60} onChange={e=>name(e.target.value)}/>
        <textarea className="field" placeholder="Add a review comment" aria-label="Review comment" value={text} maxLength={1500} onChange={e=>edit(e.target.value)}/>
        <button disabled={!author.trim()||!text.trim()} onClick={()=>act('post')}>Post comment</button>
      </div>}
    </fieldset>
    <p role="status">{busy?'Updating…':message}</p>
  </details>;
}
