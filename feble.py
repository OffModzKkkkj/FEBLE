#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║  WonderEvolution v2.0 — Centro de Comando Pessoal               ║
║                                                                  ║
║  • Agentes IA com personalidade única                           ║
║  • Chat streaming via Groq (multi-chave com rotação)            ║
║  • Painel Multi-Agente: vários agentes respondem juntos         ║
║  • Comparar: mesma pergunta, respostas diferentes               ║
║  • Insights: perfil psicológico + logs salvos automaticamente   ║
║  • Auto-gerar agentes com IA                                    ║
║  • Genesis: analisa arquivos e gera projetos                    ║
║  • Exportar conversas como Markdown ou JSON                     ║
║  • Metas pessoais com progresso                                 ║
║  • Salva logs em /storage/emulated/0/WonderEvolution (Android)  ║
║                                                                  ║
║  Uso:  python wonder.py                                          ║
║        python wonder.py --port 9090                             ║
╚══════════════════════════════════════════════════════════════════╝
"""

import os, sys, json, time, re, threading, argparse, traceback
from datetime import datetime
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from io import BytesIO

# ── CONFIG ──────────────────────────────────────────────────────────
BASE_DIR  = Path(__file__).parent.resolve()
DATA_DIR  = BASE_DIR / "storage"
AGENTS_F  = DATA_DIR / "agents.json"
KEYS_F    = DATA_DIR / "keys.json"
CHATS_F   = DATA_DIR / "chats.json"
GOALS_F   = DATA_DIR / "goals.json"
GENESIS_F = DATA_DIR / "genesis.json"
PANELS_F  = DATA_DIR / "panels.json"
INSIGHTS_F= DATA_DIR / "insights.json"

# Android storage detection
_android = Path("/storage/emulated/0")
if _android.exists():
    EXPORT_BASE = _android / "WonderEvolution"
else:
    EXPORT_BASE = BASE_DIR / "exports"

INSIGHTS_LOG_DIR = EXPORT_BASE / "insights"
CHATS_EXPORT_DIR = EXPORT_BASE / "chats"

for d in [DATA_DIR, BASE_DIR/"projects", BASE_DIR/"genesis",
          INSIGHTS_LOG_DIR, CHATS_EXPORT_DIR]:
    try: d.mkdir(parents=True, exist_ok=True)
    except: pass

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL    = "llama-3.3-70b-versatile"

# ── STORAGE ─────────────────────────────────────────────────────────
def load(path, default):
    try:
        if Path(path).exists():
            return json.loads(Path(path).read_text("utf-8"))
    except: pass
    return default

def save(path, data):
    Path(path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str), "utf-8")

def new_id(items):
    return max((i.get("id", 0) for i in items), default=0) + 1

# ── GROQ ────────────────────────────────────────────────────────────
def get_active_key():
    keys = load(KEYS_F, [])
    active = [k for k in keys if k.get("active", True)]
    if not active: return None
    return min(active, key=lambda k: k.get("usage_count", 0))

def call_groq(api_key, messages, max_tokens=1024, temperature=0.7,
              json_mode=False):
    import urllib.request
    body = {"model": MODEL, "messages": messages,
            "max_tokens": max_tokens, "temperature": temperature}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        GROQ_URL,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode())
    return data["choices"][0]["message"]["content"]

def increment_key(key_id, count=1):
    keys = load(KEYS_F, [])
    for k in keys:
        if k["id"] == key_id:
            k["usage_count"] = k.get("usage_count", 0) + count
            k["last_used_at"] = datetime.now().isoformat()
    save(KEYS_F, keys)

# ── DEFAULTS ────────────────────────────────────────────────────────
DEFAULT_AGENTS = [
    {"id":1,"name":"Lúcio Silvério","type":"escritor",
     "mission":"Iluminar a compreensão dos padrões de pensamento e emoções.",
     "personality":"Refletido, introspectivo e empático.",
     "limitations":"Evita julgamentos. Incentiva introspecção.",
     "runs":0,"active":True,"created_at":datetime.now().isoformat()},
    {"id":2,"name":"Mentor de Crescimento","type":"coach",
     "mission":"Guiar no desenvolvimento de hábitos para objetivos de vida.",
     "personality":"Direto, motivador e prático. Foca em ação.",
     "limitations":None,"runs":0,"active":True,
     "created_at":datetime.now().isoformat()},
    {"id":3,"name":"Prof. Medicina","type":"educador",
     "mission":"Apoiar estudos para o ENEM com foco em biologia.",
     "personality":"Paciente, didático e preciso. Usa analogias simples.",
     "limitations":"Complementa o estudo, não substitui material oficial.",
     "runs":0,"active":True,"created_at":datetime.now().isoformat()},
]

DEFAULT_GOALS = [
    {"id":1,"title":"Passar no ENEM em Medicina","description":"Estudar diariamente",
     "progress":15,"completed":False,"category":"Educação",
     "created_at":datetime.now().isoformat()},
    {"id":2,"title":"Criar renda com projetos","description":"Desenvolver e lançar algo",
     "progress":20,"completed":False,"category":"Finanças",
     "created_at":datetime.now().isoformat()},
]

def init_data():
    if not AGENTS_F.exists(): save(AGENTS_F, DEFAULT_AGENTS)
    if not GOALS_F.exists():  save(GOALS_F, DEFAULT_GOALS)
    if not PANELS_F.exists(): save(PANELS_F, [])
    if not INSIGHTS_F.exists(): save(INSIGHTS_F, [])

# ── GENESIS PARSER ───────────────────────────────────────────────────
def parse_genesis_files(raw):
    files = []
    for m in re.finditer(r'<file name="([^"]+)">([\s\S]*?)</file>',raw,re.I):
        files.append({"filename":m.group(1).strip(),"content":m.group(2).strip()})
    if not files:
        for m in re.finditer(r'\*\*([^\*]+\.\w+)\*\*[\s\S]*?```[\w.-]*\n([\s\S]*?)```',raw):
            files.append({"filename":m.group(1).strip(),"content":m.group(2).strip()})
    if not files:
        files.append({"filename":"output.md","content":raw})
    return files[:20]

# ════════════════════════════════════════════════════════════════════
# HTML PAGE
# ════════════════════════════════════════════════════════════════════
HTML_PAGE = r"""<!DOCTYPE html>
<html lang="pt" class="dark">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"/>
<title>WonderEvolution</title>
<style>
:root{--bg:#0a0e1a;--surface:#111827;--card:#1a2235;--border:#1e2d45;--primary:#7c3aed;--pg:rgba(124,58,237,.35);--secondary:#06b6d4;--text:#e8eaf0;--muted:#8899bb;--ok:#10b981;--danger:#ef4444;--amber:#f59e0b}
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}
html,body{height:100%;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,'SF Pro Display',system-ui,sans-serif;font-size:15px}
#app{display:flex;flex-direction:column;height:100dvh}
.bottom-nav{position:fixed;bottom:0;left:0;right:0;z-index:100;background:rgba(10,14,26,.94);backdrop-filter:blur(20px);border-top:1px solid var(--border);display:flex;overflow-x:auto;-webkit-overflow-scrolling:touch;padding-bottom:env(safe-area-inset-bottom);scrollbar-width:none}
.bottom-nav::-webkit-scrollbar{display:none}
.nav-tab{flex-shrink:0;min-width:60px;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:8px 10px;gap:3px;font-size:10px;color:var(--muted);border:none;background:none;cursor:pointer;transition:color .2s;position:relative}
.nav-tab.active{color:var(--primary)}
.nav-tab.active::before{content:'';position:absolute;top:0;left:50%;transform:translateX(-50%);width:28px;height:3px;background:var(--primary);border-radius:0 0 4px 4px;box-shadow:0 0 8px var(--pg)}
.nav-tab svg{width:21px;height:21px;stroke-width:1.8}
.page{display:none;flex:1;overflow-y:auto;padding:16px 16px 90px;animation:fi .2s ease}
.page.active{display:block}
@keyframes fi{from{opacity:0;transform:translateY(5px)}to{opacity:1;transform:none}}
.page-title{font-size:26px;font-weight:700;letter-spacing:-.5px;margin-bottom:4px}
.page-sub{color:var(--muted);font-size:13px;margin-bottom:20px}
.card{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:16px;margin-bottom:12px}
.card-title{font-weight:600;font-size:15px;margin-bottom:4px}
.card-sub{color:var(--muted);font-size:12px}
.stat-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:20px}
.stat-card{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:16px;text-align:center}
.stat-num{font-size:32px;font-weight:700;color:var(--primary);line-height:1;margin:8px 0 4px}
.stat-label{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.8px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:10px 18px;border-radius:12px;font-size:14px;font-weight:600;border:none;cursor:pointer;transition:all .15s}
.btn-primary{background:var(--primary);color:#fff;box-shadow:0 0 18px var(--pg)}
.btn-primary:active{transform:scale(.97)}
.btn-danger{background:rgba(239,68,68,.15);color:var(--danger);border:1px solid rgba(239,68,68,.3)}
.btn-ghost{background:rgba(255,255,255,.06);color:var(--text);border:1px solid var(--border)}
.btn-success{background:rgba(16,185,129,.15);color:var(--ok);border:1px solid rgba(16,185,129,.3)}
.btn-full{width:100%;padding:14px}
.input{width:100%;background:rgba(255,255,255,.05);border:1px solid var(--border);border-radius:12px;padding:12px 14px;color:var(--text);font-size:15px;outline:none;transition:border-color .2s}
.input:focus{border-color:var(--primary);box-shadow:0 0 0 3px rgba(124,58,237,.15)}
textarea.input{resize:none;min-height:100px;font-family:inherit;line-height:1.5}
label{font-size:13px;color:var(--muted);display:block;margin-bottom:6px;margin-top:14px}
.badge{display:inline-flex;align-items:center;padding:3px 8px;border-radius:20px;font-size:11px;font-weight:600}
.badge-purple{background:rgba(124,58,237,.2);color:#a78bfa}
.badge-cyan{background:rgba(6,182,212,.15);color:#67e8f9}
.badge-green{background:rgba(16,185,129,.15);color:#6ee7b7}
.badge-red{background:rgba(239,68,68,.15);color:#fca5a5}
.badge-amber{background:rgba(245,158,11,.15);color:#fcd34d}
.progress-bar{height:6px;background:rgba(255,255,255,.08);border-radius:3px;overflow:hidden;margin-top:8px}
.progress-fill{height:100%;background:linear-gradient(90deg,var(--primary),var(--secondary));border-radius:3px;transition:width .4s}
/* Chat */
#chat-area{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:10px}
.msg-user{align-self:flex-end;background:var(--primary);color:#fff;padding:10px 14px;border-radius:18px 18px 4px 18px;max-width:80%;font-size:14px;line-height:1.5;word-break:break-word;white-space:pre-wrap}
.msg-ai{align-self:flex-start;background:var(--card);border:1px solid var(--border);padding:10px 14px;border-radius:18px 18px 18px 4px;max-width:85%;font-size:14px;line-height:1.5;word-break:break-word;white-space:pre-wrap}
.typing{display:flex;gap:4px;padding:12px 14px;background:var(--card);border-radius:18px;width:60px;align-self:flex-start}
.typing span{width:6px;height:6px;background:var(--muted);border-radius:50%;animation:bounce .9s infinite}
.typing span:nth-child(2){animation-delay:.15s}
.typing span:nth-child(3){animation-delay:.3s}
@keyframes bounce{0%,100%{transform:translateY(0)}50%{transform:translateY(-5px)}}
@keyframes spin{to{transform:rotate(360deg)}}
.chat-page{display:none;flex-direction:column;height:100dvh;position:fixed;inset:0;z-index:200;background:var(--bg)}
.chat-page.open{display:flex}
.chat-header{display:flex;align-items:center;gap:10px;padding:12px 16px;background:rgba(10,14,26,.9);backdrop-filter:blur(20px);border-bottom:1px solid var(--border)}
.chat-input-area{padding:10px 12px;padding-bottom:calc(10px + env(safe-area-inset-bottom));background:rgba(10,14,26,.85);backdrop-filter:blur(20px);border-top:1px solid var(--border);display:flex;gap:8px}
.chat-input{flex:1;background:rgba(255,255,255,.07);border:1px solid var(--border);border-radius:22px;padding:10px 16px;color:var(--text);font-size:15px;outline:none}
.chat-input:focus{border-color:var(--primary)}
.send-btn{width:42px;height:42px;border-radius:50%;background:var(--primary);border:none;color:#fff;cursor:pointer;display:flex;align-items:center;justify-content:center;box-shadow:0 0 12px var(--pg);flex-shrink:0}
/* Panel */
.panel-msg{padding:10px 14px;border-radius:14px;margin-bottom:8px;font-size:14px;line-height:1.5;white-space:pre-wrap;word-break:break-word}
.panel-msg-user{background:var(--primary);color:#fff;align-self:flex-end;border-radius:18px 18px 4px 18px;max-width:80%}
.agent-chip{display:inline-flex;align-items:center;padding:6px 12px;border-radius:20px;font-size:12px;font-weight:600;border:1px solid;cursor:pointer;margin:3px;transition:all .15s}
/* Insights */
.insight-card{background:linear-gradient(135deg,rgba(124,58,237,.12),rgba(6,182,212,.05));border:1px solid rgba(124,58,237,.25);border-radius:18px;padding:20px;margin-bottom:12px}
.archetype{font-size:22px;font-weight:800;color:#e9d5ff;margin:8px 0}
.resembles-item{display:flex;flex-direction:column;gap:3px;background:rgba(255,255,255,.04);border-radius:10px;padding:10px;margin-bottom:8px}
.resembles-name{font-weight:700;color:var(--secondary);font-size:14px}
.resembles-reason{color:var(--muted);font-size:12px}
.pattern-item{display:flex;gap:8px;font-size:13px;color:var(--muted);padding:6px 0;border-bottom:1px solid rgba(255,255,255,.04)}
.strength-badge{display:inline-block;padding:4px 10px;border-radius:20px;background:rgba(16,185,129,.12);border:1px solid rgba(16,185,129,.25);color:#6ee7b7;font-size:12px;margin:3px}
.growth-badge{display:inline-block;padding:4px 10px;border-radius:20px;background:rgba(245,158,11,.1);border:1px solid rgba(245,158,11,.25);color:#fcd34d;font-size:12px;margin:3px}
.section-label{font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:var(--muted);margin-top:14px;margin-bottom:6px}
/* File card */
.file-card{background:rgba(255,255,255,.04);border:1px solid var(--border);border-radius:12px;padding:12px;margin-bottom:8px}
.file-name{font-weight:600;font-size:13px;margin-bottom:4px;font-family:monospace;color:var(--secondary)}
.file-preview{font-family:monospace;font-size:11px;color:var(--muted);line-height:1.4;max-height:60px;overflow:hidden}
/* Modal */
.modal-bg{display:none;position:fixed;inset:0;z-index:300;background:rgba(0,0,0,.7);backdrop-filter:blur(4px);align-items:flex-end}
.modal-bg.open{display:flex}
.modal{background:var(--surface);border:1px solid var(--border);border-radius:20px 20px 0 0;padding:20px 20px calc(20px + env(safe-area-inset-bottom));width:100%;max-height:90dvh;overflow-y:auto;animation:slideUp .25s ease}
@keyframes slideUp{from{transform:translateY(100%)}to{transform:none}}
.modal-title{font-size:18px;font-weight:700;margin-bottom:16px}
/* Toast */
#toast{position:fixed;top:20px;left:50%;transform:translateX(-50%);background:var(--card);border:1px solid var(--border);border-radius:12px;padding:10px 18px;font-size:13px;z-index:999;opacity:0;transition:opacity .2s;pointer-events:none;white-space:nowrap}
#toast.show{opacity:1}
.tabs{display:flex;gap:8px;margin-bottom:16px}
.tab-btn{flex:1;padding:10px;border-radius:12px;font-size:13px;font-weight:600;border:none;cursor:pointer;background:rgba(255,255,255,.05);color:var(--muted);transition:all .15s}
.tab-btn.active{background:var(--primary);color:#fff;box-shadow:0 0 12px var(--pg)}
</style>
</head>
<body>
<div id="app">

<!-- HOME -->
<div id="page-home" class="page active">
  <div class="page-title">Command Center</div>
  <div class="page-sub" id="home-sub">Sistema operacional.</div>
  <div class="stat-grid">
    <div class="stat-card"><div class="stat-num" id="stat-agents">-</div><div class="stat-label">Agentes</div></div>
    <div class="stat-card"><div class="stat-num" id="stat-chats">-</div><div class="stat-label">Conversas</div></div>
    <div class="stat-card"><div class="stat-num" id="stat-goals">-</div><div class="stat-label">Metas</div></div>
    <div class="stat-card"><div class="stat-num" id="stat-keys">-</div><div class="stat-label">Chaves</div></div>
  </div>
  <div style="font-weight:600;margin-bottom:12px;color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.8px">Conversas Recentes</div>
  <div id="recent-chats"></div>
</div>

<!-- AGENTS -->
<div id="page-agents" class="page">
  <div class="page-title">Agentes</div>
  <div class="page-sub">Seus assistentes de IA</div>
  <div style="display:flex;gap:8px;margin-bottom:16px">
    <button class="btn btn-primary" style="flex:1" onclick="openModal('modal-new-agent')">+ Novo Agente</button>
    <button class="btn btn-ghost" onclick="openModal('modal-gen-agent')" title="Gerar com IA" style="padding:10px 14px">&#10024; Gerar com IA</button>
  </div>
  <div id="agents-list"></div>
</div>

<!-- CHATS -->
<div id="page-chats" class="page">
  <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:4px">
    <div class="page-title">Conversas</div>
    <div style="display:flex;gap:6px;margin-top:4px">
      <button class="btn btn-ghost" onclick="exportAllMd()" style="padding:7px 10px;font-size:12px">MD</button>
      <button class="btn btn-ghost" onclick="exportAllJson()" style="padding:7px 10px;font-size:12px">JSON</button>
    </div>
  </div>
  <div class="page-sub">Histórico de diálogos</div>
  <div id="chats-list"></div>
</div>

<!-- PANEL -->
<div id="page-panel" class="page">
  <div class="page-title">Painel Multi-Agente</div>
  <div class="page-sub">Vários agentes, uma conversa.</div>
  <div class="tabs">
    <button class="tab-btn active" onclick="switchPanelTab('multi')" id="ptab-multi">Multi-Agente</button>
    <button class="tab-btn" onclick="switchPanelTab('compare')" id="ptab-compare">Comparar</button>
  </div>
  <div id="panel-multi">
    <button class="btn btn-primary btn-full" style="margin-bottom:16px" onclick="openModal('modal-new-panel')">+ Novo Painel</button>
    <div id="panel-list"></div>
  </div>
  <div id="panel-compare" style="display:none">
    <label>Prompt</label>
    <textarea class="input" id="cmp-prompt" placeholder="Uma pergunta para todos os agentes responderem..." style="min-height:90px"></textarea>
    <label>Agentes</label>
    <div id="cmp-agents" style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:12px"></div>
    <button class="btn btn-primary btn-full" onclick="runCompare()" id="cmp-btn">Comparar Respostas</button>
    <div id="cmp-loading" style="display:none;text-align:center;padding:30px">
      <div style="width:40px;height:40px;border:3px solid var(--border);border-top-color:var(--primary);border-radius:50%;animation:spin 1s linear infinite;margin:0 auto 12px"></div>
      <div style="color:var(--muted);font-size:13px">Consultando agentes...</div>
    </div>
    <div id="cmp-results" style="margin-top:16px"></div>
  </div>
</div>

<!-- INSIGHTS -->
<div id="page-insights" class="page">
  <div class="page-title">Insights</div>
  <div class="page-sub">Quem você é. Com quem se parece.</div>
  <button class="btn btn-primary btn-full" id="insights-btn" onclick="generateInsight()" style="margin-bottom:16px;padding:16px;font-size:15px">
    &#x1F9E0; Gerar Nova Análise
  </button>
  <div id="insights-loading" style="display:none;text-align:center;padding:40px">
    <div style="width:50px;height:50px;border:3px solid var(--border);border-top-color:var(--primary);border-radius:50%;animation:spin 1s linear infinite;margin:0 auto 16px"></div>
    <div style="color:var(--muted)">Analisando seu perfil...</div>
    <div style="color:var(--muted);font-size:12px;margin-top:6px">O log será salvo automaticamente</div>
  </div>
  <div id="insights-list"></div>
</div>

<!-- GENESIS -->
<div id="page-genesis" class="page">
  <div class="page-title">Genesis</div>
  <div class="page-sub">Analise. Pense. Gere.</div>
  <div class="tabs">
    <button class="tab-btn active" onclick="switchGenesisTab('new')" id="gtab-new">Novo</button>
    <button class="tab-btn" onclick="switchGenesisTab('history')" id="gtab-history">Histórico</button>
  </div>
  <div id="genesis-new">
    <textarea class="input" id="gen-instructions" placeholder="O que quer criar? Ex: 'crie um script Python que...' ou 'gere uma calculadora web'" style="min-height:120px"></textarea>
    <label>Título (opcional)</label>
    <input class="input" id="gen-title" placeholder="Meu projeto"/>
    <label>Agente (opcional)</label>
    <div id="gen-agents" style="display:flex;gap:8px;overflow-x:auto;padding:4px 0;margin-bottom:4px"></div>
    <label>Arquivos de Contexto</label>
    <input type="file" id="gen-files-input" multiple accept=".txt,.py,.js,.ts,.md,.json,.html,.css,.yaml,.java,.rs,.cpp,.c,.sh" style="display:none" onchange="handleGenFiles(this)"/>
    <button class="btn btn-ghost" style="margin-bottom:8px" onclick="document.getElementById('gen-files-input').click()">+ Anexar Arquivos</button>
    <div id="gen-files-list" style="margin-bottom:12px"></div>
    <button class="btn btn-primary btn-full" id="gen-btn" onclick="runGenesis()" style="padding:16px;font-size:16px;box-shadow:0 0 30px var(--pg)">
      &#9889; Gerar Projeto
    </button>
    <div id="genesis-loading" style="display:none;text-align:center;padding:40px">
      <div style="width:60px;height:60px;border:3px solid var(--border);border-top-color:var(--primary);border-radius:50%;animation:spin 1s linear infinite;margin:0 auto 16px"></div>
      <div style="color:var(--muted)">Gerando com IA...</div>
    </div>
    <div id="genesis-result" style="display:none"></div>
  </div>
  <div id="genesis-history" style="display:none"><div id="genesis-hist-list"></div></div>
</div>

<!-- GOALS -->
<div id="page-goals" class="page">
  <div class="page-title">Metas</div>
  <div class="page-sub">Acompanhe seu progresso.</div>
  <button class="btn btn-primary btn-full" style="margin-bottom:16px" onclick="openModal('modal-new-goal')">+ Nova Meta</button>
  <div id="goals-list"></div>
</div>

<!-- KEYS -->
<div id="page-keys" class="page">
  <div class="page-title">Chaves Groq</div>
  <div class="page-sub">Gerencie suas API keys.</div>
  <button class="btn btn-primary btn-full" style="margin-bottom:16px" onclick="openModal('modal-new-key')">+ Adicionar Chave</button>
  <div id="keys-list"></div>
</div>

</div><!-- /app -->

<!-- BOTTOM NAV -->
<nav class="bottom-nav">
  <button class="nav-tab active" onclick="showPage('home',this)">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>
    Home
  </button>
  <button class="nav-tab" onclick="showPage('agents',this)">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>
    Agentes
  </button>
  <button class="nav-tab" onclick="showPage('chats',this)">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
    Chats
  </button>
  <button class="nav-tab" onclick="showPage('panel',this)">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><rect x="2" y="7" width="6" height="13"/><rect x="9" y="3" width="6" height="17"/><rect x="16" y="10" width="6" height="10"/></svg>
    Painel
  </button>
  <button class="nav-tab" onclick="showPage('insights',this)">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="10"/><path d="M12 8v4l3 3"/></svg>
    Insights
  </button>
  <button class="nav-tab" onclick="showPage('genesis',this)">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
    Genesis
  </button>
  <button class="nav-tab" onclick="showPage('goals',this)">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg>
    Metas
  </button>
  <button class="nav-tab" onclick="showPage('keys',this)">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0l3 3L22 7l-3-3m-3.5 3.5L19 4"/></svg>
    Chaves
  </button>
</nav>

<!-- CHAT PAGE (full-screen overlay) -->
<div class="chat-page" id="chat-page">
  <div class="chat-header">
    <button onclick="closeChat()" style="background:none;border:none;color:var(--primary);cursor:pointer;font-size:24px;line-height:1">&#8249;</button>
    <div style="flex:1">
      <div id="chat-agent-name" style="font-weight:700;font-size:16px"></div>
      <div id="chat-agent-type" style="font-size:11px;color:var(--secondary);text-transform:uppercase;letter-spacing:.06em"></div>
    </div>
    <button onclick="exportCurrentChat()" style="background:none;border:none;color:var(--muted);cursor:pointer;font-size:18px" title="Exportar">&#8615;</button>
  </div>
  <div id="chat-area"></div>
  <div class="chat-input-area">
    <input class="chat-input" id="chat-input" placeholder="Mensagem..." onkeydown="if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();sendMsg()}"/>
    <button class="send-btn" onclick="sendMsg()">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
    </button>
  </div>
</div>

<!-- PANEL CHAT PAGE (full-screen overlay) -->
<div class="chat-page" id="panel-chat-page">
  <div class="chat-header">
    <button onclick="closePanelChat()" style="background:none;border:none;color:var(--primary);cursor:pointer;font-size:24px;line-height:1">&#8249;</button>
    <div style="flex:1">
      <div id="panel-chat-title" style="font-weight:700;font-size:15px"></div>
      <div id="panel-chat-agents-label" style="font-size:10px;color:var(--muted)"></div>
    </div>
  </div>
  <div id="panel-chat-area" style="flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:10px"></div>
  <div class="chat-input-area">
    <input class="chat-input" id="panel-chat-input" placeholder="Pergunta para todos os agentes..." onkeydown="if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();sendPanelMsg()}"/>
    <button class="send-btn" onclick="sendPanelMsg()">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
    </button>
  </div>
</div>

<!-- MODALS -->
<div class="modal-bg" id="modal-new-agent">
  <div class="modal">
    <div class="modal-title">Novo Agente</div>
    <label>Nome</label><input class="input" id="na-name" placeholder="ex: Mentor de Código"/>
    <label>Tipo / Papel</label><input class="input" id="na-type" placeholder="ex: programador, coach, escritor"/>
    <label>Missão</label><textarea class="input" id="na-mission" placeholder="O que este agente faz?"></textarea>
    <label>Personalidade</label><textarea class="input" id="na-personality" placeholder="Como ele fala e age?"></textarea>
    <label>Limitações (opcional)</label><input class="input" id="na-limitations" placeholder="O que evita fazer?"/>
    <button class="btn btn-primary btn-full" style="margin-top:16px" onclick="createAgent()">Criar Agente</button>
    <button class="btn btn-ghost btn-full" style="margin-top:8px" onclick="closeModal('modal-new-agent')">Cancelar</button>
  </div>
</div>

<div class="modal-bg" id="modal-gen-agent">
  <div class="modal">
    <div class="modal-title">&#10024; Gerar Agente com IA</div>
    <div id="gen-agent-input-section">
      <p style="font-size:13px;color:var(--muted);margin-bottom:12px">Descreva o agente e a IA cria o perfil completo.</p>
      <textarea class="input" id="ga-desc" placeholder="ex: Quero um agente que me ajude a estudar bioquímica para o ENEM, seja paciente e use analogias..." style="min-height:100px"></textarea>
      <button class="btn btn-primary btn-full" style="margin-top:12px" onclick="generateAgent()">Gerar Perfil</button>
    </div>
    <div id="gen-agent-loading" style="display:none;text-align:center;padding:30px">
      <div style="width:40px;height:40px;border:3px solid var(--border);border-top-color:var(--primary);border-radius:50%;animation:spin 1s linear infinite;margin:0 auto 12px"></div>
      <div style="color:var(--muted);font-size:13px">Criando perfil com IA...</div>
    </div>
    <div id="gen-agent-preview" style="display:none">
      <div id="gen-agent-preview-content" style="background:rgba(124,58,237,.1);border:1px solid rgba(124,58,237,.25);border-radius:12px;padding:14px;margin-bottom:12px"></div>
      <button class="btn btn-primary btn-full" onclick="confirmGenAgent()">Criar Este Agente</button>
      <button class="btn btn-ghost btn-full" style="margin-top:8px" onclick="resetGenAgent()">Regenerar</button>
    </div>
    <button class="btn btn-ghost btn-full" style="margin-top:8px" onclick="closeModal('modal-gen-agent')">Cancelar</button>
  </div>
</div>

<div class="modal-bg" id="modal-new-panel">
  <div class="modal">
    <div class="modal-title">Novo Painel Multi-Agente</div>
    <label>Título (opcional)</label>
    <input class="input" id="np-title" placeholder="Meu painel de discussão"/>
    <label>Selecione os Agentes</label>
    <div id="np-agents" style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px"></div>
    <button class="btn btn-primary btn-full" style="margin-top:8px" onclick="createPanel()">Iniciar Painel</button>
    <button class="btn btn-ghost btn-full" style="margin-top:8px" onclick="closeModal('modal-new-panel')">Cancelar</button>
  </div>
</div>

<div class="modal-bg" id="modal-new-goal">
  <div class="modal">
    <div class="modal-title">Nova Meta</div>
    <label>Título</label><input class="input" id="ng-title" placeholder="Minha meta"/>
    <label>Descrição (opcional)</label><input class="input" id="ng-desc" placeholder="Detalhes..."/>
    <label>Categoria (opcional)</label><input class="input" id="ng-cat" placeholder="Saúde, Estudo, Arte..."/>
    <button class="btn btn-primary btn-full" style="margin-top:16px" onclick="createGoal()">Criar Meta</button>
    <button class="btn btn-ghost btn-full" style="margin-top:8px" onclick="closeModal('modal-new-goal')">Cancelar</button>
  </div>
</div>

<div class="modal-bg" id="modal-new-key">
  <div class="modal">
    <div class="modal-title">Adicionar Chave Groq</div>
    <label>Label</label><input class="input" id="nk-label" placeholder="Chave Principal"/>
    <label>API Key</label><input class="input" id="nk-key" placeholder="gsk_..."/>
    <button class="btn btn-primary btn-full" style="margin-top:16px" onclick="addKey()">Adicionar</button>
    <button class="btn btn-ghost btn-full" style="margin-top:8px" onclick="closeModal('modal-new-key')">Cancelar</button>
  </div>
</div>

<div id="toast"></div>

<script>
// ── UTILS ─────────────────────────────────────────────────────────
const COLORS=['#7c3aed','#06b6d4','#10b981','#f59e0b','#ec4899','#3b82f6'];
function colorFor(i){return COLORS[i%COLORS.length]}
function escHtml(s){return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')}
function toast(msg,ok=true){const t=document.getElementById('toast');t.textContent=msg;t.style.background=ok?'var(--card)':'rgba(239,68,68,.3)';t.classList.add('show');setTimeout(()=>t.classList.remove('show'),2500)}
function openModal(id){document.getElementById(id).classList.add('open')}
function closeModal(id){document.getElementById(id).classList.remove('open')}
async function api(path,method='GET',body){
  const opts={method,headers:{'Content-Type':'application/json'}};
  if(body!==undefined) opts.body=JSON.stringify(body);
  try{const r=await fetch('/api'+path,opts);if(r.status===204)return null;return r.json()}
  catch(e){return{error:String(e)}}
}

// ── NAV ──────────────────────────────────────────────────────────
function showPage(name,btn){
  document.querySelectorAll('.page').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.nav-tab').forEach(t=>t.classList.remove('active'));
  document.getElementById('page-'+name).classList.add('active');
  if(btn) btn.classList.add('active');
  if(name==='home') loadHome();
  if(name==='agents') loadAgents();
  if(name==='chats') loadChats();
  if(name==='panel') loadPanelPage();
  if(name==='insights') loadInsights();
  if(name==='genesis') loadGenesisAgents();
  if(name==='goals') loadGoals();
  if(name==='keys') loadKeys();
}

// ── HOME ─────────────────────────────────────────────────────────
async function loadHome(){
  const [agents,chats,goals,keys]=await Promise.all([api('/agents'),api('/chats'),api('/goals'),api('/groqkeys')]);
  document.getElementById('stat-agents').textContent=(agents||[]).filter(a=>a.active).length;
  document.getElementById('stat-chats').textContent=(chats||[]).length;
  document.getElementById('stat-goals').textContent=(goals||[]).filter(g=>!g.completed).length;
  document.getElementById('stat-keys').textContent=(keys||[]).filter(k=>k.active).length;
  const rc=document.getElementById('recent-chats');
  const recent=(chats||[]).slice(0,5);
  rc.innerHTML=recent.map(c=>`
    <div class="card" onclick="openChat(${c.agentId},'${escHtml(c.agentName||'')}','',${c.id})" style="cursor:pointer">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <div class="card-title" style="font-size:14px">${escHtml(c.title)}</div>
        <span class="badge badge-purple" style="font-size:10px">${escHtml(c.agentName||'?')}</span>
      </div>
      ${c.lastMessage?`<div class="card-sub" style="margin-top:4px;font-size:12px">${escHtml(c.lastMessage.slice(0,60))}...</div>`:''}
    </div>`).join('')||'<div class="card-sub" style="text-align:center;padding:20px">Nenhuma conversa ainda.</div>';
}

// ── AGENTS ───────────────────────────────────────────────────────
async function loadAgents(){
  const agents=await api('/agents');
  const list=document.getElementById('agents-list');
  list.innerHTML=(agents||[]).map((a,i)=>`
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <div>
          <div class="card-title">${escHtml(a.name)}</div>
          <span class="badge badge-purple" style="margin-top:4px">${escHtml(a.type)}</span>
        </div>
        <span class="badge ${a.active?'badge-green':'badge-red'}">${a.active?'Ativo':'Inativo'}</span>
      </div>
      <div class="card-sub" style="margin-top:8px">${escHtml(a.mission)}</div>
      <div class="card-sub" style="margin-top:4px">${a.runs} interações</div>
      <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap">
        <button class="btn btn-primary" onclick="openChat(${a.id},'${escHtml(a.name)}','${escHtml(a.type)}')" ${!a.active?'disabled style="opacity:.5"':''}>Chat</button>
        <button class="btn btn-ghost" onclick="toggleAgent(${a.id},${!a.active})">${a.active?'Desativar':'Ativar'}</button>
        <button class="btn btn-danger" onclick="deleteAgent(${a.id})">Excluir</button>
      </div>
    </div>`).join('')||'<div class="card-sub" style="text-align:center;padding:20px">Nenhum agente. Crie um!</div>';
}
async function createAgent(){
  const n=document.getElementById('na-name').value.trim();
  const t=document.getElementById('na-type').value.trim();
  const m=document.getElementById('na-mission').value.trim();
  const p=document.getElementById('na-personality').value.trim();
  const l=document.getElementById('na-limitations').value.trim();
  if(!n||!t||!m||!p){toast('Preencha todos os campos obrigatórios',false);return;}
  await api('/agents','POST',{name:n,type:t,mission:m,personality:p,limitations:l||null});
  closeModal('modal-new-agent');
  toast('Agente criado!');
  loadAgents();
}
async function toggleAgent(id,active){await api('/agents/'+id,'PATCH',{active});loadAgents();}
async function deleteAgent(id){if(!confirm('Excluir agente?'))return;await api('/agents/'+id,'DELETE');loadAgents();}

// Auto-generate agent
let genAgentPreview=null;
async function generateAgent(){
  const desc=document.getElementById('ga-desc').value.trim();
  if(!desc){toast('Descreva o agente',false);return;}
  document.getElementById('gen-agent-input-section').style.display='none';
  document.getElementById('gen-agent-loading').style.display='block';
  const r=await api('/agents/generate','POST',{description:desc});
  document.getElementById('gen-agent-loading').style.display='none';
  if(r?.error){toast('Erro: '+r.error,false);document.getElementById('gen-agent-input-section').style.display='block';return;}
  genAgentPreview=r;
  document.getElementById('gen-agent-preview-content').innerHTML=`
    <div style="font-weight:700;font-size:16px;color:#e9d5ff">${escHtml(r.name)}</div>
    <div style="font-size:11px;color:var(--secondary);text-transform:uppercase;margin-bottom:8px">${escHtml(r.type)}</div>
    <div style="font-size:13px;color:var(--muted);margin-bottom:6px">${escHtml(r.mission)}</div>
    <div style="font-size:12px;color:rgba(255,255,255,.45);font-style:italic">${escHtml(r.personality)}</div>
    ${r.limitations?`<div style="font-size:11px;color:var(--amber);margin-top:6px">Limitações: ${escHtml(r.limitations)}</div>`:''}`;
  document.getElementById('gen-agent-preview').style.display='block';
}
async function confirmGenAgent(){
  if(!genAgentPreview) return;
  await api('/agents','POST',genAgentPreview);
  closeModal('modal-gen-agent');
  resetGenAgent();
  toast('Agente criado com IA!');
  loadAgents();
}
function resetGenAgent(){
  genAgentPreview=null;
  document.getElementById('gen-agent-input-section').style.display='block';
  document.getElementById('gen-agent-preview').style.display='none';
  document.getElementById('gen-agent-loading').style.display='none';
}

// ── CHAT (streaming) ─────────────────────────────────────────────
let currentAgent=null,currentChatId=null,chatStreaming=false;

function openChat(agentId,agentName,agentType,chatId=null){
  currentAgent={id:agentId,name:agentName,type:agentType};
  currentChatId=chatId;
  document.getElementById('chat-agent-name').textContent=agentName;
  document.getElementById('chat-agent-type').textContent=agentType;
  const area=document.getElementById('chat-area');
  area.innerHTML='';
  if(chatId){
    api('/chats/'+chatId).then(c=>{
      if(c?.messages) c.messages.forEach(m=>appendMsg(m.role,m.content));
    });
  }
  document.getElementById('chat-page').classList.add('open');
  setTimeout(()=>document.getElementById('chat-input').focus(),100);
}

function closeChat(){document.getElementById('chat-page').classList.remove('open');}
function appendMsg(role,content){
  const area=document.getElementById('chat-area');
  const div=document.createElement('div');
  div.className=role==='user'?'msg-user':'msg-ai';
  div.textContent=content;
  area.appendChild(div);
  area.scrollTop=area.scrollHeight;
  return div;
}
function showTyping(){
  const area=document.getElementById('chat-area');
  const div=document.createElement('div');
  div.className='typing';div.id='typing-indicator';
  div.innerHTML='<span></span><span></span><span></span>';
  area.appendChild(div);area.scrollTop=area.scrollHeight;
}
function hideTyping(){const t=document.getElementById('typing-indicator');if(t)t.remove();}

async function sendMsg(){
  const input=document.getElementById('chat-input');
  const content=input.value.trim();
  if(!content||!currentAgent||chatStreaming)return;
  input.value='';
  if(!currentChatId){
    const chat=await api('/chats','POST',{title:content.slice(0,40),agentId:currentAgent.id});
    if(chat?.id) currentChatId=chat.id;
    else{toast('Erro ao criar chat',false);return;}
  }
  appendMsg('user',content);
  chatStreaming=true;
  const aiDiv=appendMsg('assistant','');
  aiDiv.innerHTML='<span style="opacity:.5">&#8226;&#8226;&#8226;</span>';
  try{
    const r=await fetch('/api/chats/'+currentChatId+'/messages/stream',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({content})
    });
    if(!r.ok||!r.body)throw new Error('stream failed');
    const reader=r.body.getReader();
    const decoder=new TextDecoder();
    let buf='',full='';
    aiDiv.textContent='';
    while(true){
      const{done,value}=await reader.read();
      if(done)break;
      buf+=decoder.decode(value,{stream:true});
      const lines=buf.split('\n');buf=lines.pop();
      for(const line of lines){
        if(!line.startsWith('data: '))continue;
        const data=line.slice(6);
        try{
          const p=JSON.parse(data);
          if(p.delta){full+=p.delta;aiDiv.textContent=full;document.getElementById('chat-area').scrollTop=9999;}
          if(p.done&&p.content){}
          if(p.error)throw new Error(p.error);
        }catch{}
      }
    }
  }catch(e){
    const r=await api('/chats/'+currentChatId+'/messages','POST',{content});
    aiDiv.textContent=r?.content||'Erro na resposta';
  }finally{
    chatStreaming=false;
    document.getElementById('chat-area').scrollTop=9999;
  }
}

// ── CHATS LIST ───────────────────────────────────────────────────
async function loadChats(){
  const chats=await api('/chats');
  const list=document.getElementById('chats-list');
  list.innerHTML=(chats||[]).map(c=>`
    <div class="card" onclick="openChat(${c.agentId},'${escHtml(c.agentName||'')}','',${c.id})" style="cursor:pointer">
      <div style="display:flex;justify-content:space-between;align-items:baseline">
        <div class="card-title" style="font-size:14px">${escHtml(c.title)}</div>
        <span class="badge badge-purple" style="font-size:10px;margin-left:8px">${escHtml(c.agentName||'?')}</span>
      </div>
      ${c.lastMessage?`<div class="card-sub" style="margin-top:4px">${escHtml(c.lastMessage.slice(0,60))}</div>`:''}
      <div style="display:flex;gap:8px;margin-top:10px">
        <button class="btn btn-ghost" onclick="event.stopPropagation();exportChatMd(${c.id})" style="padding:5px 10px;font-size:12px">Exportar MD</button>
        <button class="btn btn-danger" onclick="event.stopPropagation();deleteChat(${c.id})" style="padding:5px 10px;font-size:12px">Excluir</button>
      </div>
    </div>`).join('')||'<div class="card-sub" style="text-align:center;padding:20px">Nenhuma conversa.</div>';
}
async function deleteChat(id){if(!confirm('Excluir?'))return;await api('/chats/'+id,'DELETE');loadChats();}
function exportChatMd(id){window.open('/api/export/chats/'+id+'.md','_blank');}
function exportCurrentChat(){if(currentChatId)exportChatMd(currentChatId);}
function exportAllMd(){window.open('/api/export/all.md','_blank');}
function exportAllJson(){window.open('/api/export/chats.json','_blank');}

// ── PANEL ────────────────────────────────────────────────────────
let currentPanelId=null;
let selectedPanelAgents=[];
let selectedCmpAgents=[];

function switchPanelTab(tab){
  document.getElementById('panel-multi').style.display=tab==='multi'?'block':'none';
  document.getElementById('panel-compare').style.display=tab==='compare'?'block':'none';
  document.getElementById('ptab-multi').className='tab-btn'+(tab==='multi'?' active':'');
  document.getElementById('ptab-compare').className='tab-btn'+(tab==='compare'?' active':'');
  if(tab==='compare') loadCmpAgents();
}

async function loadPanelPage(){
  const panels=await api('/panel');
  const list=document.getElementById('panel-list');
  list.innerHTML=(panels||[]).map((p,i)=>`
    <div class="card" onclick="openPanelChat(${p.id},'${escHtml(p.title)}')" style="cursor:pointer">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <div class="card-title">${escHtml(p.title)}</div>
        <button class="btn btn-danger" onclick="event.stopPropagation();deletePanel(${p.id})" style="padding:4px 10px;font-size:11px">×</button>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:4px;margin-top:8px">
        ${(p.agent_ids||[]).slice(0,4).map((aid,ci)=>`<span style="padding:3px 10px;border-radius:20px;font-size:11px;border:1px solid ${colorFor(ci)}40;color:${colorFor(ci)};background:${colorFor(ci)}15">${escHtml(p.agent_names?.[ci]||'Agente')}</span>`).join('')}
      </div>
    </div>`).join('')||'<div class="card-sub" style="text-align:center;padding:20px">Nenhum painel ainda.</div>';
}

async function openNewPanelModal(){
  const agents=await api('/agents');
  selectedPanelAgents=[];
  const el=document.getElementById('np-agents');
  el.innerHTML=(agents||[]).filter(a=>a.active).map((a,i)=>`
    <button id="np-chip-${a.id}" class="agent-chip" onclick="togglePanelAgent(${a.id},'${escHtml(a.name)}',${i})"
      style="border-color:${colorFor(i)}60;color:${colorFor(i)};background:rgba(0,0,0,.3)">
      ${escHtml(a.name)}
    </button>`).join('');
  openModal('modal-new-panel');
}
document.getElementById('page-panel').querySelector('button').onclick=openNewPanelModal;

function togglePanelAgent(id,name,colorIdx){
  const chip=document.getElementById('np-chip-'+id);
  const c=colorFor(colorIdx);
  if(selectedPanelAgents.find(a=>a.id===id)){
    selectedPanelAgents=selectedPanelAgents.filter(a=>a.id!==id);
    chip.style.background='rgba(0,0,0,.3)';chip.style.opacity='1';
  }else{
    selectedPanelAgents.push({id,name});
    chip.style.background=c+'30';chip.style.boxShadow='0 0 8px '+c+'50';
  }
}

async function createPanel(){
  if(!selectedPanelAgents.length){toast('Selecione ao menos um agente',false);return;}
  const title=document.getElementById('np-title').value.trim()||'Painel com '+selectedPanelAgents.length+' agente(s)';
  const r=await api('/panel','POST',{title,agent_ids:selectedPanelAgents.map(a=>a.id),agent_names:selectedPanelAgents.map(a=>a.name)});
  closeModal('modal-new-panel');
  document.getElementById('np-title').value='';
  selectedPanelAgents=[];
  toast('Painel criado!');
  loadPanelPage();
  if(r?.id) openPanelChat(r.id,r.title);
}

async function openPanelChat(id,title){
  currentPanelId=id;
  document.getElementById('panel-chat-title').textContent=title||'Painel';
  const data=await api('/panel/'+id);
  if(data?.agent_names) document.getElementById('panel-chat-agents-label').textContent=(data.agent_names||[]).join(' · ');
  const area=document.getElementById('panel-chat-area');
  area.innerHTML='';
  (data?.messages||[]).forEach(m=>appendPanelMsg(m.role,m.content,m.agent_name,m.color_idx));
  document.getElementById('panel-chat-page').classList.add('open');
  area.scrollTop=area.scrollHeight;
}
function closePanelChat(){document.getElementById('panel-chat-page').classList.remove('open');}

function appendPanelMsg(role,content,agentName,colorIdx){
  const area=document.getElementById('panel-chat-area');
  const div=document.createElement('div');
  if(role==='user'){
    div.className='panel-msg panel-msg-user';
    div.textContent=content;
    div.style.alignSelf='flex-end';
  }else{
    const c=colorFor(colorIdx||0);
    div.innerHTML=`<div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:${c};margin-bottom:4px">${escHtml(agentName||'Agente')}</div>
      <div style="font-size:14px;line-height:1.55;white-space:pre-wrap">${escHtml(content)}</div>`;
    div.style.cssText=`background:var(--card);border:1px solid ${c}30;border-radius:14px;padding:10px 14px;margin-bottom:4px`;
  }
  area.appendChild(div);
  area.scrollTop=area.scrollHeight;
}

async function sendPanelMsg(){
  if(!currentPanelId) return;
  const input=document.getElementById('panel-chat-input');
  const content=input.value.trim();
  if(!content) return;
  input.value='';
  appendPanelMsg('user',content,null,null);
  // Loading
  const area=document.getElementById('panel-chat-area');
  const loading=document.createElement('div');
  loading.id='panel-loading';
  loading.style.cssText='color:var(--muted);font-size:13px;padding:10px;text-align:center';
  loading.textContent='Consultando agentes...';
  area.appendChild(loading);area.scrollTop=area.scrollHeight;
  const r=await api('/panel/'+currentPanelId+'/messages','POST',{content});
  loading.remove();
  if(r?.agent_messages){
    r.agent_messages.forEach((m,i)=>appendPanelMsg('assistant',m.content,m.agent_name,i));
  }
}

async function deletePanel(id){if(!confirm('Excluir painel?'))return;await api('/panel/'+id,'DELETE');loadPanelPage();}

// Compare
async function loadCmpAgents(){
  const agents=await api('/agents');
  const el=document.getElementById('cmp-agents');
  el.innerHTML=(agents||[]).filter(a=>a.active).map((a,i)=>`
    <button id="cmp-chip-${a.id}" class="agent-chip" onclick="toggleCmpAgent(${a.id},${i})"
      style="border-color:${colorFor(i)}60;color:${colorFor(i)};background:rgba(0,0,0,.3)">
      ${escHtml(a.name)}
    </button>`).join('');
}
function toggleCmpAgent(id,colorIdx){
  const chip=document.getElementById('cmp-chip-'+id);
  const c=colorFor(colorIdx);
  if(selectedCmpAgents.includes(id)){
    selectedCmpAgents=selectedCmpAgents.filter(x=>x!==id);
    chip.style.background='rgba(0,0,0,.3)';chip.style.boxShadow='none';
  }else{
    selectedCmpAgents.push(id);
    chip.style.background=c+'25';chip.style.boxShadow='0 0 8px '+c+'40';
  }
}
async function runCompare(){
  const prompt=document.getElementById('cmp-prompt').value.trim();
  if(!prompt||!selectedCmpAgents.length){toast('Preencha prompt e selecione agentes',false);return;}
  document.getElementById('cmp-btn').style.display='none';
  document.getElementById('cmp-loading').style.display='block';
  document.getElementById('cmp-results').innerHTML='';
  const results=await api('/panel/compare','POST',{prompt,agent_ids:selectedCmpAgents});
  document.getElementById('cmp-loading').style.display='none';
  document.getElementById('cmp-btn').style.display='flex';
  if(results?.error){toast('Erro: '+results.error,false);return;}
  document.getElementById('cmp-results').innerHTML=(results||[]).map((r,i)=>{
    const c=colorFor(i);
    return`<div style="background:var(--card);border:1px solid ${c}30;border-radius:14px;padding:14px;margin-bottom:10px">
      <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:${c};margin-bottom:8px">${escHtml(r.agent_name)} · ${escHtml(r.agent_type)}</div>
      <div style="font-size:14px;line-height:1.55;color:var(--text);white-space:pre-wrap">${escHtml(r.content)}</div>
    </div>`;
  }).join('');
}

// ── INSIGHTS ─────────────────────────────────────────────────────
async function loadInsights(){
  const insights=await api('/insights');
  const list=document.getElementById('insights-list');
  list.innerHTML=(insights||[]).map(ins=>`
    <div class="insight-card">
      <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:var(--primary)">Arquétipo</div>
      <div class="archetype">${escHtml(ins.archetype)}</div>
      <div style="font-size:13px;color:var(--muted);line-height:1.6;margin-bottom:14px">${escHtml(ins.summary)}</div>
      ${ins.resembles?.length?`
        <div class="section-label">Você se parece com</div>
        ${ins.resembles.map((name,i)=>`
          <div class="resembles-item">
            <div class="resembles-name">${escHtml(name)}</div>
            ${ins.resembles_reasons?.[i]?`<div class="resembles-reason">${escHtml(ins.resembles_reasons[i])}</div>`:''}
          </div>`).join('')}`:''}
      ${ins.patterns?.length?`
        <div class="section-label">Padrões detectados</div>
        ${ins.patterns.map(p=>`<div class="pattern-item"><span style="color:var(--primary);flex-shrink:0">&#9670;</span>${escHtml(p)}</div>`).join('')}`:''}
      ${ins.strengths?.length?`
        <div class="section-label">Forças</div>
        ${ins.strengths.map(s=>`<span class="strength-badge">${escHtml(s)}</span>`).join('')}`:''}
      ${ins.areas_of_growth?.length?`
        <div class="section-label">Crescimento</div>
        ${ins.areas_of_growth.map(a=>`<span class="growth-badge">${escHtml(a)}</span>`).join('')}`:''}
      ${ins.log_path?`<div style="font-size:10px;color:rgba(255,255,255,.2);margin-top:12px;font-family:monospace;word-break:break-all">Salvo: ${escHtml(ins.log_path)}</div>`:''}
      <div style="font-size:11px;color:var(--muted);margin-top:10px">${new Date(ins.created_at).toLocaleString('pt-BR')}</div>
    </div>`).join('')||'<div class="card-sub" style="text-align:center;padding:30px">Nenhum insight. Gere sua primeira análise.</div>';
}

async function generateInsight(){
  document.getElementById('insights-btn').style.display='none';
  document.getElementById('insights-loading').style.display='block';
  const r=await api('/insights/generate','POST');
  document.getElementById('insights-loading').style.display='none';
  document.getElementById('insights-btn').style.display='flex';
  if(r?.error){toast('Erro: '+r.error,false);return;}
  toast('Análise gerada e salva!');
  loadInsights();
}

// ── GOALS ────────────────────────────────────────────────────────
async function loadGoals(){
  const goals=await api('/goals');
  const list=document.getElementById('goals-list');
  list.innerHTML=(goals||[]).map(g=>`
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <div class="card-title" style="${g.completed?'text-decoration:line-through;opacity:.5':''}">${escHtml(g.title)}</div>
        ${g.category?`<span class="badge badge-cyan">${escHtml(g.category)}</span>`:''}
      </div>
      ${g.description?`<div class="card-sub" style="margin-top:4px">${escHtml(g.description)}</div>`:''}
      <div class="progress-bar"><div class="progress-fill" style="width:${g.progress}%"></div></div>
      <div style="font-size:11px;color:var(--muted);margin-top:4px">${g.progress}%</div>
      <div style="display:flex;gap:8px;margin-top:10px;align-items:center">
        <input type="range" min="0" max="100" value="${g.progress}" style="flex:1;accent-color:var(--primary)" onchange="saveGoalProgress(${g.id},this.value)"/>
        <button class="btn ${g.completed?'btn-success':'btn-ghost'}" onclick="toggleGoal(${g.id},${!g.completed})" style="font-size:12px;padding:6px 10px">${g.completed?'Concluída':'Concluir'}</button>
        <button class="btn btn-danger" onclick="deleteGoal(${g.id})" style="padding:6px 10px;font-size:12px">×</button>
      </div>
    </div>`).join('')||'<div class="card-sub" style="text-align:center;padding:20px">Nenhuma meta. Crie uma!</div>';
}
async function saveGoalProgress(id,val){await api('/goals/'+id,'PATCH',{progress:parseInt(val)});}
async function toggleGoal(id,completed){await api('/goals/'+id,'PATCH',{completed});loadGoals();}
async function deleteGoal(id){await api('/goals/'+id,'DELETE');loadGoals();}
async function createGoal(){
  const title=document.getElementById('ng-title').value.trim();
  if(!title){toast('Título obrigatório',false);return;}
  await api('/goals','POST',{title,description:document.getElementById('ng-desc').value.trim()||undefined,category:document.getElementById('ng-cat').value.trim()||undefined});
  closeModal('modal-new-goal');
  toast('Meta criada!');
  ['ng-title','ng-desc','ng-cat'].forEach(id=>document.getElementById(id).value='');
  loadGoals();
}

// ── KEYS ─────────────────────────────────────────────────────────
async function loadKeys(){
  const keys=await api('/groqkeys');
  const list=document.getElementById('keys-list');
  list.innerHTML=(keys||[]).map(k=>`
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <div>
          <div class="card-title">${escHtml(k.label)}</div>
          <div class="card-sub" style="font-family:monospace">${escHtml(k.maskedKey||'')}</div>
        </div>
        <span class="badge ${k.active?'badge-green':'badge-red'}">${k.active?'Ativa':'Inativa'}</span>
      </div>
      <div class="card-sub" style="margin-top:6px">Usos: ${k.usageCount||0}</div>
      <div style="display:flex;gap:8px;margin-top:10px">
        <button class="btn btn-ghost" onclick="toggleKey(${k.id},${!k.active})">${k.active?'Desativar':'Ativar'}</button>
        <button class="btn btn-danger" onclick="deleteKey(${k.id})">Excluir</button>
      </div>
    </div>`).join('')||'<div class="card-sub" style="text-align:center;padding:20px">Adicione uma chave Groq para começar.</div>';
}
async function addKey(){
  const label=document.getElementById('nk-label').value.trim();
  const apiKey=document.getElementById('nk-key').value.trim();
  if(!label||!apiKey){toast('Preencha label e chave',false);return;}
  await api('/groqkeys','POST',{label,apiKey});
  closeModal('modal-new-key');
  ['nk-label','nk-key'].forEach(id=>document.getElementById(id).value='');
  toast('Chave adicionada!');
  loadKeys();
}
async function toggleKey(id,active){await api('/groqkeys/'+id,'PATCH',{active});loadKeys();}
async function deleteKey(id){if(!confirm('Excluir?'))return;await api('/groqkeys/'+id,'DELETE');loadKeys();}

// ── GENESIS ──────────────────────────────────────────────────────
let selectedGenAgent=null,genAttachedFiles=[];
async function loadGenesisAgents(){
  const agents=await api('/agents');
  const container=document.getElementById('gen-agents');
  container.innerHTML=`<button class="btn ${!selectedGenAgent?'btn-primary':'btn-ghost'}" onclick="selectGenAgent(null)" style="white-space:nowrap;font-size:12px">Padrão</button>`
    +(agents||[]).filter(a=>a.active).map(a=>`<button class="btn ${selectedGenAgent===a.id?'btn-primary':'btn-ghost'}" onclick="selectGenAgent(${a.id})" style="white-space:nowrap;font-size:12px">${escHtml(a.name)}</button>`).join('');
}
function selectGenAgent(id){selectedGenAgent=id;loadGenesisAgents();}
function handleGenFiles(input){
  Array.from(input.files).forEach(f=>{
    const reader=new FileReader();
    reader.onload=e=>{genAttachedFiles.push({name:f.name,content:e.target.result});renderGenFiles();};
    reader.readAsText(f);
  });
}
function renderGenFiles(){
  document.getElementById('gen-files-list').innerHTML=genAttachedFiles.map((f,i)=>`
    <div style="display:flex;align-items:center;gap:8px;padding:6px 10px;background:rgba(255,255,255,.05);border-radius:8px;margin-bottom:4px">
      <span style="font-family:monospace;font-size:12px;flex:1;color:var(--secondary)">${escHtml(f.name)}</span>
      <button class="btn btn-ghost" style="padding:2px 8px;font-size:11px" onclick="genAttachedFiles.splice(${i},1);renderGenFiles()">×</button>
    </div>`).join('');
}
function switchGenesisTab(tab){
  document.getElementById('genesis-new').style.display=tab==='new'?'block':'none';
  document.getElementById('genesis-history').style.display=tab==='history'?'block':'none';
  document.getElementById('genesis-result').style.display='none';
  document.getElementById('gtab-new').className='tab-btn'+(tab==='new'?' active':'');
  document.getElementById('gtab-history').className='tab-btn'+(tab==='history'?' active':'');
  if(tab==='history') loadGenesisHistory();
}
async function runGenesis(){
  const instructions=document.getElementById('gen-instructions').value.trim();
  if(!instructions){toast('Descreva o que quer criar',false);return;}
  const title=document.getElementById('gen-title').value.trim()||instructions.slice(0,40);
  const payload={title,instructions,attachedFiles:genAttachedFiles};
  if(selectedGenAgent) payload.agentId=selectedGenAgent;
  document.getElementById('gen-btn').style.display='none';
  document.getElementById('genesis-loading').style.display='block';
  const result=await api('/genesis','POST',payload);
  document.getElementById('genesis-loading').style.display='none';
  document.getElementById('gen-btn').style.display='flex';
  if(result?.error){toast('Erro: '+result.error,false);return;}
  showGenesisResult(result);
}
function showGenesisResult(run){
  const el=document.getElementById('genesis-result');
  el.style.display='block';
  document.getElementById('genesis-new').style.display='none';
  el.innerHTML=`<div style="display:flex;align-items:center;gap:8px;margin-bottom:16px">
    <button class="btn btn-ghost" onclick="switchGenesisTab('new')" style="padding:8px 12px;font-size:13px">&#8592; Novo</button>
    <div style="font-weight:700;font-size:17px">${escHtml(run.title)}</div>
  </div>
  ${(run.files||[]).map(f=>`
    <div class="file-card">
      <div class="file-name">${escHtml(f.filename)}</div>
      <div class="file-preview">${escHtml(f.content.slice(0,200))}</div>
      <div class="file-actions">
        <button class="btn btn-ghost" onclick='copyFile(${JSON.stringify(f.content)})' style="padding:6px 12px;font-size:12px">Copiar</button>
        <button class="btn btn-primary" onclick='downloadFile("${escHtml(f.filename)}",${JSON.stringify(f.content)})' style="padding:6px 12px;font-size:12px">Download</button>
      </div>
    </div>`).join('')}`;
}
function copyFile(content){navigator.clipboard?.writeText(content);toast('Copiado!');}
function downloadFile(name,content){
  const a=document.createElement('a');
  a.href='data:text/plain;charset=utf-8,'+encodeURIComponent(content);
  a.download=name;a.click();
}
async function loadGenesisHistory(){
  const runs=await api('/genesis');
  document.getElementById('genesis-hist-list').innerHTML=(runs||[]).map(r=>`
    <div class="card" onclick='showGenesisResult(${JSON.stringify(r)})' style="cursor:pointer">
      <div class="card-title">${escHtml(r.title)}</div>
      <div class="card-sub">${(r.files||[]).length} arquivo(s) · ${new Date(r.created_at).toLocaleDateString('pt-BR')}</div>
    </div>`).join('')||'<div class="card-sub" style="text-align:center;padding:20px">Nenhum projeto ainda.</div>';
}

// ── MODAL CLOSE ON BG ────────────────────────────────────────────
document.querySelectorAll('.modal-bg').forEach(bg=>{
  bg.addEventListener('click',e=>{if(e.target===bg)bg.classList.remove('open');});
});

// ── INIT ─────────────────────────────────────────────────────────
loadHome();
</script>
</body>
</html>"""

# ════════════════════════════════════════════════════════════════════
# HTTP HANDLER
# ════════════════════════════════════════════════════════════════════
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_): pass

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, content: bytes, content_type: str, filename: str):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", len(content))
        self.end_headers()
        self.wfile.write(content)

    def send_no_content(self):
        self.send_response(204)
        self.end_headers()

    def read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length)) if length else {}

    def do_GET(self):
        parsed = urlparse(self.path)
        p = parsed.path.rstrip("/") or "/"
        if p == "/" or not p.startswith("/api"):
            body = HTML_PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)
            return
        p = p[4:]  # strip /api

        # Agents
        if p == "/agents":
            self.send_json(load(AGENTS_F, []))
        elif m := re.fullmatch(r"/agents/(\d+)", p):
            aid = int(m[1])
            agents = load(AGENTS_F, [])
            a = next((x for x in agents if x["id"] == aid), None)
            self.send_json(a) if a else self.send_json({"error": "not found"}, 404)

        # Chats
        elif p == "/chats":
            chats = load(CHATS_F, [])
            agents = load(AGENTS_F, [])
            agent_map = {a["id"]: a["name"] for a in agents}
            out = []
            for c in chats:
                msgs = c.get("messages", [])
                last = next((m["content"] for m in reversed(msgs) if m["role"] == "assistant"), None)
                out.append({**c, "messages": None, "agentName": agent_map.get(c["agentId"]),
                             "lastMessage": last, "messageCount": len(msgs)})
            self.send_json(out)
        elif m := re.fullmatch(r"/chats/(\d+)", p):
            cid = int(m[1])
            chats = load(CHATS_F, [])
            agents = load(AGENTS_F, [])
            c = next((x for x in chats if x["id"] == cid), None)
            if not c: self.send_json({"error": "not found"}, 404); return
            agent = next((a for a in agents if a["id"] == c["agentId"]), None)
            self.send_json({**c, "agentName": agent["name"] if agent else None,
                            "agentPersonality": agent["personality"] if agent else None})

        # Keys
        elif p == "/groqkeys":
            keys = load(KEYS_F, [])
            self.send_json([{**k, "maskedKey": k["api_key"][:8] + "..." + k["api_key"][-4:],
                             "usageCount": k.get("usage_count", 0),
                             "lastUsedAt": k.get("last_used_at"),
                             "active": k.get("active", True)} for k in keys])

        # Goals
        elif p == "/goals":
            self.send_json(load(GOALS_F, []))

        # Genesis
        elif p == "/genesis":
            self.send_json(load(GENESIS_F, []))

        # Panel
        elif p == "/panel":
            self.send_json(load(PANELS_F, []))
        elif m := re.fullmatch(r"/panel/(\d+)", p):
            pid = int(m[1])
            panels = load(PANELS_F, [])
            pnl = next((x for x in panels if x["id"] == pid), None)
            self.send_json(pnl) if pnl else self.send_json({"error": "not found"}, 404)

        # Insights
        elif p == "/insights":
            self.send_json(load(INSIGHTS_F, []))

        # Export: all markdown
        elif p == "/export/all.md":
            chats = load(CHATS_F, [])
            agents = load(AGENTS_F, [])
            agent_map = {a["id"]: a["name"] for a in agents}
            lines = ["# WonderEvolution — Exportação de Conversas\n",
                     f"Exportado em: {datetime.now().strftime('%d/%m/%Y %H:%M')}\n\n"]
            for c in chats:
                lines.append(f"# {c['title']}\n")
                lines.append(f"**Agente:** {agent_map.get(c['agentId'], '?')}  \n")
                lines.append(f"**Data:** {c.get('created_at','')}\n\n---\n\n")
                for msg in c.get("messages", []):
                    label = "**Você**" if msg["role"] == "user" else f"**{agent_map.get(c['agentId'], 'Agente')}**"
                    lines.append(f"### {label}\n\n{msg['content']}\n\n---\n\n")
            md = "".join(lines)
            fname = f"wonderevolution-{datetime.now().strftime('%Y-%m-%d')}.md"
            self.send_file(md.encode(), "text/markdown", fname)

        # Export: JSON
        elif p == "/export/chats.json":
            chats = load(CHATS_F, [])
            agents = load(AGENTS_F, [])
            agent_map = {a["id"]: a["name"] for a in agents}
            out = [{"id": c["id"], "title": c["title"],
                    "agentName": agent_map.get(c["agentId"]),
                    "createdAt": c.get("created_at"),
                    "messages": c.get("messages", [])} for c in chats]
            body = json.dumps({"exportedAt": datetime.now().isoformat(),
                               "totalChats": len(out), "chats": out},
                              ensure_ascii=False, indent=2).encode()
            fname = f"wonderevolution-{datetime.now().strftime('%Y-%m-%d')}.json"
            self.send_file(body, "application/json", fname)

        # Export: single chat markdown
        elif m := re.fullmatch(r"/export/chats/(\d+)\.md", p):
            cid = int(m[1])
            chats = load(CHATS_F, [])
            agents = load(AGENTS_F, [])
            agent_map = {a["id"]: a["name"] for a in agents}
            c = next((x for x in chats if x["id"] == cid), None)
            if not c: self.send_json({"error": "not found"}, 404); return
            aname = agent_map.get(c["agentId"], "Agente")
            lines = [f"# {c['title']}\n\n**Agente:** {aname}\n\n---\n\n"]
            for msg in c.get("messages", []):
                label = "**Você**" if msg["role"] == "user" else f"**{aname}**"
                lines.append(f"### {label}\n\n{msg['content']}\n\n---\n\n")
            slug = re.sub(r'[^a-z0-9]+', '-', c['title'].lower())[:40]
            fname = f"{datetime.now().strftime('%Y-%m-%d')}-{slug}.md"
            self.send_file("".join(lines).encode(), "text/markdown", fname)
        else:
            self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        p = parsed.path.rstrip("/")
        if not p.startswith("/api"):
            self.send_json({"error": "not found"}, 404); return
        p = p[4:]
        body = self.read_body()

        # ── AGENTS ──────────────────────────────────────────────
        if p == "/agents":
            agents = load(AGENTS_F, [])
            agent = {
                "id": new_id(agents), "name": body["name"], "type": body["type"],
                "mission": body["mission"], "personality": body["personality"],
                "limitations": body.get("limitations"), "runs": 0, "active": True,
                "created_at": datetime.now().isoformat(),
            }
            agents.append(agent); save(AGENTS_F, agents)
            self.send_json(agent, 201)

        elif p == "/agents/generate":
            desc = body.get("description", "").strip()
            if not desc: self.send_json({"error": "description required"}, 400); return
            key = get_active_key()
            if not key: self.send_json({"error": "No active Groq key"}, 503); return
            sys_p = """Você é um designer de agentes IA. Dado uma descrição, gere um perfil completo em JSON.
Retorne APENAS JSON com estes campos:
{"name":"Nome criativo (2-3 palavras)","type":"Papel (1-2 palavras)","mission":"Missão clara (1-2 frases)","personality":"Personalidade e tom (2-3 frases)","limitations":"O que evita (1 frase) ou null"}
Responda no mesmo idioma da descrição."""
            try:
                raw = call_groq(key["api_key"], [
                    {"role": "system", "content": sys_p},
                    {"role": "user", "content": f"Crie um agente para: {desc}"}
                ], max_tokens=400, temperature=0.9, json_mode=True)
                profile = json.loads(raw)
                increment_key(key["id"])
                self.send_json(profile)
            except Exception as e:
                self.send_json({"error": str(e)}, 502)

        # ── CHATS ───────────────────────────────────────────────
        elif p == "/chats":
            chats = load(CHATS_F, [])
            chat = {
                "id": new_id(chats), "title": body["title"],
                "agentId": body["agentId"], "messages": [],
                "created_at": datetime.now().isoformat(),
            }
            chats.append(chat); save(CHATS_F, chats)
            agents = load(AGENTS_F, [])
            agent = next((a for a in agents if a["id"] == chat["agentId"]), None)
            self.send_json({**chat, "agentName": agent["name"] if agent else None,
                            "messageCount": 0}, 201)

        elif m := re.fullmatch(r"/chats/(\d+)/messages", p):
            cid = int(m[1])
            chats = load(CHATS_F, [])
            agents = load(AGENTS_F, [])
            chat = next((c for c in chats if c["id"] == cid), None)
            if not chat: self.send_json({"error": "not found"}, 404); return
            agent = next((a for a in agents if a["id"] == chat["agentId"]), None)
            if not agent: self.send_json({"error": "agent not found"}, 404); return
            key = get_active_key()
            if not key: self.send_json({"error": "No active Groq key"}, 503); return
            content = body.get("content", "")
            chat["messages"].append({"role": "user", "content": content,
                                     "created_at": datetime.now().isoformat()})
            sys_p = f"You are {agent['name']}, a {agent['type']} agent.\nMission: {agent['mission']}\nPersonality: {agent['personality']}\n{('Limitations: '+agent['limitations']) if agent.get('limitations') else ''}\nRespond in the same language as the user."
            msgs = [{"role": "system", "content": sys_p}] + \
                   [{"role": m["role"], "content": m["content"]} for m in chat["messages"]]
            try:
                reply = call_groq(key["api_key"], msgs)
            except Exception as e:
                self.send_json({"error": str(e)}, 502); return
            ai_msg = {"role": "assistant", "content": reply, "created_at": datetime.now().isoformat()}
            chat["messages"].append(ai_msg)
            agent["runs"] = agent.get("runs", 0) + 1
            save(CHATS_F, chats); save(AGENTS_F, agents)
            increment_key(key["id"])
            self.send_json(ai_msg, 201)

        # Streaming endpoint
        elif m := re.fullmatch(r"/chats/(\d+)/messages/stream", p):
            cid = int(m[1])
            chats = load(CHATS_F, [])
            agents = load(AGENTS_F, [])
            chat = next((c for c in chats if c["id"] == cid), None)
            if not chat: self.send_json({"error": "not found"}, 404); return
            agent = next((a for a in agents if a["id"] == chat["agentId"]), None)
            if not agent: self.send_json({"error": "agent not found"}, 404); return
            key = get_active_key()
            if not key: self.send_json({"error": "No active Groq key"}, 503); return
            content = body.get("content", "")
            chat["messages"].append({"role": "user", "content": content,
                                     "created_at": datetime.now().isoformat()})
            sys_p = f"You are {agent['name']}, a {agent['type']} agent.\nMission: {agent['mission']}\nPersonality: {agent['personality']}\n{('Limitations: '+agent['limitations']) if agent.get('limitations') else ''}\nRespond in the same language as the user. Use markdown when helpful."
            msgs_hist = [{"role": "system", "content": sys_p}] + \
                        [{"role": mm["role"], "content": mm["content"]} for mm in chat["messages"]]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            full = ""
            try:
                import urllib.request as ur
                req = ur.Request(GROQ_URL,
                    data=json.dumps({"model": MODEL, "messages": msgs_hist,
                                     "max_tokens": 1024, "stream": True}).encode(),
                    headers={"Content-Type": "application/json",
                             "Authorization": f"Bearer {key['api_key']}"},
                    method="POST")
                with ur.urlopen(req, timeout=60) as resp:
                    for line in resp:
                        line = line.decode().strip()
                        if not line.startswith("data: "): continue
                        data_str = line[6:]
                        if data_str == "[DONE]": break
                        try:
                            chunk = json.loads(data_str)
                            delta = chunk["choices"][0]["delta"].get("content", "")
                            if delta:
                                full += delta
                                sse = f"data: {json.dumps({'delta': delta})}\n\n"
                                self.wfile.write(sse.encode())
                                self.wfile.flush()
                        except: pass
            except Exception as e:
                self.wfile.write(f"data: {json.dumps({'error': str(e)})}\n\n".encode())
                self.wfile.flush()
            ai_msg = {"role": "assistant", "content": full or "...",
                      "created_at": datetime.now().isoformat()}
            chat["messages"].append(ai_msg)
            agent["runs"] = agent.get("runs", 0) + 1
            save(CHATS_F, chats); save(AGENTS_F, agents)
            increment_key(key["id"])
            done_evt = f"data: {json.dumps({'done': True, 'content': full})}\n\n"
            self.wfile.write(done_evt.encode())
            self.wfile.flush()

        # ── KEYS ────────────────────────────────────────────────
        elif p == "/groqkeys":
            keys = load(KEYS_F, [])
            k = {"id": new_id(keys), "label": body["label"],
                 "api_key": body["apiKey"], "active": True,
                 "usage_count": 0, "last_used_at": None,
                 "created_at": datetime.now().isoformat()}
            keys.append(k); save(KEYS_F, keys)
            self.send_json({**k, "maskedKey": k["api_key"][:8]+"..."+k["api_key"][-4:],
                            "usageCount": 0}, 201)

        # ── GOALS ───────────────────────────────────────────────
        elif p == "/goals":
            goals = load(GOALS_F, [])
            g = {"id": new_id(goals), "title": body["title"],
                 "description": body.get("description"), "category": body.get("category"),
                 "progress": 0, "completed": False, "created_at": datetime.now().isoformat()}
            goals.append(g); save(GOALS_F, goals)
            self.send_json(g, 201)

        # ── GENESIS ─────────────────────────────────────────────
        elif p == "/genesis":
            instructions = body.get("instructions", "")
            title = body.get("title", instructions[:40])
            key = get_active_key()
            if not key: self.send_json({"error": "No active Groq key"}, 503); return
            agents = load(AGENTS_F, [])
            agent = next((a for a in agents if a["id"] == body.get("agentId")), None)
            sys_p = f"You are {agent['name']}. {agent['personality']}" if agent else \
                "You are an expert software architect and developer. Generate complete, working code."
            attached = body.get("attachedFiles", [])
            ctx = "\n\n".join([f"=== {f['name']} ===\n{f['content'][:3000]}" for f in attached])
            usr_msg = (f"Context files:\n{ctx}\n\n" if ctx else "") + \
                      f"Task: {instructions}\n\nProvide complete files in <file name=\"...\">content</file> format."
            try:
                raw = call_groq(key["api_key"],
                                [{"role": "system", "content": sys_p},
                                 {"role": "user", "content": usr_msg}],
                                max_tokens=4096, temperature=0.3)
            except Exception as e:
                self.send_json({"error": str(e)}, 502); return
            files = parse_genesis_files(raw)
            # Save files to disk
            proj_dir = BASE_DIR / "projects" / re.sub(r'[^\w-]', '_', title)[:40]
            proj_dir.mkdir(parents=True, exist_ok=True)
            for f in files:
                try:
                    (proj_dir / f["filename"]).write_text(f["content"], "utf-8")
                except: pass
            run = {"id": int(time.time()), "title": title, "files": files,
                   "created_at": datetime.now().isoformat()}
            runs = load(GENESIS_F, [])
            runs.insert(0, run); save(GENESIS_F, runs[:50])
            increment_key(key["id"])
            self.send_json(run, 201)

        # ── PANEL ───────────────────────────────────────────────
        elif p == "/panel":
            panels = load(PANELS_F, [])
            pnl = {"id": new_id(panels), "title": body["title"],
                   "agent_ids": body["agent_ids"], "agent_names": body.get("agent_names", []),
                   "messages": [], "created_at": datetime.now().isoformat()}
            panels.insert(0, pnl); save(PANELS_F, panels)
            self.send_json(pnl, 201)

        elif m := re.fullmatch(r"/panel/(\d+)/messages", p):
            pid = int(m[1])
            panels = load(PANELS_F, [])
            agents_all = load(AGENTS_F, [])
            pnl = next((x for x in panels if x["id"] == pid), None)
            if not pnl: self.send_json({"error": "not found"}, 404); return
            key = get_active_key()
            if not key: self.send_json({"error": "No active Groq key"}, 503); return
            content = body.get("content", "")
            user_msg = {"role": "user", "content": content, "agent_id": None, "agent_name": None,
                        "color_idx": None, "created_at": datetime.now().isoformat()}
            pnl["messages"].append(user_msg)
            # History (user messages only)
            history = [{"role": "user", "content": m["content"]}
                       for m in pnl["messages"][:-1] if m["role"] == "user"]
            agent_msgs = []
            for idx, aid in enumerate(pnl["agent_ids"]):
                agent = next((a for a in agents_all if a["id"] == aid), None)
                if not agent: continue
                aname = agent["name"]
                sys_p = f"You are {aname}, a {agent['type']} agent.\nMission: {agent['mission']}\nPersonality: {agent['personality']}\n{('Limitations: '+agent['limitations']) if agent.get('limitations') else ''}\nYou are in a panel with other AI agents. Give your unique perspective. Be concise (2-3 paragraphs). Respond in the same language as the user."
                try:
                    reply = call_groq(key["api_key"],
                                      [{"role": "system", "content": sys_p}] + history +
                                      [{"role": "user", "content": content}],
                                      max_tokens=512, temperature=0.8)
                    amsg = {"role": "assistant", "content": reply, "agent_id": aid,
                            "agent_name": aname, "color_idx": idx,
                            "created_at": datetime.now().isoformat()}
                    pnl["messages"].append(amsg)
                    agent_msgs.append(amsg)
                    agent["runs"] = agent.get("runs", 0) + 1
                except Exception as e:
                    amsg = {"role": "assistant", "content": f"Erro: {e}", "agent_id": aid,
                            "agent_name": aname, "color_idx": idx,
                            "created_at": datetime.now().isoformat()}
                    pnl["messages"].append(amsg)
                    agent_msgs.append(amsg)
            save(PANELS_F, panels)
            save(AGENTS_F, agents_all)
            increment_key(key["id"], max(1, len(agent_msgs)))
            self.send_json({"user_message": user_msg, "agent_messages": agent_msgs}, 201)

        elif p == "/panel/compare":
            prompt = body.get("prompt", "")
            agent_ids = body.get("agent_ids", [])
            if not prompt or not agent_ids:
                self.send_json({"error": "prompt and agent_ids required"}, 400); return
            key = get_active_key()
            if not key: self.send_json({"error": "No active Groq key"}, 503); return
            agents_all = load(AGENTS_F, [])
            results = []
            for aid in agent_ids:
                agent = next((a for a in agents_all if a["id"] == aid), None)
                if not agent: continue
                sys_p = f"You are {agent['name']}, a {agent['type']} agent.\nMission: {agent['mission']}\nPersonality: {agent['personality']}\nGive your unique perspective on the question. Be specific and concise (2-3 paragraphs). Respond in the same language as the user."
                try:
                    reply = call_groq(key["api_key"],
                                      [{"role": "system", "content": sys_p},
                                       {"role": "user", "content": prompt}],
                                      max_tokens=512, temperature=0.85)
                    results.append({"agent_id": aid, "agent_name": agent["name"],
                                    "agent_type": agent["type"], "content": reply})
                except Exception as e:
                    results.append({"agent_id": aid, "agent_name": agent["name"],
                                    "agent_type": agent["type"], "content": f"Erro: {e}"})
            increment_key(key["id"], max(1, len(results)))
            self.send_json(results)

        # ── INSIGHTS ────────────────────────────────────────────
        elif p == "/insights/generate":
            key = get_active_key()
            if not key: self.send_json({"error": "No active Groq key"}, 503); return
            agents_all = load(AGENTS_F, [])
            chats_all = load(CHATS_F, [])
            goals_all = load(GOALS_F, [])
            # Collect all user messages
            all_msgs = []
            for c in chats_all:
                for mm in c.get("messages", []):
                    if mm["role"] == "user":
                        all_msgs.append(mm["content"])
            total_msgs = sum(len(c.get("messages", [])) for c in chats_all)
            # Build context snapshot
            ctx_snapshot = {
                "generated_at": datetime.now().isoformat(),
                "stats": {
                    "total_conversations": len(chats_all),
                    "total_messages": total_msgs,
                    "total_goals": len(goals_all),
                    "completed_goals": sum(1 for g in goals_all if g.get("completed")),
                    "active_agents": sum(1 for a in agents_all if a.get("active")),
                },
                "agents_used": [
                    {"name": a["name"], "type": a["type"], "mission": a["mission"],
                     "personality": a["personality"], "total_interactions": a.get("runs", 0)}
                    for a in sorted(agents_all, key=lambda x: x.get("runs", 0), reverse=True)
                ],
                "goals": [
                    {"title": g["title"], "description": g.get("description"),
                     "category": g.get("category"), "progress_percent": g.get("progress", 0),
                     "completed": g.get("completed", False)}
                    for g in goals_all
                ],
                "recent_conversation_samples": [
                    {"message": msg[:200]} for msg in all_msgs[-30:]
                ],
            }
            sys_p = """Você é um psicólogo analítico e profiler comportamental de alto nível.
Analise dados de uso de um sistema de IA pessoal e gere um perfil psicológico profundo.
Retorne APENAS JSON com esta estrutura:
{
  "archetype": "Nome criativo do arquétipo (ex: O Construtor Curioso)",
  "resembles": ["Pessoa famosa 1", "Pessoa 2", "Pessoa 3"],
  "resembles_reasons": ["Por que se parece com pessoa 1 (1 frase)", "Razão 2", "Razão 3"],
  "patterns": ["Padrão comportamental 1", "Padrão 2", "Padrão 3", "Padrão 4"],
  "strengths": ["Força 1", "Força 2", "Força 3"],
  "areas_of_growth": ["Área 1", "Área 2"],
  "summary": "Análise narrativa profunda em 4-5 frases. Mencione o que o usuário busca, como pensa, e o que seus padrões revelam sobre suas motivações."
}
Responda em português. Seja profundo, específico, não genérico."""
            usr_p = f"""Dados do usuário:

AGENTES USADOS:
{chr(10).join(f"{a['name']} ({a['type']}) — {a['total_interactions']} interações. Missão: {a['mission']}" for a in ctx_snapshot['agents_used']) or 'Nenhum ainda'}

METAS:
{chr(10).join(f"[{g['progress_percent']}%] {g['title']}{' (concluída)' if g['completed'] else ''}" for g in ctx_snapshot['goals']) or 'Nenhuma meta'}

MENSAGENS RECENTES (amostra):
{chr(10).join(f'{i+1}. "{m["message"]}"' for i,m in enumerate(ctx_snapshot['recent_conversation_samples'][-25:])) or 'Nenhuma conversa ainda'}

ESTATÍSTICAS:
- Conversas: {ctx_snapshot['stats']['total_conversations']}
- Mensagens enviadas: {ctx_snapshot['stats']['total_messages']}
- Metas: {ctx_snapshot['stats']['total_goals']} ({ctx_snapshot['stats']['completed_goals']} concluídas)"""
            try:
                raw = call_groq(key["api_key"],
                                [{"role": "system", "content": sys_p},
                                 {"role": "user", "content": usr_p}],
                                max_tokens=1200, temperature=0.85, json_mode=True)
                parsed = json.loads(raw)
            except Exception as e:
                self.send_json({"error": str(e)}, 502); return
            insight = {
                "id": int(time.time()),
                "archetype": parsed.get("archetype", "Perfil em construção"),
                "resembles": parsed.get("resembles", []),
                "resembles_reasons": parsed.get("resembles_reasons", []),
                "patterns": parsed.get("patterns", []),
                "strengths": parsed.get("strengths", []),
                "areas_of_growth": parsed.get("areas_of_growth", []),
                "summary": parsed.get("summary", ""),
                "created_at": datetime.now().isoformat(),
            }
            # Save to insights list
            insights = load(INSIGHTS_F, [])
            insights.insert(0, insight)
            save(INSIGHTS_F, insights[:50])
            # Save full log file to disk
            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            log_filename = f"insight-{timestamp}.json"
            log_path = INSIGHTS_LOG_DIR / log_filename
            log_entry = {
                "schema_version": "2.0",
                "generated_at": insight["created_at"],
                "instructions_for_ai": (
                    "Este arquivo é um registro de análise comportamental gerado automaticamente pelo WonderEvolution. "
                    "O campo 'analysis' contém insights psicológicos gerados por IA sobre o usuário. "
                    "O campo 'context' contém dados brutos de uso: conversas, metas, agentes, amostras de mensagens. "
                    "Use este arquivo para entender padrões do usuário ao longo do tempo. "
                    "Compare múltiplos arquivos desta pasta em ordem cronológica para análise de evolução. "
                    "Campos importantes: archetype (quem o usuário é), resembles (com quem se parece), "
                    "resembles_reasons (por que se parece), patterns (padrões de comportamento), "
                    "strengths (forças), areas_of_growth (onde pode crescer), summary (análise narrativa)."
                ),
                "analysis": insight,
                "context": ctx_snapshot,
                "files_in_series": {
                    "description": "Esta pasta contém múltiplos arquivos de insight ordenados por timestamp.",
                    "comparison_note": "Para análise longitudinal, leia todos os arquivos em ordem cronológica.",
                    "storage_path": str(INSIGHTS_LOG_DIR),
                },
            }
            try:
                log_path.write_text(json.dumps(log_entry, ensure_ascii=False, indent=2,
                                               default=str), "utf-8")
                insight["log_path"] = str(log_path)
            except Exception as e:
                insight["log_path"] = f"Erro ao salvar: {e}"
            increment_key(key["id"])
            self.send_json(insight, 201)

        else:
            self.send_json({"error": "not found"}, 404)

    def do_PATCH(self):
        parsed = urlparse(self.path)
        p = parsed.path.rstrip("/")[4:]  # strip /api
        body = self.read_body()

        if m := re.fullmatch(r"/agents/(\d+)", p):
            aids = int(m[1]); agents = load(AGENTS_F, [])
            for a in agents:
                if a["id"] == aids:
                    a.update({k: v for k, v in body.items() if k in ("name","type","mission","personality","limitations","active")})
            save(AGENTS_F, agents)
            self.send_json(next((a for a in agents if a["id"] == aids), {}))

        elif m := re.fullmatch(r"/groqkeys/(\d+)", p):
            kid = int(m[1]); keys = load(KEYS_F, [])
            for k in keys:
                if k["id"] == kid:
                    if "active" in body: k["active"] = body["active"]
            save(KEYS_F, keys)
            self.send_json(next((k for k in keys if k["id"] == kid), {}))

        elif m := re.fullmatch(r"/goals/(\d+)", p):
            gid = int(m[1]); goals = load(GOALS_F, [])
            for g in goals:
                if g["id"] == gid:
                    for k in ("title","description","category","progress","completed"):
                        if k in body: g[k] = body[k]
            save(GOALS_F, goals)
            self.send_json(next((g for g in goals if g["id"] == gid), {}))
        else:
            self.send_json({"error": "not found"}, 404)

    def do_DELETE(self):
        p = urlparse(self.path).path.rstrip("/")[4:]

        if m := re.fullmatch(r"/agents/(\d+)", p):
            aids = int(m[1]); agents = load(AGENTS_F, [])
            save(AGENTS_F, [a for a in agents if a["id"] != aids])
            self.send_no_content()

        elif m := re.fullmatch(r"/chats/(\d+)", p):
            cid = int(m[1]); chats = load(CHATS_F, [])
            save(CHATS_F, [c for c in chats if c["id"] != cid])
            self.send_no_content()

        elif m := re.fullmatch(r"/groqkeys/(\d+)", p):
            kid = int(m[1])
            save(KEYS_F, [k for k in load(KEYS_F, []) if k["id"] != kid])
            self.send_no_content()

        elif m := re.fullmatch(r"/goals/(\d+)", p):
            gid = int(m[1])
            save(GOALS_F, [g for g in load(GOALS_F, []) if g["id"] != gid])
            self.send_no_content()

        elif m := re.fullmatch(r"/panel/(\d+)", p):
            pid = int(m[1])
            save(PANELS_F, [x for x in load(PANELS_F, []) if x["id"] != pid])
            self.send_no_content()

        elif m := re.fullmatch(r"/insights/(\d+)", p):
            iid = int(m[1])
            save(INSIGHTS_F, [x for x in load(INSIGHTS_F, []) if x["id"] != iid])
            self.send_no_content()
        else:
            self.send_json({"error": "not found"}, 404)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PATCH,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


# ── MAIN ──────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()

    init_data()

    storage_type = "Android" if str(EXPORT_BASE).startswith("/storage") else "local"

    print(f"""
╔══════════════════════════════════════════════════════╗
║  WonderEvolution v2.0                               ║
╠══════════════════════════════════════════════════════╣
║  URL:      http://localhost:{args.port:<25}║
║  Dados:    {str(DATA_DIR):<43}║
║  Logs:     {str(INSIGHTS_LOG_DIR):<43}║
║  Storage:  {storage_type:<43}║
╚══════════════════════════════════════════════════════╝
Ctrl+C para parar.
""")

    server = HTTPServer(("0.0.0.0", args.port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")

if __name__ == "__main__":
    main()
