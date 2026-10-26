"""Offline interactive presentation of the source audit; no CDN or web server."""
from __future__ import annotations

import json
from pathlib import Path


def write_html_report(payload: dict, destination: Path):
    # Prevent paths, docs or model responses from terminating the data script.
    data = json.dumps(payload, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    destination.write_text(_TEMPLATE.replace('__AUDIT_DATA__', data), encoding='utf-8')


_TEMPLATE = r'''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>项目掌控 · 实际代码地图</title>
<style>
:root{color-scheme:dark;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;background:#101722;color:#dbe5f3}
*{box-sizing:border-box}body{margin:0}header{padding:22px 28px;background:#162132;border-bottom:1px solid #31435d}
h1{font-size:23px;margin:0 0 6px}p{margin:6px 0}.muted{color:#9aabc3}.stats{display:flex;gap:12px;flex-wrap:wrap;margin-top:16px}.stat{padding:10px 16px;background:#203049;border-radius:10px}strong{color:#94e2c2}
nav{display:flex;gap:10px;align-items:center;padding:15px 28px;flex-wrap:wrap}button,input{font:inherit;color:inherit;background:#1c2b40;border:1px solid #435673;padding:8px 13px;border-radius:8px}button{cursor:pointer}button.active{border-color:#8bc7f7;background:#294568}input{min-width:260px;flex:1}
main{display:grid;grid-template-columns:minmax(450px,1.5fr) minmax(340px,1fr);gap:16px;padding:0 28px 25px}.panel{background:#162132;border:1px solid #31435d;border-radius:12px;overflow:hidden}.panel-title{padding:12px 16px;border-bottom:1px solid #31435d;font-weight:600}.graph{height:650px;overflow:auto}svg{font:14px system-ui,"Microsoft YaHei",sans-serif}svg text{fill:#e1eaf7}svg .node{cursor:pointer}svg .node:hover rect{fill:#385478}.detail{height:650px;overflow:auto;padding:16px}h2{font-size:18px;overflow-wrap:anywhere}h3{font-size:15px;color:#a6d7ff;margin:22px 0 7px}.item{padding:9px 12px;margin:8px 0;background:#203049;border-radius:8px;overflow-wrap:anywhere}code{font:12px/1.6 ui-monospace,Consolas,monospace;white-space:pre-wrap;color:#b9e8d6}.badge{font-size:12px;color:#ffc988}.small{font-size:12px}.links button{font-size:12px;text-align:left;margin:3px;padding:5px 8px;overflow-wrap:anywhere;max-width:100%}.list{padding:16px}.limit{padding:12px 28px;border-top:1px solid #31435d;color:#aebbd0;font-size:13px}
@media(max-width:900px){main{grid-template-columns:1fr;padding:0 12px 12px}header,nav{padding:16px}input{min-width:160px}.detail{height:500px}}
</style>
<header><h1>项目掌控 · 实际代码地图</h1><div id="root" class="muted"></div><p>先看流程与目录，再展开到每个脚本。所有结论保留来源，重复项供核对。</p><div class="stats" id="stats"></div></header>
<nav><button data-mode="flow" class="active">① 主流程 / 目录用途</button><button data-mode="files">② 每个文件 / 依赖</button><button data-mode="duplicates">重复与冗余候选</button><input id="search" aria-label="筛选文件路径" placeholder="筛选路径，例如 parser、tests、server"></nav>
<main><section class="panel"><div class="panel-title" id="map-title"></div><div class="graph" id="graph"></div></section><section class="panel"><div class="panel-title">职责 · 原理 · 边界 · 代码证据</div><div class="detail" id="detail"></div></section></main>
<div class="limit" id="limits"></div><script type="application/json" id="data">__AUDIT_DATA__</script>
<script>
'use strict';
const a=JSON.parse(document.getElementById('data').textContent), sem=a.semantic||{}, byPath=new Map(a.files.map(f=>[f.path,f]));
const review=new Map((sem.file_reviews||[]).map(r=>[r.path,r])), dupPaths=new Set(a.duplicates.flatMap(d=>d.members.map(m=>m.path)));
let mode='flow', selected=null;
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
const box=(parent,title,text)=>{parent.append(el('h3',title));if(text)parent.append(el('div',text,'item'));};
const parentOf=p=>p.includes('/')?p.substring(0,p.lastIndexOf('/')):'.';
document.getElementById('root').textContent=a.root;
const c=a.coverage, stat=document.getElementById('stats');
for(const [label,value] of [['文件台账',c.inventoried_files],['全文读取',c.read+'/'+c.eligible],['源码解析',c.python_parsed+' AST / '+c.lexical_sources+' 线索'],['静态重复候选',a.duplicates.length+' 组'],['AI 逐段引用核验',sem.validated===undefined?'未开启':sem.validated+'/'+sem.total],['AI 脚本比较',sem.reviewed_files===undefined?'未开启':sem.reviewed_files+'/'+sem.review_total],['脚本组合摘要比较',sem.compared_pairs===undefined?'未开启':sem.compared_pairs+'/'+sem.script_pairs]]){const d=el('div',undefined,'stat');d.append(el('div',label,'small muted'),el('strong',String(value)));stat.append(d);}
document.getElementById('limits').textContent=`读取缺口 ${c.gaps}；未展开目录 ${c.excluded_directories}（内部文件数未知）。静态依赖不是运行时序；不同语言的线索精度不同。AI 引用核验不能证明理解正确，未检出不代表没有语义重复。`+(sem.comparison_status?' AI 比较范围：'+sem.comparison_status:'');
function pathButton(path,parent){const b=el('button',path);b.onclick=()=>showFile(path);parent.append(b);}
function showDirectory(folder){selected=folder;const d=document.getElementById('detail');d.replaceChildren(el('h2',folder+'/'));
const files=a.files.filter(f=>f.kind!=='directory'&&parentOf(f.path)===folder), readme=files.find(f=>/readme\.md$/i.test(f.path));
box(d,'存放内容',`${files.length} 个直属文件；源码 ${files.filter(f=>f.kind==='source').length}。`+(readme?' '+readme.purpose:''));
for(const f of files){const r=review.get(f.path);const n=el('div',undefined,'item');const link=el('div',undefined,'links');pathButton(f.path,link);n.append(link,el('p',(r&&r.role)||f.purpose||f.reason));if(r)n.append(el('p','流程：'+r.flow),el('p','运行/上线：'+r.deployment,'muted'));d.append(n);}
}
function showFile(path){selected=path;const f=byPath.get(path);if(!f)return;const r=review.get(path), d=document.getElementById('detail');d.replaceChildren(el('h2',path),el('div',`${f.kind} · ${f.status} · ${f.engine||'未解析'} · ${f.lines} 行`,'muted'));
box(d,'实现什么',(r&&r.role)||f.purpose||f.reason);if(r){box(d,'主要流程',r.flow);box(d,'入口 / 上线位置',r.deployment);box(d,'能力边界',r.boundary);}else box(d,'入口线索',f.entries.length?'Python __main__：'+f.entries.map(l=>'L'+l).join(', '):'未发现 __main__；其他语言/外部入口需要核对。');
const outgoing=a.dependencies.filter(e=>e.from===path), incoming=a.dependencies.filter(e=>e.to===path);
for(const [title,edges,key] of [['依赖 →',outgoing,'to'],['被引用 ←',incoming,'from']]){box(d,title);const n=el('div',undefined,'links');for(const e of edges){pathButton(e[key],n);n.append(el('span',' L'+e.line+' ','small muted'));}d.append(n);}
box(d,'每个定义 / 脚本内部职责');for(const s of f.symbols)d.append(el('div',`${s.name} · L${s.line}-${s.end}\n${s.purpose||s.kind}`,'item'));
box(d,'可解析调用');for(const e of a.call_edges.filter(e=>e.from===path))d.append(el('div',`${e.owner} → ${e.to}::${e.symbol} · L${e.line}`,'item small'));
for(const s of (sem.results||[]).filter(s=>s.path===path)){box(d,`AI 代码段 L${s.start}-${s.end}`,s.purpose);d.append(el('p','原理 / 选型：'+s.principle),el('p','边界：'+s.boundary,'muted'));for(const q of s.citations)d.append(el('div',undefined,'item')).append(el('code','L'+q.line+' '+q.quote));}
box(d,'能力边界的静态线索');for(const b of f.boundaries)d.append(el('div',`L${b.line} ${b.call}：${b.note}`,'item small'));
const groups=a.duplicates.filter(g=>g.members.some(m=>m.path===path));box(d,'重复候选',groups.length+' 组；需要比较使用入口再决定是否合并。');for(const g of groups)appendGroup(d,g);
if(f.reason)box(d,'覆盖率说明',f.reason);
}
function appendGroup(parent,g){const n=el('div',undefined,'item');n.append(el('strong',g.kind+' · '+(g.relationship||g.confidence)),el('p',g.reason));for(const m of g.members){const row=el('div',undefined,'links');pathButton(m.path,row);row.append(el('span',` ${m.symbol||''} L${m.line}-${m.end||m.line}`,'small'));n.append(row);if(m.quote)n.append(el('code',m.quote));}parent.append(n);}
const ns='http://www.w3.org/2000/svg', svgEl=(tag,attrs={})=>{const n=document.createElementNS(ns,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);return n;};
function draw(){const graph=document.getElementById('graph'), query=document.getElementById('search').value.toLowerCase();graph.replaceChildren();document.getElementById('map-title').textContent=mode==='flow'?'图 1 · 目录用途与真实入口依赖':mode==='files'?'图 2 · 完整文件分布与 import 关系':'重复与冗余 · 可核对的候选';
if(mode==='duplicates'){const list=el('div',undefined,'list');list.append(el('p',`静态候选 ${a.duplicates.length} 组；AI 功能重叠候选 ${(sem.feature_overlaps||[]).filter(g=>g.relationship==='duplicate_candidate').length} 个文件组。`));list.append(el('p','重复候选不是可删除结论。不同入口、平台适配或测试可能需要保留。','muted'));for(const g of [...a.duplicates,...(sem.feature_overlaps||[])])if(!query||g.members.some(m=>m.path.toLowerCase().includes(query)))appendGroup(list,g);list.append(el('h3','无已解析调用的顶层函数（可能是外部 API）'));for(const u of a.unreferenced_candidates){const n=el('div',undefined,'links');pathButton(u.path,n);n.append(el('span',` :: ${u.symbol} L${u.line}`));list.append(n);}graph.append(list);return;}
const files=a.files.filter(f=>f.kind!=='directory'&&(!query||f.path.toLowerCase().includes(query))), groups=new Map();for(const f of files){const folder=parentOf(f.path);if(!groups.has(folder))groups.set(folder,[]);groups.get(folder).push(f);}
const svg=svgEl('svg',{width:910,height:Math.max(620,files.length*(mode==='files'?48:28)+groups.size*85)});graph.append(svg);const nodes=new Map();
function node(key,label,x,y,w=390,warn=false,click=null){const group=svgEl('g',{class:'node'});group.append(svgEl('rect',{x,y,width:w,height:34,rx:7,fill:'#243955',stroke:warn?'#e7b479':'#59779e'}));const title=svgEl('title');title.textContent=label;group.append(title);const t=svgEl('text',{x:x+10,y:y+22});let short='',used=0;for(const ch of label){used+=ch.codePointAt(0)>255?2:1;if(used>(w-30)/7.3){short+='…';break;}short+=ch;}t.textContent=short;group.append(t);group.onclick=click||(()=>showFile(key));svg.append(group);nodes.set(key,{x,y,w});}
function edge(from,to,color='#526f95',dash=false){const p=nodes.get(from),q=nodes.get(to);if(!p||!q)return;const line=svgEl('path',{d:`M ${p.x+p.w} ${p.y+17} C ${p.x+p.w+40} ${p.y+17}, ${q.x-40} ${q.y+17}, ${q.x} ${q.y+17}`,fill:'none',stroke:color,'stroke-width':1.3});if(dash)line.setAttribute('stroke-dasharray','4 4');svg.insertBefore(line,svg.firstChild);}
node('@root','项目根目录',15,20,130,false,()=>showDirectory('.'));let y=75;
for(const[folder,members]of groups){const folderKey='@'+folder;node(folderKey,folder+' / '+members.length+' 文件',175,y,300,false,()=>showDirectory(folder));edge('@root',folderKey);const chosen=mode==='files'?members:members.filter(f=>f.kind==='source'&&!/(^|\/)tests?\//.test(f.path));for(const f of chosen){const r=review.get(f.path), name=f.path.slice(f.path.lastIndexOf('/')+1);const label=mode==='files'?name+' ['+f.status+']':name+' · '+((r&&r.role)||f.purpose||'源码').slice(0,32);node(f.path,label,515,y,365,dupPaths.has(f.path));edge(folderKey,f.path);y+=48;}y+=65;}
for(const e of a.dependencies)edge(e.from,e.to,'#559fcb',true);
svg.setAttribute('height',Math.max(620,y));if(!selected&&groups.size)showDirectory(groups.keys().next().value);
}
for(const button of document.querySelectorAll('button[data-mode]'))button.onclick=()=>{mode=button.dataset.mode;for(const b of document.querySelectorAll('button[data-mode]'))b.classList.toggle('active',b===button);draw();};
document.getElementById('search').oninput=draw;draw();
</script></html>'''
