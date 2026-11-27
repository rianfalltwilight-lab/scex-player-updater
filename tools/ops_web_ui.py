#!/usr/bin/env python3
"""Loopback-only local management Web UI for SCEX updater (OPS_WEB_UI_V1).

Pure Python standard library; no external dependencies or frontend build step.
Binds strictly to loopback addresses (127.0.0.1 / ::1 / localhost) and protects
state-changing POST endpoints with a per-process random CSRF token.
"""
import functools
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import secrets
from urllib.parse import urlsplit

TOOLS = Path(__file__).resolve().parent
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SCEX 更新器服务端控制台</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --err:#ef4444; }
  * { box-sizing: border-box; }
  body { margin:0; font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); }
  header { padding:16px 24px; border-bottom:1px solid var(--border); display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }
  header h1 { margin:0; font-size:18px; }
  main { max-width:1180px; margin:0 auto; padding:20px 24px 48px; display:grid; gap:18px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:14px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:16px; }
  .card h2 { margin:0 0 10px; font-size:15px; color:#f8fafc; display:flex; justify-content:space-between; align-items:center; }
  .metric { font-size:22px; font-weight:700; margin:4px 0; }
  .muted { color:var(--muted); font-size:12px; }
  .badge { display:inline-block; padding:2px 8px; border-radius:999px; font-size:12px; font-weight:600; }
  .ok { background:rgba(34,197,94,.18); color:var(--ok); }
  .warn { background:rgba(245,158,11,.18); color:var(--warn); }
  .err { background:rgba(239,68,68,.18); color:var(--err); }
  button { background:#0284c7; color:#fff; border:none; border-radius:6px; padding:7px 12px; cursor:pointer; font-size:13px; }
  button.secondary { background:#334155; }
  button.danger { background:#b91c1c; }
  button:disabled { opacity:.5; cursor:not-allowed; }
  .actions { display:flex; flex-wrap:wrap; gap:8px; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--border); vertical-align:top; }
  th { color:var(--muted); font-weight:600; }
  pre { background:#020617; border:1px solid var(--border); border-radius:8px; padding:12px; overflow:auto; max-height:260px; font-size:12px; margin:8px 0 0; }
  #toast { position:fixed; right:20px; bottom:20px; background:#0284c7; color:#fff; padding:10px 14px; border-radius:8px; display:none; max-width:420px; box-shadow:0 8px 24px rgba(0,0,0,.4); }
</style>
</head>
<body>
<header>
  <div>
    <h1>SCEX 更新器服务端控制台</h1>
    <div class="muted">仅限本机访问（127.0.0.1）· 统一状态总览 / 退役模组扫描 / 发布回滚台账</div>
  </div>
  <div class="actions">
    <button class="secondary" onclick="refreshAll()">刷新状态</button>
    <button onclick="takeSnapshot()">立即创建快照</button>
    <button class="secondary" onclick="retireScan(false)">预览退役模组</button>
    <button onclick="retireScan(true)">扫描并写入退役模组</button>
  </div>
</header>
<main>
  <section class="grid" id="summaryCards"></section>
  <section class="card">
    <h2>发布回滚台账 <span class="muted" id="historyHint"></span></h2>
    <table>
      <thead><tr><th>快照 ID</th><th>版本</th><th>文件数</th><th>退役规则</th><th>时间</th><th>备注</th><th>操作</th></tr></thead>
      <tbody id="historyBody"><tr><td colspan="7" class="muted">加载中...</td></tr></tbody>
    </table>
    <pre id="actionOutput" style="display:none"></pre>
  </section>
  <section class="card">
    <h2>近 7 天下载异常与慢请求 <span class="muted" id="eventsHint"></span></h2>
    <table>
      <thead><tr><th>时间</th><th>类型</th><th>状态</th><th>耗时</th><th>访客(日匿名)</th><th>路径</th></tr></thead>
      <tbody id="eventsBody"><tr><td colspan="6" class="muted">加载中...</td></tr></tbody>
    </table>
  </section>
</main>
<div id="toast"></div>
<script>
const CSRF = __CSRF_JSON__;
function toast(msg, isErr) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.style.background = isErr ? '#b91c1c' : '#0284c7';
  el.style.display = 'block';
  setTimeout(() => { el.style.display = 'none'; }, 4000);
}
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-CSRF-Token': CSRF},
    body: JSON.stringify(body),
  };
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok || data.ok === false) throw new Error(data.error || ('HTTP ' + res.status));
  return data;
}
async function refreshAll() {
  try {
    const [st, hist, ev] = await Promise.all([api('/api/status'), api('/api/history'), api('/api/events')]);
    renderSummary(st);
    renderHistory(hist.items || []);
    renderEvents(ev);
  } catch (e) { toast('刷新失败：' + e.message, true); }
}
function renderSummary(st) {
  const m = st.manifest || {};
  const live = st.liveServer;
  const drift = st.engineDrift || [];
  const liveHtml = !live
    ? '<span class="badge warn">未配置探针</span><div class="muted">启动服务时加 --admin-port 并在 ui 传 --admin-url</div>'
    : live.ok
      ? `<span class="badge ok">在线 (PID ${esc(live.pid)})</span><div class="muted">运行 ${esc(live.uptimeSeconds)}s · 请求 ${esc(live.counters?.totalRequests ?? 0)} · 错误 ${esc(live.counters?.errorCount ?? 0)}</div>`
      : `<span class="badge err">不可达</span><div class="muted">${esc(live.error)}</div>`;
  const driftHtml = drift.length
    ? `<span class="badge warn">漂移 ${drift.length} 项</span><div class="muted">${drift.map(d => esc(d.file)).join(', ')}</div>`
    : '<span class="badge ok">无漂移</span><div class="muted">发布目录与仓库一致</div>';
  document.getElementById('summaryCards').innerHTML = `
    <div class="card"><div class="muted">发布清单版本</div><div class="metric">${esc(m.version ? 'v' + m.version : '未发布')}</div><div class="muted">Revision: ${esc(m.updaterRevision || '-')} · 文件 ${esc(m.fileCount ?? 0)} · 退役 ${esc(m.retiredOfficialModsCount ?? 0)}</div></div>
    <div class="card"><div class="muted">仓库与引擎版本</div><div class="metric">${esc(st.engines?.version || '不一致')}</div><div class="muted">${esc(st.repo?.branch || '?')} @ ${esc(st.repo?.commit || '?')} ${st.repo?.dirty ? '(有未提交改动)' : '(干净)'}</div></div>
    <div class="card"><div class="muted">引擎一致性</div><div class="metric" style="font-size:16px">${driftHtml}</div></div>
    <div class="card"><div class="muted">下载服务探针</div><div class="metric" style="font-size:16px">${liveHtml}</div></div>
  `;
}
function renderHistory(items) {
  document.getElementById('historyHint').textContent = `共 ${items.length} 份快照`;
  const tbody = document.getElementById('historyBody');
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="muted">暂无快照，可点击右上角「立即创建快照」。</td></tr>';
    return;
  }
  tbody.innerHTML = items.map(it => `
    <tr>
      <td><code>${esc(it.id)}</code></td>
      <td>v${esc(it.version)}</td>
      <td>${esc(it.fileCount)}</td>
      <td>${esc(it.retiredOfficialModsCount)}</td>
      <td>${esc(it.createdAt)}</td>
      <td>${esc(it.note || '-')}</td>
      <td class="actions">
        <button class="secondary" onclick="rollback('${esc(it.id)}', true)">预览</button>
        <button class="danger" onclick="rollback('${esc(it.id)}', false)">回滚</button>
      </td>
    </tr>`).join('');
}
function renderEvents(ev) {
  document.getElementById('eventsHint').textContent = `共 ${ev.total || 0} 条`;
  const tbody = document.getElementById('eventsBody');
  const rows = (ev.recent || []).slice().reverse();
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="muted">近 7 天无异常或慢请求记录。</td></tr>';
    return;
  }
  tbody.innerHTML = rows.map(r => `
    <tr>
      <td>${esc(r.time)}</td>
      <td><span class="badge ${r.kind === 'error' ? 'err' : 'warn'}">${esc(r.kind)}</span></td>
      <td>HTTP ${esc(r.status)}</td>
      <td>${esc(r.durationMs)} ms</td>
      <td><code>${esc(r.visitor)}</code></td>
      <td><code>${esc(r.path)}</code></td>
    </tr>`).join('');
}
function showOutput(obj) {
  const pre = document.getElementById('actionOutput');
  pre.style.display = 'block';
  pre.textContent = JSON.stringify(obj, null, 2);
}
async function takeSnapshot() {
  const note = prompt('快照备注（可选）：', 'manual-ui') ?? '';
  try {
    const res = await api('/api/snapshot', {note});
    showOutput(res);
    toast('已创建快照：' + res.id);
    refreshAll();
  } catch (e) { toast(e.message, true); }
}
async function retireScan(apply) {
  if (apply && !confirm('确认将新发现的退役官方模组写入当前 server-manifest.json？（会自动先备份快照）')) return;
  try {
    const res = await api('/api/retire-scan', {apply});
    showOutput(res);
    toast(apply ? `已写入，共 ${res.totalCount} 条退役规则` : `预览完成：新发现 ${res.addedCount} 条`);
    refreshAll();
  } catch (e) { toast(e.message, true); }
}
async function rollback(id, dryRun) {
  if (!dryRun && !confirm(`确认将发布目录回滚到快照 ${id}？（回滚前会自动备份当前状态）`)) return;
  try {
    const res = await api('/api/rollback', {to: id, dryRun});
    showOutput(res);
    toast(dryRun ? `回滚预览：恢复 ${res.restoreCount} / 清理 ${res.removeCount}` : `已回滚到 v${res.toVersion}`);
    refreshAll();
  } catch (e) { toast(e.message, true); }
}
refreshAll();
</script>
</body>
</html>
"""


def make_handler(public_dir: Path, log_dir: Path, history_dir: Path, admin_url: str, csrf_token: str):
    ops = _load("scex_ops_mod", "scex-ops.py")
    html_bytes = HTML_TEMPLATE.replace("__CSRF_JSON__", json.dumps(csrf_token)).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        server_version = "SCEXOpsUI/1.0"

        def _json(self, status, payload):
            body = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > 1024 * 1024:
                raise ValueError("Request body too large")
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            route = urlsplit(self.path).path.rstrip("/") or "/"
            if route == "/":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html_bytes)
                return
            try:
                if route == "/api/status":
                    self._json(HTTPStatus.OK, ops.collect_status(public_dir, log_dir, history_dir, admin_url=admin_url))
                    return
                if route == "/api/history":
                    self._json(HTTPStatus.OK, {"items": ops.list_snapshots(history_dir)})
                    return
                if route == "/api/events":
                    self._json(HTTPStatus.OK, ops.read_events(log_dir, days=7, limit=50))
                    return
            except Exception as exc:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
                return
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"})

        def do_POST(self):
            if self.headers.get("X-CSRF-Token") != csrf_token:
                self._json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "invalid CSRF token"})
                return
            route = urlsplit(self.path).path.rstrip("/")
            try:
                body = self._read_body()
                if route == "/api/snapshot":
                    res = ops.create_snapshot(public_dir, history_dir, note=str(body.get("note") or ""))
                    self._json(HTTPStatus.OK, res)
                    return
                if route == "/api/retire-scan":
                    res = ops.scan_retired_mods(public_dir, history_dir, apply=bool(body.get("apply")))
                    self._json(HTTPStatus.OK, res)
                    return
                if route == "/api/rollback":
                    target = str(body.get("to") or "").strip()
                    if not target:
                        self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "missing 'to' snapshot id or version"})
                        return
                    res = ops.rollback_snapshot(public_dir, history_dir, target, dry_run=bool(body.get("dryRun")))
                    self._json(HTTPStatus.OK, res)
                    return
            except (FileNotFoundError, ValueError) as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
                return
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"})

        def log_message(self, format, *args):
            return

    return Handler


def create_server(public_dir: Path, log_dir: Path, history_dir: Path, admin_url: str = "",
                  bind: str = "127.0.0.1", port: int = 18099):
    if bind not in LOOPBACK_HOSTS:
        raise ValueError(f"出于安全限制，管理面板仅允许绑定本机地址（127.0.0.1 / localhost / ::1），拒绝绑定：{bind}")
    csrf_token = secrets.token_urlsafe(24)
    handler = make_handler(public_dir, log_dir, history_dir, admin_url, csrf_token)
    httpd = ThreadingHTTPServer((bind, port), handler)
    httpd.csrf_token = csrf_token
    return httpd


def serve_ui(public_dir: Path, log_dir: Path, history_dir: Path, admin_url: str = "",
             bind: str = "127.0.0.1", port: int = 18099) -> int:
    with create_server(public_dir, log_dir, history_dir, admin_url=admin_url, bind=bind, port=port) as httpd:
        actual_port = httpd.server_address[1]
        print(f"SCEX 更新器本机管理面板已启动：http://{bind}:{actual_port}/ （按 Ctrl+C 退出）", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
