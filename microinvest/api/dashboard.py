"""The phone dashboard: one self-contained page at /app (no build tooling,
no external libs — the donut chart is a CSS conic-gradient).

Served tailnet-only via `tailscale serve` — the dashboard shows transactions
and holdings, and the API has no auth, so it must never ride the public
funnel. Only /ingest/push and /links/callback are public."""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="theme-color" content="#000000">
<title>Micro Invest</title>
<style>
  :root { color-scheme: dark; --orange:#ff6b00; --bg:#000; --card:#151210; --line:#26201b;
          --text:#f2ede8; --dim:#9a938b; --up:#34d399; --down:#fb7185; }
  * { box-sizing: border-box; margin: 0; -webkit-tap-highlight-color: transparent; }
  body { background:var(--bg); color:var(--text); font-family:-apple-system,system-ui,sans-serif;
         padding:max(env(safe-area-inset-top),12px) 14px 40px; max-width:520px; margin:0 auto; }
  h1 { font-size:14px; color:var(--orange); font-weight:800; letter-spacing:1.5px; margin:10px 2px 2px; }
  .total { font-size:42px; font-weight:800; margin:2px 2px 12px; }
  .row { display:flex; gap:10px; margin-bottom:14px; }
  .stat { flex:1; background:var(--card); border-radius:14px; padding:10px 12px; border:1px solid var(--line); }
  .stat .k { font-size:11px; color:var(--dim); }
  .stat .v { font-size:17px; font-weight:700; margin-top:2px; }
  .tabs { display:flex; background:var(--card); border-radius:13px; padding:4px; margin-bottom:14px; border:1px solid var(--line); }
  .tab { flex:1; padding:10px 0; text-align:center; border-radius:10px; color:var(--dim);
         font-weight:700; font-size:13px; }
  .tab.active { background:var(--orange); color:#000; }
  .card { background:var(--card); border-radius:16px; padding:14px; margin-bottom:14px; border:1px solid var(--line); }
  .card h2 { font-size:11px; color:var(--dim); text-transform:uppercase; letter-spacing:1px; margin-bottom:10px; }
  .pie-wrap { display:flex; align-items:center; gap:16px; }
  .pie { position:relative; width:150px; height:150px; border-radius:50%; flex-shrink:0; }
  .hole { position:absolute; inset:26px; background:var(--card); border-radius:50%;
          display:flex; flex-direction:column; align-items:center; justify-content:center; }
  .hole .hv { font-size:16px; font-weight:800; }
  .hole .hk { font-size:9.5px; color:var(--dim); letter-spacing:.5px; }
  .legend { flex:1; min-width:0; }
  .leg { display:flex; align-items:center; gap:8px; padding:4px 0; font-size:12.5px; }
  .dot { width:10px; height:10px; border-radius:3px; flex-shrink:0; }
  .leg .t { font-weight:700; }
  .leg .p { color:var(--dim); margin-left:auto; padding-left:8px; }
  .slider-row { display:flex; align-items:center; gap:12px; }
  input[type=range] { flex:1; accent-color:var(--orange); height:28px; }
  .pct { font-size:24px; font-weight:800; min-width:70px; text-align:right; color:var(--orange); }
  .hint { font-size:11px; color:var(--dim); margin-top:6px; }
  .btns { display:flex; gap:10px; margin-top:12px; }
  button { flex:1; border:0; border-radius:12px; padding:12px; font-size:14px; font-weight:750;
           background:#241d17; color:var(--orange); }
  button.solid { background:var(--orange); color:#000; }
  button:active { opacity:.7; }
  .pos, .tx, .pl { display:flex; align-items:center; gap:10px; padding:9px 0; border-bottom:1px solid var(--line); }
  .pos:last-child, .tx:last-child, .pl:last-child { border-bottom:0; }
  .badge { border-radius:8px; padding:6px 8px; font-size:12px; font-weight:800; min-width:56px;
           text-align:center; background:#241d17; color:var(--orange); }
  .grow { flex:1; min-width:0; }
  .name { font-size:14px; font-weight:650; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .sub { font-size:11.5px; color:var(--dim); margin-top:1px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .amt { text-align:right; }
  .amt .v { font-size:14px; font-weight:700; }
  .amt .g { font-size:11.5px; margin-top:1px; }
  .up { color:var(--up); } .down { color:var(--down); } .flat { color:var(--dim); }
  .skip { color:var(--dim); } .invest { color:var(--orange); }
  .empty { color:var(--dim); font-size:13px; text-align:center; padding:14px 0; }
  .mini { flex:0 0 auto; padding:8px 14px; background:#241d17; color:var(--orange);
          border:0; border-radius:10px; font-weight:700; font-size:12px; }
  #viewBanner { background:var(--orange); color:#000; border-radius:12px; padding:11px 12px;
                font-size:13.5px; font-weight:750; margin-bottom:12px; text-align:center; }
  .bigpl { text-align:center; padding:6px 0 10px; }
  .bigpl .n { font-size:36px; font-weight:800; }
  .bigpl .s { font-size:13px; color:var(--dim); margin-top:2px; }
  #offline { display:none; background:#2a1214; color:var(--down); border-radius:12px; padding:10px 12px;
             font-size:13px; margin-bottom:12px; text-align:center; }
  .hidden { display:none; }
</style>
</head>
<body>
  <div id="offline">Can't reach the engine — is the PC on and Tailscale connected?</div>
  <div id="viewBanner" class="hidden"></div>
  <div style="display:flex; justify-content:space-between; align-items:baseline;">
    <h1>MICRO INVEST</h1>
    <div style="font-size:12px; color:var(--dim);"><span id="who"></span>
      <a href="#" id="signout" style="color:var(--orange); text-decoration:none;">sign out</a></div>
  </div>
  <div class="total" id="total">—</div>
  <div class="row">
    <div class="stat"><div class="k">Invested</div><div class="v" id="invested">—</div></div>
    <div class="stat"><div class="k">Gain</div><div class="v" id="gain">—</div></div>
    <div class="stat"><div class="k">This month</div><div class="v" id="month">—</div></div>
  </div>

  <div class="tabs">
    <div class="tab active" data-tab="portfolio">Portfolio</div>
    <div class="tab" data-tab="pnl">Profit / Loss</div>
    <div class="tab" data-tab="activity">Activity</div>
  </div>

  <div id="tab-portfolio">
    <div class="card">
      <h2>Allocation</h2>
      <div class="pie-wrap">
        <div class="pie" id="pie"><div class="hole"><div class="hv" id="pieTotal">—</div><div class="hk">TOTAL</div></div></div>
        <div class="legend" id="legend"><div class="empty">Nothing yet</div></div>
      </div>
    </div>
    <div class="card" id="controlsCard">
      <h2>Slider</h2>
      <div class="slider-row">
        <input type="range" id="slider" min="1" max="25" step="0.5" value="10">
        <div class="pct" id="pct">10%</div>
      </div>
      <div class="hint">of every purchase is invested in that brand · £1 minimum</div>
      <div class="btns">
        <button id="pauseBtn">Pause</button>
        <button class="solid" id="cycleBtn">Run cycle</button>
      </div>
    </div>
    <div class="card"><h2>Holdings</h2><div id="positions"><div class="empty">Nothing yet — go buy a coffee</div></div></div>
    <div class="card hidden" id="adminCard"><h2>Admin</h2>
      <h2 style="margin-top:4px">Testers</h2>
      <div id="testers"><div class="empty">No testers yet</div></div>
      <h2 style="margin-top:14px">Invite codes</h2>
      <div id="invites"><div class="empty">None yet</div></div>
      <div class="btns"><button class="solid" id="invBtn">Generate invite code</button></div>
    </div>
  </div>

  <div id="tab-pnl" class="hidden">
    <div class="card">
      <div class="bigpl">
        <div class="n" id="plTotal">—</div>
        <div class="s" id="plSub">total profit / loss</div>
      </div>
    </div>
    <div class="card"><h2>By holding</h2><div id="plRows"><div class="empty">Nothing yet</div></div></div>
    <div class="hint" style="text-align:center">Prices are simulated and frozen for now — P/L moves once live prices are wired in.</div>
  </div>

  <div id="tab-activity" class="hidden">
    <div class="card"><h2>Activity</h2><div id="activity"><div class="empty">No purchases seen yet</div></div></div>
  </div>

<script>
const $ = id => document.getElementById(id);
const COLORS = ["#ff6b00","#ffc233","#22d3ee","#a78bfa","#34d399","#ff3d71",
                "#60a5fa","#e879f9","#facc15","#4ade80","#fb7185","#f97316"];
let paused = false, sliderBusy = false, me = null, viewing = null;

function money(v){ const n = parseFloat(v); return (n < 0 ? "-£" : "£") + Math.abs(n).toFixed(2); }
function gainClass(v){ const n = parseFloat(v); return n > 0 ? "up" : (n < 0 ? "down" : "flat"); }
function signed(v){ const n = parseFloat(v); return (n > 0 ? "+" : "") + money(v); }

async function j(url, opts){ const r = await fetch(url, opts); if(!r.ok) throw new Error(r.status); return r.json(); }

function renderPie(positions){
  const total = positions.reduce((s,x)=>s+parseFloat(x.value),0);
  $("pieTotal").textContent = money(total.toFixed(2));
  if(!positions.length || total <= 0){
    $("pie").style.background = "#241d17";
    $("legend").innerHTML = '<div class="empty">Nothing yet</div>';
    return;
  }
  let acc = 0;
  const stops = positions.map((x,i)=>{
    const start = acc/total*360; acc += parseFloat(x.value);
    return `${COLORS[i%COLORS.length]} ${start}deg ${acc/total*360}deg`;
  });
  $("pie").style.background = `conic-gradient(${stops.join(",")})`;
  $("legend").innerHTML = positions.map((x,i)=>`
    <div class="leg"><div class="dot" style="background:${COLORS[i%COLORS.length]}"></div>
      <div class="t">${x.ticker}</div>
      <div class="p">${(parseFloat(x.value)/total*100).toFixed(1)}% · ${money(x.value)}</div>
    </div>`).join("");
}

function renderPnl(positions){
  const cost = positions.reduce((s,x)=>s+parseFloat(x.cost),0);
  const gain = positions.reduce((s,x)=>s+parseFloat(x.gain),0);
  const pct = cost > 0 ? (gain/cost*100) : 0;
  $("plTotal").textContent = signed(gain.toFixed(2));
  $("plTotal").className = "n " + gainClass(gain);
  $("plSub").textContent = `${pct >= 0 ? "+" : ""}${pct.toFixed(2)}% on ${money(cost.toFixed(2))} invested`;
  const rows = [...positions].sort((a,b)=>parseFloat(b.gain)-parseFloat(a.gain));
  $("plRows").innerHTML = rows.length ? rows.map((x,i)=>{
    const p = parseFloat(x.cost) > 0 ? (parseFloat(x.gain)/parseFloat(x.cost)*100).toFixed(1) : "0.0";
    return `<div class="pl">
      <div class="badge">${x.ticker}</div>
      <div class="grow"><div class="name">${x.name}</div><div class="sub">cost ${money(x.cost)} → worth ${money(x.value)}</div></div>
      <div class="amt"><div class="v ${gainClass(x.gain)}">${signed(x.gain)}</div><div class="g ${gainClass(x.gain)}">${p >= 0 ? "+"+p : p}%</div></div>
    </div>`;
  }).join("") : '<div class="empty">Nothing yet</div>';
}

async function loadAdmin(){
  try {
    const [invites, users] = await Promise.all([j("/admin/invites"), j("/admin/users")]);
    $("adminCard").classList.remove("hidden");
    $("invites").innerHTML = invites.length ? invites.map(i =>
      `<div class="pl"><div class="badge">${i.used ? "USED" : "OPEN"}</div>
       <div class="grow name" style="font-family:ui-monospace,monospace">${i.code}</div></div>`
    ).join("") : '<div class="empty">None yet</div>';
    const others = users.filter(u => !me || u.email !== me.email);
    $("testers").innerHTML = others.length ? others.map(u => `
      <div class="pl"><div class="badge">${u.transactions} tx</div>
        <div class="grow"><div class="name">${u.name}</div>
        <div class="sub">invested £${u.invested} · ${u.last_active ? "last " + new Date(u.last_active).toLocaleDateString("en-GB") : "no activity"}</div></div>
        <button class="mini" data-id="${u.id}" data-name="${u.name}">View</button></div>`).join("")
      : '<div class="empty">No testers yet</div>';
    document.querySelectorAll("#testers .mini").forEach(b =>
      b.onclick = () => { viewing = {id: b.dataset.id, name: b.dataset.name}; load(); window.scrollTo(0,0); });
  } catch(e){ /* not admin - card stays hidden */ }
}

async function load(){
  try {
    const pUrl = viewing ? `/admin/users/${viewing.id}/portfolio` : "/portfolio";
    const tUrl = viewing ? `/admin/users/${viewing.id}/transactions` : "/transactions";
    const [p, rules, txs] = await Promise.all([j(pUrl), j("/rules"), j(tUrl)]);
    $("offline").style.display = "none";
    try { me = await j("/me"); $("who").textContent = me.name + " · "; if(me.is_admin) loadAdmin(); } catch(e){}

    $("viewBanner").classList.toggle("hidden", !viewing);
    if(viewing) $("viewBanner").textContent = "Viewing " + viewing.name + " (logged) — tap here to return";
    $("controlsCard").classList.toggle("hidden", !!viewing);

    $("total").textContent = money(p.total_value);
    $("invested").textContent = money(p.invested_cost);
    const totalGain = p.positions.reduce((s,x)=>s+parseFloat(x.gain),0).toFixed(2);
    $("gain").textContent = signed(totalGain); $("gain").className = "v " + gainClass(totalGain);
    $("month").textContent = viewing ? "—" : money(rules.month_invested);

    if(!sliderBusy){ $("slider").value = rules.invest_pct; $("pct").textContent = rules.invest_pct + "%"; }
    paused = rules.paused;
    $("pauseBtn").textContent = paused ? "Resume investing" : "Pause";

    renderPie(p.positions);
    renderPnl(p.positions);

    $("positions").innerHTML = p.positions.length ? p.positions.map((x,i) => `
      <div class="pos">
        <div class="badge" style="color:${COLORS[i%COLORS.length]}">${x.ticker}</div>
        <div class="grow"><div class="name">${x.name}</div><div class="sub">${x.quantity} shares</div></div>
        <div class="amt"><div class="v">${money(x.value)}</div><div class="g ${gainClass(x.gain)}">${signed(x.gain)}</div></div>
      </div>`).join("") : '<div class="empty">Nothing yet — go buy a coffee</div>';

    $("activity").innerHTML = txs.length ? txs.slice(0,25).map(t => {
      const it = t.intent;
      let line, cls;
      if(!it){ line = "pending"; cls = "skip"; }
      else if(it.state === "skipped"){ line = "skipped · " + (it.reason||"").replaceAll("_"," "); cls = "skip"; }
      else { line = money(it.amount) + " → " + (t.ticker||"") + " · " + it.state; cls = "invest"; }
      const when = new Date(t.settled_at).toLocaleString("en-GB",{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"});
      return `<div class="tx">
        <div class="grow"><div class="name">${t.merchant || t.descriptor}</div><div class="sub">${when} · ${t.descriptor}</div></div>
        <div class="amt"><div class="v">${money(t.amount)}</div><div class="g ${cls}">${line}</div></div>
      </div>`;
    }).join("") : '<div class="empty">No purchases seen yet</div>';
  } catch(e){ $("offline").style.display = "block"; }
}

document.querySelectorAll(".tab").forEach(tab => tab.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
  tab.classList.add("active");
  ["portfolio","pnl","activity"].forEach(name =>
    $("tab-"+name).classList.toggle("hidden", name !== tab.dataset.tab));
}));

$("slider").addEventListener("input", () => { sliderBusy = true; $("pct").textContent = $("slider").value + "%"; });
$("slider").addEventListener("change", async () => {
  try { await j("/rules", {method:"PUT", headers:{"Content-Type":"application/json"}, body: JSON.stringify({invest_pct: parseFloat($("slider").value)})}); }
  finally { sliderBusy = false; load(); }
});
$("pauseBtn").addEventListener("click", async () => { await j(paused ? "/rules/resume" : "/rules/pause", {method:"POST"}); load(); });
$("signout").addEventListener("click", async (e) => { e.preventDefault(); await fetch("/logout", {method:"POST"}); location.href = "/login"; });
$("viewBanner").addEventListener("click", () => { viewing = null; load(); });
$("invBtn").addEventListener("click", async () => { await j("/admin/invites", {method:"POST"}); loadAdmin(); });
$("cycleBtn").addEventListener("click", async () => { $("cycleBtn").textContent = "Running…"; try { await j("/run-cycle", {method:"POST"}); } finally { $("cycleBtn").textContent = "Run cycle"; load(); } });

load();
setInterval(load, 30000);
document.addEventListener("visibilitychange", () => { if(!document.hidden) load(); });
</script>
</body>
</html>"""


@router.get("/app", response_class=HTMLResponse, include_in_schema=False)
def app_page():
    return HTMLResponse(PAGE, headers={"Cache-Control": "no-store"})
