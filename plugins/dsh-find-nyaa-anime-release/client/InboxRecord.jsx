import React,{useState} from 'react';
import {Check,Download,ChevronDown,ExternalLink} from 'lucide-react';
import { Cover } from './Cover.jsx';
import { card,cloudLink } from './workbench.mjs';
import { nextCheckLabel } from './presentation.mjs';

export function InboxRecord({record:r,action,busy,config}) {
  const [hash,select]=useState(null), p=r.plan || {}, c=card(r,hash), {item,d}=c;
  const qb=config?.qbittorrent || {}, cloud=config?.bangumi?.connected, href=cloud && cloudLink(r,item);
  const command=c.command==='download' && !qb.configured?'copy':c.command;
  const [copied,setCopied]=useState(null);
  const dispatch=async name=>{const result=await action(name,r,item?.infoHash);if(name==='copy' && result)setCopied(item.infoHash);};
  const quickLater=c.group==='tonight' && item?.canDownload && (!qb.configured || copied===item.infoHash);
  const facts=x=>[x.source,x.quality,x.scope==='movie'?'整部电影':x.regularEpisodes?'正篇 '+x.regularEpisodes+' 集':x.episode?'第 '+x.episode+' 集':x.scope==='season'?'整季':null,x.subtitle,x.size,x.group,x.downgraded?'已降级':null,x.subtitleFallback?'无中字兜底':null].filter(Boolean).join(' · ');
  return <article className="wb-entry" data-section={c.group}>
    <Cover url={r.coverUrl}/><div className="wb-body"><strong>{r.title} {r.season}</strong><small>{c.label}{!c.batch && c.seen>0?' · 已看 E'+String(c.seen).padStart(2,'0'):''}{p.nextCheck?' · 下次 '+nextCheckLabel(p):''}</small>
    {c.group!=='archive' && (c.choices.length>1?<fieldset><legend>选择资源</legend>{c.choices.map(x=><label key={x.infoHash}><input type="radio" name={'candidate-'+r.id} checked={item===x} onChange={()=>select(x.infoHash)}/><span>{x.title || facts(x)}<small>{facts(x)}</small></span></label>)}</fieldset>:item && <small>{facts(item) || item.title}</small>)}
    {d.status==='downloading' && <progress max="1" value={d.progress ?? undefined} aria-label="下载进度"/>}
    {cloud && !c.batch && r.watchedCount>c.seen && !p.archived && <small>Bangumi 已看到 E{String(r.watchedCount).padStart(2,'0')} · <button onClick={()=>action('follow',r,r.watchedCount)}>本地跟进</button></small>}
    </div><div className="wb-actions">{command && <button className="anime-primary" disabled={busy} onClick={()=>dispatch(command)}>{['seen','archive','watched'].includes(command)?<Check size={15}/>:null}{command==='copy'?'复制磁力':c.button}</button>}
    {quickLater && <button disabled={busy} onClick={()=>dispatch('later')}>转待看</button>}
    {d.status==='completed' && qb.client==='desktop' && qb.configured && <button onClick={()=>dispatch('folder')}>打开目录</button>}
    {href && <a href={href} target="_blank" rel="noreferrer">去 Bangumi <ExternalLink size={12}/></a>}
    <details><summary aria-label="更多操作">更多 <ChevronDown size={14}/></summary><div>
    {item?.canDownload && command!=='copy' && <button onClick={()=>dispatch('copy')}>复制磁力</button>}
    {p.id && c.group!=='archive' && <>{item && !quickLater && <button onClick={()=>dispatch('later')}>转待看</button>}<button onClick={()=>dispatch('archive')}>收起归档</button>
    {!p.paused && <button onClick={()=>dispatch('check')}>重新查找</button>}
    <button onClick={()=>dispatch('edit')}>编辑安排</button>
    {item?.episode>c.seen && !c.batch && command!=='seen' && <button onClick={()=>dispatch('seen')}>已看 E{item.episode}</button>}
    {cloud && <><button onClick={()=>action('collection',r,4)}>搁置</button><button onClick={()=>action('collection',r,5)}>抛弃</button></>}</>}
    {!p.id && <button onClick={()=>dispatch('edit')}>加入计划</button>}{p.id && <button onClick={()=>dispatch('delete')}>删除计划</button>}</div></details></div></article>;
}
