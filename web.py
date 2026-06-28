#!/usr/bin/env python3
"""Day 20 web — orchestrator that routes a request to specialist agents.

Connects to all 12 MCP servers. The chat shows, per request: which AGENT the
orchestrator chose for each step, the MCP tool requests + responses of that step,
the final summary, and DeepSeek token stats. Includes a scheduled-auditor toggle.
Run the 12 servers first (./run_servers.sh), then this web app.
"""

from __future__ import annotations

import os

import json
import queue
import threading

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from auto_refresh import AutoRefresher
from llm_client import LLMClient
from multi_mcp import MultiMCP
from orchestrator import AGENTS, Orchestrator

SERVERS = {n: os.environ.get(f"{n.upper()}_URL", f"http://127.0.0.1:{p}/mcp") for n, p in [
    ("api", 8801), ("clients", 8802), ("access", 8803), ("test", 8804), ("docs", 8805),
    ("users", 8806), ("roles", 8807), ("uaccess", 8808), ("auditor", 8809),
    ("scenario", 8810), ("orgs", 8811), ("auditlog", 8812)]}

app = FastAPI()
_orch: Orchestrator | None = None
_mcp: MultiMCP | None = None
_auditor = None


class ChatRequest(BaseModel):
    message: str


class AutoRequest(BaseModel):
    enabled: bool | None = None
    interval: int | None = None


@app.on_event("startup")
def _startup() -> None:
    global _orch, _mcp, _auditor
    _mcp = MultiMCP(SERVERS)
    print(f"[startup] MCP: {_mcp.status()}", flush=True)
    _orch = Orchestrator(LLMClient(os.environ.get("DEEPSEEK_API_KEY", "")), _mcp,
                         model=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"))
    _auditor = AutoRefresher(_mcp, interval=int(os.environ.get("AUDIT_INTERVAL", "600")), enabled=False)


@app.get("/tools")
def get_tools():
    if _mcp is None:
        return {"connected": [], "errors": {}, "by_server": {}}
    by_server: dict[str, list] = {}
    for t in _mcp.tool_specs:
        by_server.setdefault(t["server"], []).append(t["name"])
    return {"connected": sorted(_mcp.bridges), "errors": _mcp.errors,
            "count": len(_mcp.tool_specs), "by_server": by_server}


@app.get("/agents")
def get_agents():
    return {"agents": [{"id": a, "caps": caps} for a, (caps, _) in AGENTS.items()]}


@app.get("/auto")
def get_auto():
    return _auditor.status() if _auditor else {"enabled": False}


@app.post("/auto")
def set_auto(req: AutoRequest):
    if _auditor is None:
        return JSONResponse(status_code=503, content={"error": "auditor not ready"})
    return _auditor.set(enabled=req.enabled, interval=req.interval)


@app.post("/chat")
def chat(req: ChatRequest):
    if _orch is None:
        return JSONResponse(status_code=503, content={"error": "Оркестратор не готов."})
    text = (req.message or "").strip()
    if not text:
        return JSONResponse(status_code=400, content={"error": "Пустое сообщение."})
    try:
        return _orch.handle(text)
    except Exception as e:  # noqa: BLE001
        return JSONResponse(status_code=502, content={"error": str(e)})


@app.post("/chat_stream")
def chat_stream(req: ChatRequest):
    """Server-Sent Events: stream the orchestration LIVE (router picks, each MCP
    tool call + response, running token usage), so the UI updates in real time."""
    if _orch is None:
        return JSONResponse(status_code=503, content={"error": "Оркестратор не готов."})
    text = (req.message or "").strip()
    if not text:
        return JSONResponse(status_code=400, content={"error": "Пустое сообщение."})

    q: queue.Queue = queue.Queue()
    SENTINEL = object()

    def worker():
        try:
            _orch.handle(text, on_event=lambda ev: q.put(ev))
        except Exception as e:  # noqa: BLE001
            q.put({"type": "error", "error": str(e)})
        finally:
            q.put(SENTINEL)

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        while True:
            ev = q.get()
            if ev is SENTINEL:
                break
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/", response_class=HTMLResponse)
def index():
    return _HTML


_HTML = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>День 20 — оркестрация MCP + агентов</title>
<style>
 body{margin:0;font:15px/1.45 system-ui,Segoe UI,Roboto,sans-serif;background:#0d1117;color:#c9d1d9}
 .wrap{display:grid;grid-template-columns:1fr 320px;gap:14px;max-width:1200px;margin:16px auto;padding:0 14px}
 h1{font-size:18px;margin:0 0 10px}.card{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:12px}
 #log{height:70vh;overflow:auto;display:flex;flex-direction:column;gap:8px}
 .msg{padding:8px 10px;border-radius:8px;max-width:96%}
 .user{align-self:flex-end;background:#1f6feb33;border:1px solid #1f6feb55}
 .bot{align-self:flex-start;background:#21262d;border:1px solid #30363d;white-space:pre-wrap}
 .sys{align-self:center;font-size:12px;color:#8b949e}
 .step{align-self:flex-start;max-width:96%;border-left:3px solid #d2a8ff;padding:4px 8px;background:#1a1330;border-radius:6px}
 .ag{color:#d2a8ff;font-weight:600}.rs{color:#8b949e;font-size:12px}
 details.tool{font-size:12.5px;margin:4px 0;background:#12261a;border:1px solid #2ea04340;border-radius:6px;padding:3px 7px}
 details.tool summary{cursor:pointer;color:#7ee787}.req{color:#79c0ff}
 details.tool pre{margin:5px 0 0;white-space:pre-wrap;background:#0d1117;border-radius:6px;padding:6px;max-height:220px;overflow:auto}
 .row{display:flex;gap:8px;margin-top:10px}
 input{flex:1;background:#0d1117;border:1px solid #30363d;border-radius:8px;color:#c9d1d9;padding:9px}
 button{background:#238636;border:0;color:#fff;border-radius:8px;padding:9px 14px;cursor:pointer}
 .aid{color:#d2a8ff;font-weight:600;margin-top:6px}.cap{color:#8b949e;font-size:12px;margin:1px 0 6px}
 .srv{color:#79c0ff;font-size:12px;margin-top:6px}.err{color:#ff7b72}
 .live{min-height:20px;font-size:13px;color:#ffd479;padding:4px 2px}
 .pending{color:#8b949e}
</style></head><body>
<div class="wrap">
 <div>
  <h1>🪄 Оркестратор MCP + агентов — FinFlow (день 20)</h1>
  <div class="card"><div id="log"></div>
   <div id="live" class="live"></div>
   <div class="row"><input id="msg" placeholder="Напр.: заведи сотрудника с ролью billing-accountant и проверь доступ; или: запусти аудит и отзови доступ у заблокированных" autocomplete="off">
    <button onclick="send()">Отправить</button></div>
   <div class="row" style="font-size:13px;color:#8b949e;align-items:center">
    <label><input type="checkbox" id="autoOn" onchange="toggleAuto()"> Плановый аудитор</label>
    <span id="autoHint"></span>
   </div>
  </div>
 </div>
 <div class="card">
  <h1>🤖 Агенты</h1><div id="agents" class="cap">…</div>
  <h1>🧰 Серверы/тулы</h1><div id="tools" class="cap">…</div>
 </div>
</div>
<script>
const $=id=>document.getElementById(id);
function esc(s){return (s??'').toString().replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function add(role,text,cls){const d=document.createElement('div');d.className='msg '+cls;d.textContent=text;$('log').appendChild(d);$('log').scrollTop=$('log').scrollHeight;}
function addStep(i,s){
 const d=document.createElement('div');d.className='msg step';
 let h='<div><span class="ag">▸ агент: '+esc(s.agent)+'</span> <span class="rs">'+esc(s.reason||'')+'</span></div>';
 (s.tool_calls||[]).forEach(tc=>{h+='<details class="tool"><summary>🔧 '+(tc.ok?'✓':'✗')+' <span class="req">'+esc(tc.name)+'('+esc(JSON.stringify(tc.args))+')</span></summary><pre>'+esc(tc.result||'')+'</pre></details>';});
 d.innerHTML=h;$('log').appendChild(d);$('log').scrollTop=$('log').scrollHeight;
}
function showUsage(u){const t=u.turn||{},s=u.session||{};const d=document.createElement('details');d.className='tool';d.style.background='#1c2333';
 d.innerHTML='<summary>📊 DeepSeek: '+(t.requests||0)+' запрос(ов) · ↑'+(t.prompt||0)+' / ↓'+(t.completion||0)+' = '+(t.total||0)+' ток.</summary>'
 +'<pre>за этот запрос: ↑'+(t.prompt||0)+' ↓'+(t.completion||0)+' = '+(t.total||0)+' ('+(t.requests||0)+' вызовов)\\nза сессию: ↑'+(s.prompt||0)+' ↓'+(s.completion||0)+' = '+(s.total||0)+' ('+(s.requests||0)+')</pre>';
 $('log').appendChild(d);$('log').scrollTop=$('log').scrollHeight;}
async function loadAgents(){const d=await(await fetch('/agents')).json();const b=$('agents');b.innerHTML='';
 d.agents.forEach(a=>{const n=document.createElement('div');n.className='aid';n.textContent=a.id;const c=document.createElement('div');c.className='cap';c.textContent=a.caps;b.appendChild(n);b.appendChild(c);});}
async function loadTools(){const d=await(await fetch('/tools')).json();const b=$('tools');
 b.innerHTML='подключено: '+(d.connected||[]).length+' серверов · тулов: '+(d.count||0);
 for(const s of Object.keys(d.by_server||{})){const h=document.createElement('div');h.className='srv';h.textContent=s+': '+d.by_server[s].length;b.appendChild(h);}}
async function loadAuto(){const d=await(await fetch('/auto')).json();$('autoOn').checked=!!d.enabled;
 let h=d.enabled?('ВКЛ, каждые '+Math.round((d.interval||600)/60)+' мин'):'ВЫКЛ';
 if(d.last)h+=' · '+(d.last.at||'').slice(11,19)+': '+d.last.users+' польз., проблем '+d.last.with_issues;
 $('autoHint').textContent=h;}
async function toggleAuto(){await fetch('/auto',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:$('autoOn').checked})});loadAuto();}
let TOKP=0,TOKC=0,curStep=null;
function liveSet(note){$('live').textContent='⏳ '+note+'  ·  токенов: ↑'+TOKP+' / ↓'+TOKC+' = '+(TOKP+TOKC);}
function newStep(agent,reason){const d=document.createElement('div');d.className='msg step';
 d.innerHTML='<div><span class="ag">▸ агент: '+esc(agent)+'</span> <span class="rs">'+esc(reason||'')+'</span></div>';
 $('log').appendChild(d);$('log').scrollTop=$('log').scrollHeight;return d;}
function addToolBlock(parent,tc){const x=document.createElement('details');x.className='tool';
 x.innerHTML='<summary>🔧 '+(tc.ok?'✓':'✗')+' <span class="req">'+esc(tc.name)+'('+esc(JSON.stringify(tc.args))+')</span></summary><pre>'+esc(tc.result||'')+'</pre>';
 (parent||$('log')).appendChild(x);$('log').scrollTop=$('log').scrollHeight;}
function handleEvent(ev){
 if(ev.type==='llm'){TOKP+=ev.prompt||0;TOKC+=ev.completion||0;liveSet(curStep?('агент работает'):'оркестратор думает');}
 else if(ev.type==='router'){liveSet('🧭 оркестратор выбирает агента…');}
 else if(ev.type==='route'){curStep=newStep(ev.agent,ev.reason);liveSet('▸ '+ev.note);}
 else if(ev.type==='tool_start'){liveSet('🔧 '+ev.agent+' → '+ev.name+'(…)');}
 else if(ev.type==='tool'){addToolBlock(curStep,ev);liveSet('🔧 '+ev.agent+' ✓ '+ev.name);}
 else if(ev.type==='step'){liveSet('✓ агент «'+ev.agent+'» завершил шаг');}
 else if(ev.type==='summary_start'){curStep=null;liveSet('📝 формирую итог…');}
 else if(ev.type==='router_done'){liveSet('✓ '+(ev.note||'готово'));}
 else if(ev.type==='final'){add('оркестратор',ev.final,'bot');const u=ev.usage;if(u)showUsage(u);}
 else if(ev.type==='error'){add('система','Ошибка: '+ev.error,'sys');}
}
async function send(){const t=$('msg').value.trim();if(!t)return;$('msg').value='';add('вы',t,'user');
 TOKP=0;TOKC=0;curStep=null;liveSet('запуск…');
 try{
  const r=await fetch('/chat_stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:t})});
  if(!r.ok){const d=await r.json().catch(()=>({}));add('система','Ошибка: '+(d.error||r.status),'sys');$('live').textContent='';return;}
  const reader=r.body.getReader();const dec=new TextDecoder();let buf='';
  while(true){const {done,value}=await reader.read();if(done)break;
   buf+=dec.decode(value,{stream:true});const parts=buf.split('\\n\\n');buf=parts.pop();
   for(const p of parts){const line=p.trim();if(!line.startsWith('data:'))continue;
    try{handleEvent(JSON.parse(line.slice(5).trim()));}catch(e){}}}
  $('live').textContent='';
 }catch(e){add('система','Сбой сети: '+e,'sys');$('live').textContent='';}}
$('msg').addEventListener('keydown',e=>{if(e.key==='Enter')send();});
loadAgents();loadTools();loadAuto();setInterval(loadAuto,20000);
add('система','Опишите задачу — оркестратор сам выберет агентов и проведёт длинный флоу через MCP-серверы.','sys');
</script></body></html>"""
