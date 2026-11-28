"""
AngryShopper scrape dashboard — live visual progress + manual trigger.

Runs on port 8080. Set DASHBOARD_TOKEN in .env to protect the trigger.
"""

import json
import os
import subprocess
import time
from datetime import datetime, timezone
from dotenv import load_dotenv
from flask import Flask, Response, abort, jsonify, render_template_string, request
from supabase import create_client

load_dotenv()

app = Flask(__name__)
db    = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
TOKEN = os.environ.get("DASHBOARD_TOKEN", "angry-shopper")

LOG_PATH          = "/var/log/angry-shopper/scraper.log"
METRO_LOG_PATH    = "/var/log/angry-shopper/metro.log"
PHASE_B_LOG       = "/var/log/angry-shopper/phase_b.log"
STATUS_PATH       = "/var/log/angry-shopper/status.json"
METRO_STATUS_PATH = "/var/log/angry-shopper/metro_status.json"

# ── template ──────────────────────────────────────────────────────────────────

PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>AngryShopper Scraper</title>
  <style>
    *{box-sizing:border-box;margin:0;padding:0}
    body{font-family:system-ui,-apple-system,sans-serif;background:#f0f0f0;color:#1a1a1a;padding:28px 24px;max-width:960px;margin:0 auto}
    h1{font-size:1.25rem;font-weight:700;margin-bottom:20px;letter-spacing:-.01em}
    h2{font-size:.8rem;font-weight:700;text-transform:uppercase;letter-spacing:.08em;color:#888;margin:24px 0 10px}

    /* ── trigger ── */
    .actions{display:flex;align-items:center;gap:12px;margin-bottom:24px}
    button{background:#111;color:#fff;border:none;padding:9px 20px;border-radius:8px;font-size:.9rem;font-weight:500;cursor:pointer;transition:background .15s}
    button:hover{background:#333}
    button:disabled{background:#999;cursor:not-allowed}
    #msg{font-size:.85rem;color:#666}

    /* ── live progress ── */
    #live{background:#fff;border:1px solid #e0e0e0;border-radius:12px;padding:20px 24px;margin-bottom:12px}
    #live.idle{opacity:.5}
    .prog-row{margin-bottom:14px}
    .prog-header{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:5px}
    .prog-label{font-size:.78rem;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:#888}
    .prog-name{font-size:.92rem;font-weight:500;color:#111;max-width:560px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .prog-count{font-size:.78rem;color:#888;white-space:nowrap;margin-left:8px}
    .bar-track{height:8px;background:#f0f0f0;border-radius:4px;overflow:hidden}
    .bar-fill{height:100%;background:#111;border-radius:4px;transition:width .6s ease}
    .bar-fill.overall{background:#111}

    /* ── vendor rows ── */
    .vendor-row{display:flex;align-items:center;gap:12px;margin-bottom:12px;padding:10px 12px;background:#fafafa;border:1px solid #ebebeb;border-radius:10px}
    .vendor-logo{width:52px;height:32px;object-fit:contain;flex-shrink:0;border-radius:4px}
    .vendor-info{flex:1;min-width:0}
    .vendor-name-row{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:5px}
    .vendor-name-text{font-size:.85rem;font-weight:600;color:#111}
    .vendor-stats{font-size:.75rem;color:#888;white-space:nowrap;margin-left:8px}
    .vendor-bar-track{height:6px;background:#eee;border-radius:3px;overflow:hidden}
    .vendor-bar-fill{height:100%;border-radius:3px;transition:width .6s ease}

    /* ── current product ── */
    #product-card{display:none;align-items:center;gap:16px;background:#f8f8f8;border:1px solid #e8e8e8;border-radius:10px;padding:14px 18px;margin-top:16px}
    #product-img{width:64px;height:64px;object-fit:contain;border-radius:8px;background:#fff;border:1px solid #eee;flex-shrink:0}
    #product-img.hidden{display:none}
    .product-info{}
    #product-title{font-size:.95rem;font-weight:600;margin-bottom:4px}
    #product-meta{font-size:.8rem;color:#888}

    /* ── stats strip ── */
    .stats{display:flex;gap:20px;margin-top:16px;padding-top:14px;border-top:1px solid #f0f0f0}
    .stat{text-align:center}
    .stat-val{font-size:1.3rem;font-weight:700;color:#111;line-height:1}
    .stat-lbl{font-size:.7rem;color:#aaa;text-transform:uppercase;letter-spacing:.05em;margin-top:3px}

    /* ── db summary ── */
    .summary-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-bottom:24px}
    .sum-card{background:#fff;border:1px solid #e2e2e2;border-radius:10px;padding:14px 16px;text-align:center}
    .sum-val{font-size:1.4rem;font-weight:700;color:#111;line-height:1;margin-bottom:4px}
    .sum-lbl{font-size:.7rem;color:#aaa;text-transform:uppercase;letter-spacing:.05em}
    .sum-sub{font-size:.72rem;color:#bbb;margin-top:2px}

    /* ── scraper section headers ── */
    .scraper-h{display:flex;align-items:center;gap:10px;margin:24px 0 10px}
    .scraper-badge{display:flex;align-items:center;gap:6px;padding:3px 10px 3px 6px;border-radius:20px;font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.06em}
    .scraper-badge img{width:24px;height:18px;object-fit:contain;border-radius:3px}

    /* ── run history ── */
    .card{background:#fff;border:1px solid #e2e2e2;border-radius:10px;padding:16px 20px;margin-bottom:8px}
    .row{display:flex;align-items:center;gap:14px}
    .badge{padding:3px 10px;border-radius:12px;font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em;white-space:nowrap}
    .done   {background:#d1fae5;color:#065f46}
    .running{background:#fef3c7;color:#92400e}
    .error  {background:#fee2e2;color:#991b1b}
    .meta{flex:1;font-size:.84rem;color:#666;line-height:1.6}
    .count{font-size:.95rem;font-weight:600;white-space:nowrap}
    #runs-overflow{display:none}
    #show-more-btn{background:none;border:1px solid #ddd;color:#666;padding:7px 16px;border-radius:8px;font-size:.82rem;cursor:pointer;width:100%;margin-top:4px;transition:background .15s}
    #show-more-btn:hover{background:#f5f5f5}

    /* ── log ── */
    #log{background:#0f172a;color:#94a3b8;font-family:'SF Mono',monospace;font-size:.72rem;line-height:1.5;padding:14px 16px;border-radius:10px;height:240px;overflow-y:auto;white-space:pre-wrap;word-break:break-all}
    .INFO {color:#67e8f9}.ERROR{color:#f87171}.WARN{color:#fbbf24}
  </style>
</head>
<body>
<h1>&#127826; AngryShopper — Scraper</h1>

<!-- DB summary -->
<div class="summary-grid">
  <div class="sum-card">
    <div class="sum-val">{{ "{:,}".format(summary.talabat_products) }}</div>
    <div class="sum-lbl">Talabat Products</div>
    <div class="sum-sub">5 vendors</div>
  </div>
  <div class="sum-card">
    <div class="sum-val">{{ "{:,}".format(summary.metro_products) }}</div>
    <div class="sum-lbl">Metro Products</div>
    <div class="sum-sub">26 categories</div>
  </div>
  <div class="sum-card">
    <div class="sum-val">{{ "{:,}".format(summary.price_rows) }}</div>
    <div class="sum-lbl">Price Records</div>
    <div class="sum-sub">across all runs</div>
  </div>
  <div class="sum-card">
    <div class="sum-val">{{ "{:,}".format(summary.links) }}</div>
    <div class="sum-lbl">Linked Products</div>
    <div class="sum-sub">cross-store matches</div>
  </div>
  <div class="sum-card">
    <div class="sum-val" style="font-size:1rem">{{ summary.last_scrape }}</div>
    <div class="sum-lbl">Last Scrape</div>
  </div>
</div>

<div class="actions">
  <button id="btn" onclick="trigger()">&#9654;&nbsp; Start Full Scrape</button>
  <span id="msg"></span>
</div>

<!-- Talabat scraper progress -->
<div class="scraper-h">
  <span class="scraper-badge" style="background:#fff3ed;color:#c2410c">
    <img id="talabat-logo-h" src="" alt="Talabat" style="display:none">
    <span>Talabat Scraper</span>
  </span>
</div>
<div id="live" class="idle">
  <!-- overall bar -->
  <div class="prog-row" id="overall-row">
    <div class="prog-header">
      <span class="prog-label">Overall</span>
      <div style="display:flex;align-items:baseline;gap:4px;flex:1;margin-left:12px;min-width:0">
        <span class="prog-name" id="vendor-name">—</span>
        <span class="prog-count" id="vendor-count"></span>
      </div>
    </div>
    <div class="bar-track"><div class="bar-fill overall" id="vendor-bar" style="width:0%;background:#F26722"></div></div>
  </div>

  <!-- per-vendor rows injected here -->
  <div id="vendor-rows"></div>

  <!-- current product -->
  <div id="product-card">
    <img id="product-img" src="" alt="">
    <div class="product-info">
      <div id="product-title">—</div>
      <div id="product-meta"></div>
    </div>
  </div>

  <!-- stats strip -->
  <div class="stats">
    <div class="stat"><div class="stat-val" id="s-products">—</div><div class="stat-lbl">Prices</div></div>
    <div class="stat"><div class="stat-val" id="s-prices">—</div><div class="stat-lbl">Complete</div></div>
    <div class="stat"><div class="stat-val" id="s-rate">—</div><div class="stat-lbl">Per min</div></div>
    <div class="stat"><div class="stat-val" id="s-elapsed">—</div><div class="stat-lbl">Elapsed</div></div>
  </div>
</div>

<!-- Metro direct progress -->
<div class="scraper-h">
  <span class="scraper-badge" style="background:#fff1f2;color:#be123c">
    <span style="width:24px;height:18px;background:#1e3a8a;border-radius:3px;display:flex;align-items:center;justify-content:center;font-size:.6rem;font-weight:900;color:#fff;letter-spacing:-.5px;flex-shrink:0">M</span>
    <span>Metro Direct Scraper</span>
  </span>
</div>
<div id="metro-live" class="idle" style="background:#fff;border:1px solid #e0e0e0;border-radius:12px;padding:20px 24px;margin-bottom:12px">
  <div class="prog-row">
    <div class="prog-header">
      <span class="prog-label">Metro</span>
      <div style="display:flex;align-items:baseline;gap:4px;flex:1;margin-left:12px;min-width:0">
        <span class="prog-name" id="metro-cat-name">—</span>
        <span class="prog-count" id="metro-cat-count"></span>
      </div>
    </div>
    <div class="bar-track"><div class="bar-fill" id="metro-overall-bar" style="width:0%;background:#e11d48"></div></div>
  </div>
  <div id="metro-cat-rows"></div>
  <div class="stats">
    <div class="stat"><div class="stat-val" id="metro-s-prices">—</div><div class="stat-lbl">Prices</div></div>
    <div class="stat"><div class="stat-val" id="metro-s-new">—</div><div class="stat-lbl">New Products</div></div>
    <div class="stat"><div class="stat-val" id="metro-s-cats">—</div><div class="stat-lbl">Categories</div></div>
    <div class="stat"><div class="stat-val" id="metro-s-elapsed">—</div><div class="stat-lbl">Elapsed</div></div>
  </div>
</div>

<!-- run history -->
<h2>Recent Runs</h2>
{% if not runs %}
  <div class="card" style="color:#aaa;font-size:.88rem">No scrape runs yet.</div>
{% endif %}
{% for r in runs %}
<div class="card{% if loop.index > 3 %} runs-extra" style="display:none{% endif %}">
  <div class="row">
    <span class="badge {{ r.status }}">{{ r.status }}</span>
    <div class="meta">
      <div>{{ r.started_fmt }}</div>
      {% if r.finished_at %}
        <div>Finished {{ r.finished_fmt }}{% if r.duration_min %} &nbsp;·&nbsp; {{ r.duration_min }} min{% endif %}</div>
      {% elif r.status == 'done' %}
        <div style="color:#888">Completed</div>
      {% else %}
        <div style="color:#f59e0b">In progress…</div>
      {% endif %}
    </div>
    <span class="count">{{ "{:,}".format(r.price_count) }} prices</span>
  </div>
</div>
{% endfor %}
{% if runs|length > 3 %}
<button id="show-more-btn" onclick="showMoreRuns()">Show {{ runs|length - 3 }} older runs</button>
{% endif %}

<h2>Live Log</h2>
<div id="log">connecting…</div>

<script>
const TOKEN = {{ token|tojson }};

const VENDOR_META = {
  'Talabat Mart': { color: '#F26722', logo: 'data:image/png;base64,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' },
  'Kheir Zaman': { color: '#5BBD2A', logo: 'data:image/png;base64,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' },
  'Gourmet': { color: '#3a3a3a', logo: 'data:image/png;base64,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' },
  'Metro': { color: '#1E3C78', logo: 'data:image/png;base64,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' },
  'Spinneys': { color: '#2D6A4F', logo: 'data:image/png;base64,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' },
};

// ── trigger ──────────────────────────────────────────────────────────────────
async function trigger() {
  const btn = document.getElementById('btn');
  const msg = document.getElementById('msg');
  btn.disabled = true;
  msg.textContent = 'Starting…';
  try {
    const r = await fetch('/trigger', { method:'POST', headers:{'X-Token': TOKEN} });
    const d = await r.json();
    msg.textContent = d.message;
    if (d.started) setTimeout(() => location.reload(), 2500);
    else btn.disabled = false;
  } catch(e) {
    msg.textContent = 'Request failed.';
    btn.disabled = false;
  }
}

// ── run history expand ────────────────────────────────────────────────────────
function showMoreRuns() {
  document.querySelectorAll('.runs-extra').forEach(el => el.style.display = '');
  const btn = document.getElementById('show-more-btn');
  if (btn) btn.style.display = 'none';
}

// ── Wire Talabat logo into header once VENDOR_META is available ───────────────
(function() {
  const logo = (VENDOR_META['Talabat Mart'] || {}).logo;
  if (logo) {
    const img = document.getElementById('talabat-logo-h');
    if (img) { img.src = logo; img.style.display = ''; }
  }
})();

// ── helpers ───────────────────────────────────────────────────────────────────
function fmt(n) { return n != null ? Number(n).toLocaleString() : '—'; }
function fmtMin(s) {
  if (s == null) return '—';
  const m = Math.floor(s / 60), sec = s % 60;
  return m > 0 ? `${m}m ${sec}s` : `${sec}s`;
}

function vendorRow(name, v, isPhaseB) {
  const meta = VENDOR_META[name] || {};
  const color = meta.color || '#2563eb';
  const logo  = meta.logo  || '';
  const done    = isPhaseB ? (v.checked ?? 0) : (v.done ?? 0);
  const total   = v.total ?? 0;
  const pct     = total ? done / total * 100 : 0;
  const statsHtml = isPhaseB
    ? `${fmt(v.found)} found / ${fmt(done)} checked (${v.pct ?? 0}%)`
    : `${fmt(v.found)} prices · ${fmt(v.unavailable??0)} unavail · ${fmt(done)}/${fmt(total)}`;
  const logoHtml = logo
    ? `<img class="vendor-logo" src="${logo}" alt="${name}">`
    : `<div class="vendor-logo" style="background:#eee;border-radius:4px;display:flex;align-items:center;justify-content:center;font-size:.65rem;font-weight:700;color:#999">${name.slice(0,2)}</div>`;
  return `<div class="vendor-row">
    ${logoHtml}
    <div class="vendor-info">
      <div class="vendor-name-row">
        <span class="vendor-name-text">${name}</span>
        <span class="vendor-stats">${statsHtml}</span>
      </div>
      <div class="vendor-bar-track">
        <div class="vendor-bar-fill" style="width:${Math.min(pct,100)}%;background:${color}"></div>
      </div>
    </div>
  </div>`;
}

function renderPhaseA(s) {
  const t = s.totals || {};
  const pct    = t.total ? t.done / t.total * 100 : 0;
  const isDone = pct >= 100;

  document.getElementById('vendor-bar').style.width = Math.min(pct, 100) + '%';

  if (isDone) {
    document.getElementById('vendor-name').textContent  = '✓ Complete — all vendors';
    document.getElementById('vendor-count').textContent = `${fmt(t.found)} prices · ${fmtMin(t.elapsed_s)}`;
    document.getElementById('vendor-rows').innerHTML    = '';
    document.getElementById('product-card').style.display = 'none';
  } else {
    document.getElementById('vendor-name').textContent  = 'Price Refresh — all vendors';
    document.getElementById('vendor-count').textContent = `${fmt(t.done)} / ${fmt(t.total)} (${t.pct ?? 0}%)`;
    const vendors = s.vendors || {};
    document.getElementById('vendor-rows').innerHTML =
      Object.entries(vendors).map(([name, v]) => vendorRow(name, v, false)).join('');
  }

  document.getElementById('s-products').textContent = fmt(t.found);
  document.getElementById('s-prices').textContent   = (t.pct ?? 0) + '%';
  document.getElementById('s-rate').textContent     = isDone ? '—' : (t.rate_per_min != null ? t.rate_per_min : '—');
  document.getElementById('s-elapsed').textContent  = fmtMin(t.elapsed_s);
  document.querySelectorAll('.stat-lbl')[0].textContent = 'Prices';
  document.querySelectorAll('.stat-lbl')[1].textContent = 'Complete';
}

function renderPhaseB(s) {
  const t = s.totals || {};
  const overallPct = t.total ? t.checked / t.total * 100 : 0;
  const isDone     = overallPct >= 100;

  document.getElementById('vendor-bar').style.width = Math.min(overallPct, 100) + '%';

  if (isDone) {
    document.getElementById('vendor-name').textContent  = '✓ Complete — cross-vendor check';
    document.getElementById('vendor-count').textContent = `${fmt(t.found)} matched · ${fmtMin(t.elapsed_s)}`;
    document.getElementById('vendor-rows').innerHTML    = '';
  } else {
    document.getElementById('vendor-name').textContent  = 'Phase B — Cross-vendor price check';
    document.getElementById('vendor-count').textContent = `${fmt(t.checked)} / ${fmt(t.total)} checked  ·  ${t.match_pct ?? 0}% match`;
    const vendors = s.vendors || {};
    document.getElementById('vendor-rows').innerHTML =
      Object.entries(vendors).map(([name, v]) => vendorRow(name, v, true)).join('');
  }

  document.getElementById('s-products').textContent = fmt(t.found);
  document.getElementById('s-prices').textContent   = (t.match_pct ?? 0) + '%';
  document.getElementById('s-rate').textContent     = '—';
  document.getElementById('s-elapsed').textContent  = fmtMin(t.elapsed_s);
  document.querySelectorAll('.stat-lbl')[0].textContent = 'Found';
  document.querySelectorAll('.stat-lbl')[1].textContent = 'Match %';
}

async function pollStatus() {
  try {
    const r = await fetch('/status');
    if (!r.ok) return;
    const s = await r.json();
    if (!s || !s.run_id) return;

    document.getElementById('live').classList.remove('idle');

    if (s.phase && s.phase.startsWith('B')) {
      renderPhaseB(s);
    } else {
      renderPhaseA(s);
    }

    // Current product (both phases)
    const cp = s.current_product;
    if (cp && cp.title) {
      const card = document.getElementById('product-card');
      card.style.display = 'flex';
      document.getElementById('product-title').textContent = cp.title || '—';
      const img = document.getElementById('product-img');
      if (cp.image_url) { img.src = cp.image_url; img.classList.remove('hidden'); }
      else { img.classList.add('hidden'); }
    }

  } catch(e) {}
}

setInterval(pollStatus, 2000);
pollStatus();

// ── Metro direct progress ──────────────────────────────────────────────────────
function renderMetro(s) {
  const t      = s.totals || {};
  const pct    = t.pct ?? 0;
  const isDone = s.phase === 'done';

  document.getElementById('metro-overall-bar').style.width = Math.min(pct, 100) + '%';

  if (isDone) {
    // Compact summary — no category rows
    document.getElementById('metro-cat-name').textContent  = '✓ Complete';
    document.getElementById('metro-cat-count').textContent =
      `${s.categories_total ?? 0} categories · ${fmt(t.products_found)} prices · ${fmtMin(t.elapsed_s)}`;
    document.getElementById('metro-cat-rows').innerHTML = '';
  } else {
    // Running — show overall label + one row per in-flight / upcoming category
    const cur = s.current_category;
    document.getElementById('metro-cat-name').textContent  = cur || 'Starting…';
    document.getElementById('metro-cat-count').textContent =
      `${s.categories_done ?? 0} / ${s.categories_total ?? 0} categories · ${pct}%`;

    const cats = s.categories || {};
    document.getElementById('metro-cat-rows').innerHTML = Object.entries(cats).map(([name, c]) => {
      const p          = c.pages_total ? c.pages_done / c.pages_total * 100 : 0;
      const isCurrent  = name === cur;
      const icon       = c.done ? '✓' : (isCurrent ? '⟳' : '·');
      const iconBg     = c.done ? '#d1fae5' : (isCurrent ? '#fef3c7' : '#f0f0f0');
      const iconColor  = c.done ? '#065f46' : (isCurrent ? '#92400e' : '#999');
      return `<div class="vendor-row" style="opacity:${c.done ? 0.45 : 1}">
        <div style="width:52px;height:32px;background:${iconBg};border-radius:4px;display:flex;align-items:center;justify-content:center;font-size:.75rem;font-weight:700;color:${iconColor};flex-shrink:0">${icon}</div>
        <div class="vendor-info">
          <div class="vendor-name-row">
            <span class="vendor-name-text">${name}</span>
            <span class="vendor-stats">${fmt(c.products_found)} prices · pg ${c.pages_done}/${c.pages_total ?? '?'}</span>
          </div>
          <div class="vendor-bar-track">
            <div class="vendor-bar-fill" style="width:${Math.min(p,100)}%;background:#e11d48"></div>
          </div>
        </div>
      </div>`;
    }).join('');
  }

  document.getElementById('metro-s-prices').textContent  = fmt(t.products_found);
  document.getElementById('metro-s-new').textContent     = fmt(t.new_products);
  document.getElementById('metro-s-cats').textContent    = `${s.categories_done ?? 0}/${s.categories_total ?? 0}`;
  document.getElementById('metro-s-elapsed').textContent = fmtMin(t.elapsed_s);
  document.getElementById('metro-live').classList.remove('idle');
}

async function pollMetroStatus() {
  try {
    const r = await fetch('/metro-status');
    if (!r.ok) return;
    const s = await r.json();
    if (!s || !s.run_id) return;
    renderMetro(s);
  } catch(e) {}
}

setInterval(pollMetroStatus, 2000);
pollMetroStatus();

// ── live log ──────────────────────────────────────────────────────────────────
const logEl = document.getElementById('log');
logEl.textContent = '';
const colorize = line => {
  if (line.includes('ERROR'))   return `<span class="ERROR">${line}</span>`;
  if (line.includes('WARNING')) return `<span class="WARN">${line}</span>`;
  if (line.includes('INFO'))    return `<span class="INFO">${line}</span>`;
  return line;
};
const es = new EventSource('/log-stream');
es.onmessage = e => {
  logEl.innerHTML += colorize(e.data) + '\\n';
  logEl.scrollTop = logEl.scrollHeight;
};
es.onerror = () => { logEl.innerHTML += '<span class="ERROR">[stream ended]</span>\\n'; };

// reload run list every 60 s
setTimeout(() => location.reload(), 60000);
</script>
</body>
</html>"""


# ── helpers ───────────────────────────────────────────────────────────────────

def _fmt_dt(dt_str: str | None) -> str:
    if not dt_str:
        return ""
    try:
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        # e.g. "April 15, 2026 at 8:10 AM"
        return dt.strftime("%-d %B %Y at %-I:%M %p")
    except Exception:
        return dt_str[:16].replace("T", " ")


class DbSummary:
    def __init__(self, **kw): self.__dict__.update(kw)


def get_db_summary() -> DbSummary:
    try:
        talabat = db.table("products").select("id", count="exact").eq("source", "talabat").execute()
        metro   = db.table("products").select("id", count="exact").eq("source", "metro-direct").execute()
        prices  = db.table("price_history").select("id", count="exact").execute()
        links   = db.table("product_links").select("id", count="exact").execute()
        last_run = (
            db.table("scrape_runs")
            .select("started_at")
            .eq("status", "done")
            .order("started_at", desc=True)
            .limit(1)
            .execute()
            .data
        )
        last_scrape = _fmt_dt(last_run[0]["started_at"]) if last_run else "Never"
        return DbSummary(
            talabat_products=talabat.count or 0,
            metro_products=metro.count or 0,
            price_rows=prices.count or 0,
            links=links.count or 0,
            last_scrape=last_scrape,
        )
    except Exception:
        return DbSummary(talabat_products=0, metro_products=0, price_rows=0, links=0, last_scrape="—")


def get_runs() -> list[dict]:
    runs = (
        db.table("scrape_runs")
        .select("*")
        .order("started_at", desc=True)
        .limit(10)
        .execute()
        .data
    )
    for r in runs:
        result = (
            db.table("price_history")
            .select("id", count="exact")
            .eq("run_id", r["id"])
            .execute()
        )
        r["price_count"] = result.count or 0
        r["started_fmt"]  = _fmt_dt(r.get("started_at"))
        r["finished_fmt"] = _fmt_dt(r.get("finished_at"))
        if r.get("started_at") and r.get("finished_at"):
            start = datetime.fromisoformat(r["started_at"].replace("Z", "+00:00"))
            end   = datetime.fromisoformat(r["finished_at"].replace("Z", "+00:00"))
            r["duration_min"] = round((end - start).total_seconds() / 60)
        else:
            r["duration_min"] = None
    return runs


def is_running() -> bool:
    return bool(
        db.table("scrape_runs")
        .select("id")
        .eq("status", "running")
        .execute()
        .data
    )


# ── routes ────────────────────────────────────────────────────────────────────

@app.get("/")
def index():
    return render_template_string(PAGE, runs=get_runs(), token=TOKEN, summary=get_db_summary())


@app.get("/status")
def status():
    try:
        with open(STATUS_PATH) as f:
            return jsonify(json.load(f))
    except FileNotFoundError:
        return jsonify({})
    except Exception:
        return jsonify({})


@app.get("/metro-status")
def metro_status():
    try:
        with open(METRO_STATUS_PATH) as f:
            data = json.load(f)
        # Strip internal key before sending to client
        data.pop("_start", None)
        return jsonify(data)
    except FileNotFoundError:
        return jsonify({})
    except Exception:
        return jsonify({})


@app.post("/trigger")
def trigger():
    if request.headers.get("X-Token") != TOKEN:
        abort(403)
    if is_running():
        return jsonify({"message": "Already running", "started": False})
    subprocess.Popen(
        ["/var/log/angry-shopper/run.sh"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return jsonify({"message": "Full scrape started! (Talabat → Metro → Links)", "started": True})


@app.get("/log-stream")
def log_stream():
    def generate():
        try:
            # Pick whichever log has the most recent activity
            candidates = [p for p in [LOG_PATH, METRO_LOG_PATH, PHASE_B_LOG] if os.path.exists(p)]
            active = max(candidates, key=os.path.getmtime) if candidates else LOG_PATH
            with open(active) as f:
                lines = f.readlines()
                for line in lines[-60:]:
                    yield f"data: {line.rstrip()}\n\n"
                while True:
                    line = f.readline()
                    if line:
                        yield f"data: {line.rstrip()}\n\n"
                    else:
                        time.sleep(0.5)
        except Exception as exc:
            yield f"data: [log error: {exc}]\n\n"

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, threaded=True)
