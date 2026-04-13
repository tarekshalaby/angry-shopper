"""
AngryShopper scrape dashboard — live status + manual trigger.

Runs on port 8080. Set DASHBOARD_TOKEN in .env to protect the trigger.
"""

import os
import subprocess
import time
from dotenv import load_dotenv
from flask import Flask, Response, abort, jsonify, render_template_string, request
from supabase import create_client

load_dotenv()

app = Flask(__name__)
db    = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
TOKEN = os.environ["DASHBOARD_TOKEN"]

LOG_PATH = "/var/log/angry-shopper/scraper.log"

# ── template ──────────────────────────────────────────────────────────────────

PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>AngryShopper Scraper</title>
  <style>
    *{box-sizing:border-box;margin:0;padding:0}
    body{font-family:system-ui,-apple-system,sans-serif;background:#f5f5f5;color:#1a1a1a;padding:32px 24px}
    h1{font-size:1.3rem;font-weight:600;margin-bottom:24px}
    .card{background:#fff;border:1px solid #e2e2e2;border-radius:10px;padding:20px 24px;margin-bottom:12px}
    .row{display:flex;align-items:center;gap:16px}
    .badge{padding:3px 10px;border-radius:12px;font-size:.78rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em;white-space:nowrap}
    .done   {background:#d1fae5;color:#065f46}
    .running{background:#fef3c7;color:#92400e}
    .error  {background:#fee2e2;color:#991b1b}
    .meta{flex:1;font-size:.88rem;color:#666;line-height:1.6}
    .count{font-size:1rem;font-weight:600;color:#1a1a1a;white-space:nowrap}
    .actions{margin-bottom:28px;display:flex;align-items:center;gap:14px}
    button{background:#2563eb;color:#fff;border:none;padding:9px 20px;border-radius:7px;font-size:.95rem;font-weight:500;cursor:pointer;transition:background .15s}
    button:hover{background:#1d4ed8}
    button:disabled{background:#93c5fd;cursor:not-allowed}
    #msg{font-size:.88rem;color:#555}
    h2{font-size:.95rem;font-weight:600;margin:28px 0 10px}
    #log{background:#0f172a;color:#94a3b8;font-family:'SF Mono',monospace,monospace;font-size:.75rem;line-height:1.5;padding:16px;border-radius:10px;height:340px;overflow-y:auto;white-space:pre-wrap;word-break:break-all}
    .INFO {color:#67e8f9}
    .ERROR{color:#f87171}
    .WARN {color:#fbbf24}
  </style>
</head>
<body>
<h1>AngryShopper — Scraper</h1>

<div class="actions">
  <button id="btn" onclick="trigger()">&#9654; Start Scrape Now</button>
  <span id="msg"></span>
</div>

{% if not runs %}
  <div class="card" style="color:#888">No scrape runs yet.</div>
{% endif %}
{% for r in runs %}
<div class="card">
  <div class="row">
    <span class="badge {{ r.status }}">{{ r.status }}</span>
    <div class="meta">
      <div>Started {{ r.started_at[:19].replace('T',' ') }} UTC</div>
      {% if r.finished_at %}
        <div>Finished {{ r.finished_at[:19].replace('T',' ') }} UTC
          {% if r.duration_min %}&nbsp;·&nbsp;{{ r.duration_min }} min{% endif %}
        </div>
      {% else %}
        <div>In progress…</div>
      {% endif %}
    </div>
    <span class="count">{{ "{:,}".format(r.price_count) }} prices</span>
  </div>
</div>
{% endfor %}

<h2>Live Log</h2>
<div id="log">connecting…</div>

<script>
const TOKEN = {{ token|tojson }};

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

// ── live log ─────────────────────────────────────────────────────────────────
const logEl = document.getElementById('log');
logEl.textContent = '';

const colorize = line => {
  if (line.includes('ERROR')) return `<span class="ERROR">${line}</span>`;
  if (line.includes('WARNING')) return `<span class="WARN">${line}</span>`;
  if (line.includes('INFO')) return `<span class="INFO">${line}</span>`;
  return line;
};

const es = new EventSource('/log-stream');
es.onmessage = e => {
  logEl.innerHTML += colorize(e.data) + '\\n';
  logEl.scrollTop = logEl.scrollHeight;
};
es.onerror = () => { logEl.innerHTML += '<span class="ERROR">[stream ended]</span>\\n'; };

// reload run list every 30 s to pick up completed runs
setTimeout(() => location.reload(), 30000);
</script>
</body>
</html>"""


# ── helpers ───────────────────────────────────────────────────────────────────

def get_runs() -> list[dict]:
    runs = (
        db.table("scrape_runs")
        .select("*")
        .order("started_at", desc=True)
        .limit(15)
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
        if r.get("started_at") and r.get("finished_at"):
            from datetime import datetime, timezone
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
    return render_template_string(PAGE, runs=get_runs(), token=TOKEN)


@app.post("/trigger")
def trigger():
    if request.headers.get("X-Token") != TOKEN:
        abort(403)
    if is_running():
        return jsonify({"message": "Already running", "started": False})
    subprocess.Popen(
        ["/opt/angry-shopper/run_scraper.sh"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return jsonify({"message": "Scrape started!", "started": True})


@app.get("/log-stream")
def log_stream():
    def generate():
        try:
            with open(LOG_PATH) as f:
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
