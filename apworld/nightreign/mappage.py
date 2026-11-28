"""Companion map page: http://127.0.0.1:38302/ (local only). Shows the detected layout's POIs and which still
hold Archipelago checks. Served from a stdlib HTTP server thread; the client updates `STATE` every sync."""
from __future__ import annotations

import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

PORT = 38302
STATE: dict = {"in_expedition": False}
RELIC_API = None  # set by the client: relics.RelicBuilder (snapshot / craft / buy)
ARMORY_API = None  # set by the client: armory.Armory (snapshot / save)
HERO_API = None  # set only for a connected Hero Builder seed
DEPTH_SET = None  # set by the client: NightreignContext.set_depth_choice (Deep of Night depth picker)
_server: Optional[ThreadingHTTPServer] = None


def live_map_player(state, read_player):
    result = {"player": None, "status": "inactive"}
    if not state.get("in_expedition") or state.get("level") == "off":
        return result
    result["status"] = "unavailable"
    try:
        reading = json.loads(read_player("/player", timeout=0.35) or "null")
    except (ValueError, TypeError):
        return result
    if not isinstance(reading, dict):
        return result
    tile = reading.get("map")
    if not isinstance(tile, str) or not tile:
        return result
    if tile.startswith(("m10_", "m11_")):
        return {"player": None, "status": "inactive"}
    position = reading.get("world")
    if (isinstance(position, list) and len(position) == 2
            and all(type(v) in (int, float) and math.isfinite(v) for v in position)):
        result["player"] = position
        result["status"] = "tracked"
    else:
        result["status"] = "locating"
    return result


def shop_inventory(ctx, level):
    """Format seed-configured shop slots at the requested spoiler level, including while in the Hold."""
    from . import SHOP_AP_SLOTS, shopap

    if level == "off":
        return []
    by_flag = {flag: loc for loc, flag in ctx.location_flags.items()}
    lines = []
    total = bought = 0
    for shop, cfg in ((ctx.slot_data or {}).get("shop_ap") or {}).items():
        if shop not in SHOP_AP_SLOTS:
            continue
        merchant = SHOP_AP_SLOTS[shop][1]
        offers = [(i, by_flag[f]) for i, f in enumerate(cfg["flags"], 1) if f in by_flag]
        # bazaar_stock_listings: a hidden listing shows as locked, contents withheld at every level, until its stock
        # item arrives (a bought one is shown normally)
        received = shopap.stock_received(cfg, (i.item for i in getattr(ctx, "items_received", ()) or ()))
        for_sale = shopap.open_slots(cfg, received)
        if not offers:
            continue
        count = sum(loc in ctx.checked_locations for _, loc in offers)
        n_locked = sum(1 for i, loc in offers if i - 1 not in for_sale and loc not in ctx.checked_locations)
        bought += count
        total += len(offers)
        if level == "presence":
            continue
        if level == "category":
            lines.append(f"{merchant} · {count}/{len(offers)} bought" + (f" · {n_locked} locked" if n_locked else ""))
            continue
        for number, loc in offers:
            name = f"Archipelago Item {number}"
            locked = number - 1 not in for_sale and loc not in ctx.checked_locations
            item = ctx.locations_info.get(loc) if level == "full" and not locked else None
            if item is not None:
                try:
                    item_name = ctx.item_names.lookup_in_slot(item.item, item.player)
                except KeyError:  # reconnect can deliver scout data before the recipient's slot/game data
                    item_name = f"Item {item.item}"
                recipient = ctx.player_names.get(item.player, f"player {item.player}")
                name = f"{item_name} for {recipient}"
            currency = "Murk" if shop == "bazaar" else "runes"
            if loc in ctx.checked_locations:
                status = " · bought"
            else:
                status = " · locked (needs Small Jar Bazaar Stock)" if locked else ""
            lines.append(f"{merchant}: {name} ({cfg['price']:,} {currency}){status}")
    # orb_ap_items: AP cards in dormant power orbs (the next field-boss orb offers the first open one)
    orb_offers = [(i, by_flag[f]) for i, f in enumerate(((ctx.slot_data or {}).get("orb_ap") or {}).get("flags") or [], 1)
                  if f in by_flag]
    if orb_offers:
        taken = sum(loc in ctx.checked_locations for _, loc in orb_offers)
        bought += taken
        total += len(orb_offers)
        if level == "category":
            lines.append(f"Dormant power orbs · {taken}/{len(orb_offers)} taken")
        elif level != "presence":
            for number, loc in orb_offers:
                name = f"Archipelago Card {number}"
                item = ctx.locations_info.get(loc) if level == "full" else None
                if item is not None:
                    try:
                        item_name = ctx.item_names.lookup_in_slot(item.item, item.player)
                    except KeyError:
                        item_name = f"Item {item.item}"
                    name = f"{item_name} for {ctx.player_names.get(item.player, f'player {item.player}')}"
                status = " · taken" if loc in ctx.checked_locations else ""
                lines.append(f"Dormant power orb: {name}{status}")
    if level == "presence" and total:
        return [f"{bought}/{total} bought"]
    return lines


def armory_loadouts(api):
    """Read the same effective starting picks the client uses for each unlocked hero."""
    if api is None or not api.enabled():
        return []
    with api.lock:
        state = api.snapshot()
        picks = api.effective()
    labels = {kind: dict(entries) for kind, entries in state["unlocked"].items()}
    rows = []
    for hero, name in state["heroes"]:
        slots = []
        for key, kind, label in state["slot_defs"]:
            gid = picks.get(hero, {}).get(key)
            if gid is not None:
                slots.append(f"{label}: {labels[kind].get(gid, str(gid))}")
        rows.append(f"{name} — " + (" · ".join(slots) if slots else "Default starting kit"))
    return rows


RELIC_PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Relic Builder</title>
<style>
:root{--bg:#121216;--panel:#1c1c22;--panel2:#24242c;--fg:#e8e6e1;--dim:#8d8a84;--acc:#e8b84a;--ok:#5fb36b;--bad:#d9665b;
--red:#e67e73;--blue:#6f9bd8;--yellow:#e8cf5a;--green:#77bd87}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,Segoe UI,sans-serif}
header{padding:12px 16px;background:var(--panel);display:flex;gap:18px;align-items:center;flex-wrap:wrap}
h1{font-size:16px;margin:0}a{color:var(--dim)}
.pill{background:var(--panel2);padding:4px 10px;border-radius:12px}
main{max-width:980px;margin:0 auto;padding:16px;display:grid;gap:16px}
section{background:var(--panel);border-radius:8px;padding:14px}
h2{font-size:13px;margin:0 0 10px;color:var(--dim);text-transform:uppercase;letter-spacing:.05em}
.shells{display:flex;gap:8px;flex-wrap:wrap}
.shell{border:2px solid transparent;border-radius:8px;padding:8px 14px;background:var(--panel2);cursor:pointer;color:var(--fg)}
.shell.sel{border-color:currentColor}
.shellrow{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px;align-items:center}.shellrow b{width:70px;color:var(--dim);font-size:12px}
.curse{margin-top:6px}.curse select{border-color:#6b3a3a}
.rules{font-size:12px;padding:3px 9px;border-radius:10px;background:var(--panel2)}
.slots{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px}
.slot{background:var(--panel2);border-radius:6px;padding:10px}
input,select,button{font:inherit;color:var(--fg);background:#2c2c36;border:1px solid #3a3a46;border-radius:6px;padding:6px 8px;width:100%;box-sizing:border-box}
button{width:auto;cursor:pointer;padding:8px 16px}
button.primary{background:var(--acc);color:#1a1a1a;border:none;font-weight:600}
button:disabled{opacity:.45;cursor:not-allowed}
.msg{margin-top:10px;min-height:1.4em}.msg.ok{color:var(--ok)}.msg.bad{color:var(--bad)}
.groups{display:flex;gap:6px;flex-wrap:wrap}.g{padding:3px 9px;border-radius:10px;font-size:12px;background:var(--panel2);color:var(--dim)}
.g.on{color:#1a1a1a;background:var(--ok)}
small{color:var(--dim)}
</style></head><body>
<header><h1>Relic Builder</h1>
<span class="pill" id="builds">Builds: …</span><span class="rules" id="rules"></span><span class="pill" id="murk">Murk: …</span>
<button id="buy">Buy a build</button><a href="/">← map</a></header>
<main>
<section id="off" hidden><b>The relic builder isn't enabled for this seed.</b> <small>Set <code>relic_mode: relic_builder</code> in your YAML.</small></section>
<section><h2>1. Relic</h2><div id="shells"></div>
<small>Standard relics go in a chalice's slots 1-3, Deep of Night relics in slots 4-6. Deep relics carry a curse on each cursed slot.</small></section>
<section><h2>2. Effects (from your unlocked groups)</h2>
<input id="search" placeholder="Search effects…" style="margin-bottom:10px">
<div class="slots" id="slots"></div><div class="msg" id="warn"></div>
<small>⊘ = doesn't stack with itself: a second equipped relic with the same effect adds nothing.</small></section>
<section><button class="primary" id="craft">Craft relic</button>
<small style="margin-left:10px">Uses one Relic Build. The relic appears in your relic list (Roundtable, out of an expedition is safest).</small>
<div class="msg" id="result"></div></section>
<section><h2>Effect groups</h2><div class="groups" id="groups"></div>
<small>Locked groups unlock when you receive their "Relic Effects: …" item.</small></section>
<section><h2>Crafted</h2><div id="history"><small>Nothing yet.</small></div></section>
</main>
<script>
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let S = null, shell = null, picks = [0, 0, 0], curses = [0, 0, 0];
const socketColours = {Burning:'red', Drizzly:'blue', Luminous:'yellow', Tranquil:'green'};
async function load(){
  S = await (await fetch('/relics/state.json', {cache:'no-store'})).json();
  document.getElementById('off').hidden = S.enabled;
  document.getElementById('builds').textContent = `Builds: ${S.counts.available}`;
  document.getElementById('rules').textContent = S.rules ? "Game's relic rules: ON" : 'Relic rules: off (build anything)';
  const lim = S.purchase_limit, bought = S.counts.bought, capped = lim !== null && bought >= lim;
  document.getElementById('murk').textContent = `Murk: ${S.murk ?? '?'}` + (S.cost && lim !== 0 ? ` · build costs ${S.cost}` : '')
    + (lim !== null && lim > 0 ? ` · bought ${bought}/${lim}` : '');
  const buy = document.getElementById('buy');
  buy.disabled = !S.enabled || !S.cost || capped || (S.murk !== null && S.murk < S.cost);
  buy.textContent = capped ? (lim === 0 ? 'Buying off' : 'Purchase limit reached') : 'Buy a build';
  if(!shell || !S.shells[shell]) shell = Object.keys(S.shells)[0];
  const row = deep => Object.entries(S.shells).filter(([,v]) => v.deep === deep).map(([k,v]) => {
    const colour = socketColours[v.colour];
    return `<button class="shell ${k===shell?'sel':''}" style="color:var(--${colour})" data-k="${esc(k)}">${esc(deep ? k.replace('Deep ','') : k)} · ${colour}</button>`;
  }).join('');
  document.getElementById('shells').innerHTML = `<div class="shellrow"><b>Standard</b>${row(false)}</div><div class="shellrow"><b>Deep</b>${row(true)}</div>`;
  document.querySelectorAll('.shell').forEach(b => b.onclick = () => { shell = b.dataset.k; curses = [0,0,0]; load(); });
  document.getElementById('groups').innerHTML = S.all_groups.map(g => `<span class="g ${S.groups.includes(g)?'on':''}">${esc(g)}</span>`).join('');
  document.getElementById('history').innerHTML = S.history.length ? S.history.slice().reverse().map(h =>
    `<div><b>${esc(h.shell)}</b>: ${h.effects.map(esc).join(' · ')}</div>`).join('') : '<small>Nothing yet.</small>';
  renderSlots();
}
function renderSlots(){
  const q = document.getElementById('search').value.toLowerCase();
  const info = Object.fromEntries(S.effects.map(e => [e[0], e]));
  const cname = Object.fromEntries(S.curses);
  const slots = S.shells[shell].slots;
  const opts = (i, sel) => {
    const pool = slots[i].pos ? slots[i].pos.filter(id => info[id]) : S.effects.map(e => e[0]);
    const byGroup = {};
    for(const id of pool){ const [, label, group] = info[id]; if(q && !label.toLowerCase().includes(q) && !group.toLowerCase().includes(q) && +sel !== id) continue; (byGroup[group] ||= []).push([id,label]); }
    return '<option value="0">— empty —</option>' + Object.keys(byGroup).sort().map(g =>
      `<optgroup label="${esc(g)}">` + byGroup[g].map(([id,l]) => `<option value="${id}" ${+sel===id?'selected':''}>${esc(l)}${info[id][4] ? ' ⊘' : ''}</option>`).join('') + '</optgroup>').join('');
  };
  const copts = (i, sel) => '<option value="0">— no curse —</option>' + (slots[i].curse || []).map(id =>
    `<option value="${id}" ${+sel===id?'selected':''}>${esc(cname[id] || id)}</option>`).join('');
  document.getElementById('slots').innerHTML = [0,1,2].map(i => `<div class="slot"><small>Effect ${i+1}${slots[i].curse ? ' (cursed slot)' : ''}</small>
    <select data-i="${i}" class="eff">${opts(i, picks[i])}</select>
    ${slots[i].curse ? `<div class="curse"><small>Curse</small><select data-i="${i}" class="cur">${copts(i, curses[i])}</select></div>` : ''}</div>`).join('');
  document.querySelectorAll('#slots select.eff').forEach(s => s.onchange = () => { picks[+s.dataset.i] = +s.value; check(); });
  document.querySelectorAll('#slots select.cur').forEach(s => s.onchange = () => { curses[+s.dataset.i] = +s.value; check(); });
  check();
}
function check(){
  const sel = picks.filter(x => x); let warn = '';
  if(new Set(sel).size !== sel.length) warn = 'Same effect twice.';
  else if(S.rules){
    const seen = {};
    for(const id of sel){ const e = S.effects.find(x => x[0]===id); if(e && e[3] !== -1){ if(seen[e[3]]) warn = `"${e[1]}" can't be combined with "${seen[e[3]]}".`; seen[e[3]] = e[1]; } }
    const slots = S.shells[shell].slots;
    if(!warn && sel.length && sel.length < 3) warn = 'Relic rules: fill all three slots.';
    if(!warn && slots.some((s, i) => s.curse && picks[i] && !curses[i])) warn = 'Relic rules: each cursed slot needs a curse.';
  }
  const w = document.getElementById('warn'); w.textContent = warn; w.className = 'msg' + (warn ? ' bad' : '');
  document.getElementById('craft').disabled = !S.enabled || !sel.length || !!warn || S.counts.available <= 0;
}
document.getElementById('search').oninput = renderSlots;
document.getElementById('craft').onclick = async () => {
  const r = await (await fetch(`/relics/craft?shell=${encodeURIComponent(shell)}&e=${picks.join(',')}&c=${curses.join(',')}`, {cache:'no-store'})).json();
  const el = document.getElementById('result');
  el.className = 'msg ' + (r.ok ? 'ok' : 'bad');
  el.textContent = r.ok ? `Crafted! Check your relics. (read back: ${JSON.stringify(r.result.read_back)})` : r.error;
  if(r.ok){ picks = [0,0,0]; curses = [0,0,0]; }
  load();
};
document.getElementById('buy').onclick = async () => {
  const r = await (await fetch('/relics/buy', {cache:'no-store'})).json();
  const el = document.getElementById('result'); el.className = 'msg ' + (r.ok ? 'ok' : 'bad');
  el.textContent = r.ok ? 'Bought a Relic Build.' : r.error; load();
};
load(); setInterval(() => { if(document.activeElement.tagName !== 'SELECT' && document.activeElement.id !== 'search') load(); }, 5000);
</script></body></html>"""

ARMORY_PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Armory</title>
<style>
:root{--bg:#121216;--panel:#1c1c22;--panel2:#24242c;--fg:#e8e6e1;--dim:#8d8a84;--acc:#e8b84a;--ok:#5fb36b;--bad:#d9665b}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,Segoe UI,sans-serif}
header{padding:12px 16px;background:var(--panel);display:flex;gap:18px;align-items:center;flex-wrap:wrap}
h1{font-size:16px;margin:0}a{color:var(--dim)}
.pill{background:var(--panel2);padding:4px 10px;border-radius:12px}.pill.bad{color:var(--bad)}
main{max-width:980px;margin:0 auto;padding:16px;display:grid;gap:16px}
section{background:var(--panel);border-radius:8px;padding:14px}
h2{font-size:13px;margin:0 0 10px;color:var(--dim);text-transform:uppercase;letter-spacing:.05em}
.heroes{display:flex;gap:8px;flex-wrap:wrap}
.hero{border:2px solid transparent;border-radius:8px;padding:6px 12px;background:var(--panel2);cursor:pointer;color:var(--fg);font:inherit}
.hero.sel{border-color:var(--acc)}
.slots{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px}
.slot{background:var(--panel2);border-radius:6px;padding:8px 10px}.slot label{display:block;color:var(--dim);font-size:12px;margin-bottom:4px}
select,button{font:inherit;color:var(--fg);background:#2c2c36;border:1px solid #3a3a46;border-radius:6px;padding:6px 8px;width:100%;box-sizing:border-box}
button{width:auto;cursor:pointer;padding:8px 16px}button.primary{background:var(--acc);color:#1a1a1a;border:none;font-weight:600}
button:disabled{opacity:.45;cursor:not-allowed}
.msg{margin-top:10px;min-height:1.4em}.msg.ok{color:var(--ok)}.msg.bad{color:var(--bad)}
.list{display:flex;gap:6px;flex-wrap:wrap}.g{padding:3px 9px;border-radius:10px;font-size:12px;background:var(--panel2)}
small{color:var(--dim)}
</style></head><body>
<header><h1>Armory</h1><span class="pill" id="slots">Slots: …</span><a href="/">← map</a> <a href="/relics">Relic builder →</a></header>
<main>
<section id="off" hidden><b>The Armory isn't enabled for this seed.</b> <small>Set <code>armory: true</code> in your YAML.</small></section>
<section><h2>1. Nightfarer</h2><div class="heroes" id="heroes"></div></section>
<section><h2>2. Starting loadout</h2><div class="slots" id="slotgrid"></div>
<div style="margin-top:12px"><button class="primary" id="save">Save loadout</button> <button id="clear">Clear</button>
<small style="margin-left:8px">Applies from the next expedition. Each filled slot uses one Armory slot.</small></div>
<div class="msg" id="result"></div></section>
<section><h2>Unlocked</h2><div id="unl"><small>Nothing yet.</small></div></section>
</main>
<script>
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const EMPTY = '<small>Nothing yet. "Armory: ..." items unlock weapons, talismans and items.</small>';
let S = null, hero = null, draft = {}, dirty = false;
async function load(){
  try { S = await (await fetch('/armory/state.json', {cache:'no-store'})).json(); } catch(e){ return; }
  document.getElementById('off').hidden = !!S.enabled;
  if(!S.heroes) return;
  if(hero === null || !S.heroes.some(h => h[0] === hero)) hero = S.heroes.length ? S.heroes[0][0] : null;
  if(!dirty) draft = Object.assign({}, (S.loadouts||{})[hero] || {});
  render();
}
function used(){ return Object.values(draft).filter(v => v).length; }
function render(){
  document.getElementById('heroes').innerHTML = S.heroes.map(([h,n]) => `<button class="hero ${h===hero?'sel':''}" data-h="${h}">${esc(n)}</button>`).join('') || '<small>No Nightfarers yet.</small>';
  document.querySelectorAll('.hero').forEach(b => b.onclick = () => { hero = +b.dataset.h; dirty = false; draft = Object.assign({}, (S.loadouts||{})[hero] || {}); render(); });
  let over, label;
  if(S.caps){  // armory_slot_mode per_category: a limit per kind
    const kindOf = Object.fromEntries(S.slot_defs.map(([k, kind]) => [k, kind]));
    const n = {weapon:0, talisman:0, goods:0};
    Object.entries(draft).forEach(([k, v]) => { if(v && kindOf[k]) n[kindOf[k]]++; });
    over = Object.keys(n).some(k => n[k] > (S.caps[k] || 0));
    label = `Weapons ${n.weapon}/${S.caps.weapon} · Talismans ${n.talisman}/${S.caps.talisman} · Items ${n.goods}/${S.caps.goods}`;
  } else { over = used() > S.slots; label = `Slots: ${used()} / ${S.slots}`; }
  const sp = document.getElementById('slots'); sp.textContent = label; sp.className = 'pill' + (over ? ' bad' : '');
  document.getElementById('slotgrid').innerHTML = S.slot_defs.map(([k, kind, label]) => {
    const opts = (S.unlocked[kind]||[]).map(([g, l]) => `<option value="${g}" ${+draft[k]===g?'selected':''}>${esc(l)}</option>`).join('');
    return `<div class="slot"><label>${esc(label)}</label><select data-k="${k}"><option value="">(${k==='R1'?'signature weapon':'vanilla / empty'})</option>${opts}</select></div>`;
  }).join('');
  document.querySelectorAll('#slotgrid select').forEach(sel => sel.onchange = () => { draft[sel.dataset.k] = sel.value ? +sel.value : 0; dirty = true; render(); });
  document.getElementById('save').disabled = !S.enabled || hero === null || over;
  const U = S.unlocked, parts = [['Weapons','weapon'],['Talismans','talisman'],['Items','goods']].filter(([_,k]) => (U[k]||[]).length);
  document.getElementById('unl').innerHTML = parts.length ? parts.map(([t,k]) => `<b>${t}</b><div class="list" style="margin:6px 0 10px">${U[k].map(([g,l]) => `<span class="g">${esc(l)}</span>`).join('')}</div>`).join('') : EMPTY;
}
async function save(lo){
  const q = Object.entries(lo).filter(([k,v]) => v).map(([k,v]) => `&${k}=${v}`).join('');
  const r = await (await fetch(`/armory/save?hero=${hero}${q}`, {cache:'no-store'})).json();
  const el = document.getElementById('result'); el.className = 'msg ' + (r.ok ? 'ok' : 'bad');
  el.textContent = r.ok ? 'Saved. The next expedition starts with this loadout.' : r.error;
  if(r.ok) dirty = false; load();
}
document.getElementById('save').onclick = () => save(draft);
document.getElementById('clear').onclick = () => { draft = {}; save({}); };
load(); setInterval(() => { if(!dirty && document.activeElement.tagName !== 'SELECT') load(); }, 5000);
</script></body></html>"""

PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nightreign AP Map</title>
<style>
:root{--bg:#121216;--panel:#1c1c22;--fg:#e8e6e1;--dim:#8d8a84;--grid:#2c2c34;--check:#e8b84a;--killed:#5fb36b;
--boss:#6f9bd8;--poi:#55555f;--done:#7a7a84}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,Segoe UI,sans-serif}
header{padding:12px 16px;background:var(--panel);display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
h1{font-size:16px;margin:0}#sub{color:var(--dim)}
main{display:flex;gap:16px;padding:16px;flex-wrap:wrap}
#map{flex:1 1 560px;max-width:820px;background:var(--panel);border-radius:8px}
#list{flex:1 1 300px;max-height:85vh;overflow:auto}
.poi{padding:6px 8px;border-left:4px solid var(--poi);margin-bottom:6px;background:var(--panel);border-radius:4px}
.poi.check{border-color:var(--check)}.poi.killed{border-color:var(--killed)}.poi.boss{border-color:var(--boss)}
.poi small{color:var(--dim)}.legend span{margin-right:12px}.dot{display:inline-block;width:10px;height:10px;
border-radius:50%;margin-right:4px;vertical-align:middle}
svg text{font-size:11px;fill:var(--fg);paint-order:stroke;stroke:#000;stroke-width:3px}
.kits{display:flex;flex-wrap:wrap;gap:8px 24px;padding:0 16px}
.kits section{flex:1 1 300px;padding:4px 0 12px}.kits h2{margin:0 0 4px;font-size:15px}
.kits section div{white-space:pre-line;line-height:1.5}
</style></head><body>
<header><h1 id="title">Nightreign AP Map</h1><span id="sub">waiting for the client...</span>
<span class="legend"><span><i class="dot" style="background:var(--check)"></i>holds a check</span>
<span><i class="dot" style="background:var(--killed)"></i>cleared or collected</span>
<span><i class="dot" style="background:var(--boss)"></i>boss (no check left)</span>
<span><i class="dot" style="background:var(--poi)"></i>other POI</span></span>
<a href="/relics" style="color:var(--dim)">Relic builder →</a> <a href="/armory" style="color:var(--dim)">Armory →</a>
<span><label><input type="checkbox" id="fx"> flip ↔</label> <label><input type="checkbox" id="fz"> flip ↕</label></span></header>
<div id="prog" style="padding:8px 16px;color:var(--dim);font-size:13px"></div>
<div class="kits"><section id="shops" hidden><h2>Archipelago shops &amp; orbs</h2>
<div id="offers"></div></section>
<section id="kits" hidden><h2>Armory · next expedition</h2><div id="loadouts"></div></section>
<section id="dn" hidden><h2>Deep of Night</h2><div id="dninfo"></div>
<label>Next runs: <select id="dnpick"></select></label> <small id="dnmsg"></small></section>
<section id="results" hidden><h2>Result history</h2><div id="reslist"></div></section></div>
<div id="positionStatus" role="status" style="padding:0 16px"></div>
<main><svg id="map" viewBox="0 0 1000 1000"></svg><div id="list"></div></main>
<script>
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function kind(p){ if(p.killed) return 'killed'; if(p.open_checks.length) return 'check'; if(p.done_checks.length) return 'killed'; if(p.bosses.length) return 'boss'; return 'poi'; }
const color = {check:'var(--check)', killed:'var(--killed)', boss:'var(--boss)', poi:'var(--poi)'};
let placePlayer = null, missingSince = 0, fieldSeen = false;
function renderDeepNight(d){
  const hist = d.history || [], sm = d.summary || {};
  document.getElementById('results').hidden = !hist.length;
  document.getElementById('reslist').textContent = hist.length
    ? `${sm.runs} runs, ${sm.wins} wins · Deep of Night ${sm.don_wins}/${sm.don_runs}\n` + hist.join('\n') : '';
  document.getElementById('dn').hidden = !d.enabled;
  if(!d.enabled) return;
  document.getElementById('dninfo').textContent = `Depths ${d.lo}-${d.hi} unlocked (limit ${d.limit}, ${d.model}). `
    + `Next run: Depth ${d.next}.` + (d.goal ? ` Goal: ${d.goal}.` : '');
  const sel = document.getElementById('dnpick');
  if(document.activeElement === sel) return;
  const opts = [['max', `Highest unlocked (${d.hi})`]];
  for(let n = d.lo; n <= d.hi; n++) opts.push([String(n), `Depth ${n}`]);
  sel.innerHTML = opts.map(([v,l]) => `<option value="${v}" ${String(d.choice)===v?'selected':''}>${esc(l)}</option>`).join('');
  sel.disabled = d.lo === d.hi;
}
document.addEventListener('change', async ev => {
  if(ev.target.id !== 'dnpick') return;
  const msg = document.getElementById('dnmsg');
  try {
    const r = await (await fetch('/depth?d=' + encodeURIComponent(ev.target.value), {cache:'no-store'})).json();
    msg.textContent = r.ok ? 'Saved. It applies before your next departure.' : r.error;
  } catch(e) { msg.textContent = 'Companion not reachable.'; }
  ev.target.blur();
});
async function followPlayer(){
  let status = 'inactive';
  try {
    if (placePlayer && !document.hidden) {
      const res = await fetch('/player.json', {cache:'no-store', signal:AbortSignal.timeout(1500)});
      if (!res.ok) throw Error();
      const reading = await res.json();
      if (placePlayer) { placePlayer(reading.player); status = reading.status; }
    }
  } catch(e) {
    if (placePlayer) { placePlayer(null); status = 'unavailable'; }
  }
  if (status === 'tracked' || status === 'locating') fieldSeen = true;
  if (status === 'inactive') fieldSeen = false;
  const missing = status === 'locating' || (status === 'unavailable' && fieldSeen);
  missingSince = missing ? (missingSince || performance.now()) : 0;
  document.getElementById('positionStatus').textContent = missingSince && performance.now() - missingSince >= 2000
    ? (status === 'locating' ? 'Locating player. Move into open terrain to recover the marker.'
                             : 'Player data unavailable. Check that the game is running with the companion.') : '';
  setTimeout(followPlayer, 250);
}
async function tick(){
  const sub = document.getElementById('sub'), map = document.getElementById('map'), list = document.getElementById('list');
  let s;
  try {
    const res = await fetch('state.json', {cache:'no-store', signal:AbortSignal.timeout(2000)});
    if (!res.ok) throw Error();
    s = await res.json();
  } catch(e) {
    placePlayer = null; fieldSeen = false; missingSince = 0;
    for (const id of ['prog','positionStatus','map','list']) document.getElementById(id).replaceChildren();
    for (const id of ['shops','kits','dn','results']) document.getElementById(id).hidden = true;
    document.getElementById('title').textContent = 'Nightreign AP Map';
    sub.textContent = 'Companion disconnected. Waiting to reconnect.';
    return;
  }
  const pr = s.progress;
  const offers = s.shops || [];
  document.getElementById('shops').hidden = !offers.length;
  document.getElementById('offers').textContent = offers.join('\n');
  const loadouts = s.armory_loadouts || [];
  document.getElementById('kits').hidden = !loadouts.length;
  document.getElementById('loadouts').textContent = loadouts.join('\n');
  renderDeepNight(s.deep_night || {});
  const CN = {field:'Field bosses', night:'Night bosses', evergaol:'Evergaols', flask:'Flask charges', rise:"Sorcerer's Rises"};
  document.getElementById('prog').innerHTML = pr ? `<b style="color:var(--fg)">Checks ${pr.done}/${pr.total}</b> · `
    + Object.entries(pr.checks).sort().map(([c,[d,t]]) => `${esc(c)} ${d}/${t}`).join(' · ')
    + (Object.keys(pr.counters).length ? '<br>Counters: ' + Object.entries(pr.counters).map(([k,[v,n]]) => `${esc(CN[k]||k)} ${Math.min(v,n)}/${n}`).join(' · ') : '') : '';
  if(!s.in_expedition){ placePlayer=null; document.getElementById('title').textContent='Nightreign AP Map'; sub.textContent='Not in an expedition. The layout is detected when one starts.'; map.innerHTML=''; list.innerHTML=''; return; }
  document.getElementById('title').textContent = s.label;
  if(s.level === 'off'){ placePlayer=null; sub.textContent = 'Map info is off for this seed (/mapinfo to change).'; map.innerHTML=''; list.innerHTML=''; return; }
  const pattern = s.pattern == null ? `Possible patterns: ${s.candidates.join(', ')}` : `Pattern ${s.pattern}`;
  const nights = (s.night_pairs || []).map(([first, second]) => `Day 1: ${first} / Day 2: ${second}`);
  sub.textContent = [pattern, ...nights, `info: ${s.level||'full'}`].join(' · ');
  const [x0,x1,z0,z1] = s.bounds, pad = 40, span = Math.max(x1-x0, z1-z0);
  const fx = document.getElementById('fx').checked, fz = document.getElementById('fz').checked;
  const X = x => pad + (fx ? (x1-x) : (x-x0))/span*(1000-2*pad), Y = z => pad + (fz ? (z-z0) : (z1-z))/span*(1000-2*pad);
  let g = '';
  for(let gx=Math.ceil(x0/256)*256; gx<=x1; gx+=256) g += `<line x1="${X(gx)}" y1="0" x2="${X(gx)}" y2="1000" stroke="var(--grid)"/>`;
  for(let gz=Math.ceil(z0/256)*256; gz<=z1; gz+=256) g += `<line x1="0" y1="${Y(gz)}" x2="1000" y2="${Y(gz)}" stroke="var(--grid)"/>`;
  const order = {poi:0, boss:1, killed:2, check:3};
  const pois = [...s.pois].sort((a,b)=>order[kind(a)]-order[kind(b)]);
  for(const p of pois){
    const k = kind(p), r = k==='poi' ? 5 : 9;
    const tip = `${p.type||''}${p.map?' ('+p.map+')':''}${p.bosses.length?': '+p.bosses.join(', '):''}${p.open_checks.length?'\nChecks: '+p.open_checks.join(', '):''}${p.done_checks.length?'\nDone: '+p.done_checks.join(', '):''}`;
    g += `<g><title>${esc(tip)}</title><circle cx="${X(p.x)}" cy="${Y(p.z)}" r="${r}" fill="${color[k]}" ${p.certain?'':'stroke="#fff" stroke-dasharray="3 3" fill-opacity="0.5"'}/>`;
    if(k!=='poi') g += `<text x="${X(p.x)+12}" y="${Y(p.z)+4}">${esc(p.bosses[0]||p.map)}</text>`;
    g += `</g>`;
  }
  const prior = document.getElementById('playerMarker');
  const last = prior?.dataset.world ? JSON.parse(prior.dataset.world) : (prior ? null : s.player);
  map.innerHTML = g + '<g id="playerMarker" display="none"><title>You</title><circle r="12" fill="none" stroke="#191919" stroke-width="5"/>'
    + '<circle r="12" fill="none" stroke="#fff" stroke-width="2"/><circle r="4" fill="#fff"/><text x="14" y="-10">You</text></g>';
  const marker = document.getElementById('playerMarker');
  placePlayer = world => {
    if (!world) { marker.setAttribute('display','none'); delete marker.dataset.world; return; }
    const inside = value => Math.min(987, Math.max(13, value));
    marker.setAttribute('transform', `translate(${inside(X(world[0]))} ${inside(Y(world[1]))})`);
    marker.dataset.world = JSON.stringify(world);
    marker.removeAttribute('display');
  };
  placePlayer(last);
  const rows = [...s.pois].filter(p=>p.bosses.length).sort((a,b)=>order[kind(b)]-order[kind(a)]);
  const pool = (s.pool && s.pool.length) ? `<div class="poi check" style="border-color:#e8b84a"><b>This run's expedition checks</b>`
    + s.pool.map(p => `<br><small>${p.done ? '✓ ' : ''}${esc(p.label)} → ${esc(p.where)}</small>`).join('') + `</div>` : '';
  list.innerHTML = pool + rows.map(p => `<div class="poi ${kind(p)}"><b>${p.bosses.length>1?'One of: ':''}${esc(p.bosses.join(', '))}</b> <small>${esc(p.type||'')} ${esc(p.map)}${p.certain?'':' (maybe)'}</small>`
    + (p.open_checks.length ? `<br><small>Check: ${p.open_checks.map(esc).join('<br>')}</small>` : '')
    + (p.killed ? `<br><small>killed this run</small>` : '') + `</div>`).join('') || '<small>No boss POIs on this layout.</small>';
}
for(const id of ['fx','fz']){ const el = document.getElementById(id);
  try { el.checked = localStorage.getItem('nrap_'+id) === '1'; } catch(e){}
  el.onchange = () => { try { localStorage.setItem('nrap_'+id, el.checked ? '1' : '0'); } catch(e){} tick(); }; }
tick(); setInterval(tick, 3000); followPlayer();
</script></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def hero_reply(self, status, message):
        body = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        from urllib.parse import parse_qs
        from .hero_session import StaleSelection
        paths = {"/hero-builder/equip", "/hero-builder/draft", "/hero-builder/apply", "/hero-builder/discard"}
        if self.path not in paths:
            self.send_error(404)
            return
        port = self.server.server_address[1]
        legacy = self.path == "/hero-builder/equip"
        supported = ("1", "2") if legacy else ("3",)
        if (self.headers.get("Host") != f"127.0.0.1:{port}" or self.headers.get("Origin") is not None
                or self.headers.get("X-NR-Hero-Builder") not in supported):
            self.hero_reply(403, "Open Hero Builder in the Nightreign overlay.")
            return
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.hero_reply(415, "Expected a form submission.")
            return
        api = HERO_API
        if not api:
            self.hero_reply(409, "Hero Builder is unavailable for this connection.")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError("Invalid request size.")
            fields = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True,
                              strict_parsing=True, max_num_fields=4)
            edit_slot = legacy or self.path == "/hero-builder/draft"
            expected = {"scope", "revision", "part", "donor"} if edit_slot else {"scope", "revision"}
            if set(fields) != expected or any(len(values) != 1 for values in fields.values()):
                raise ValueError("Invalid Hero Builder form fields.")
            scope, revision = fields["scope"][0], fields["revision"][0]
            if edit_slot:
                edit = api.equip if legacy else api.edit_draft
                result = edit(scope, revision, fields["part"][0], fields["donor"][0] or None)
            else:
                result = api.finish_draft(scope, revision, apply=self.path == "/hero-builder/apply")
        except StaleSelection as e:
            self.hero_reply(409, str(e))
        except ValueError as e:
            self.hero_reply(400, str(e))
        except OSError:
            self.hero_reply(500, "Could not save the selection.")
        else:
            self.hero_state_reply(result)

    def hero_state_reply(self, snapshot):
        # First-generation panels only understand the original keys. They still
        # display the location message and their POST goes through the same guard.
        if self.headers.get("X-NR-Hero-Builder") not in ("2", "3"):
            snapshot = "".join(line for line in snapshot.splitlines(keepends=True) if not line.startswith("access\t"))
        self.hero_reply(200, snapshot)

    def do_GET(self) -> None:  # noqa: N802
        from urllib.parse import parse_qs, urlsplit
        url = urlsplit(self.path)
        q = parse_qs(url.query)
        if url.path == "/hero-builder/state":
            api = HERO_API
            version = self.headers.get("X-NR-Hero-Builder")
            if api and version in ("1", "2") and (api.config["version"] >= 3 or api.config.get("rebuild_cost") == "token"):
                self.hero_state_reply("disabled\tUpdate the overlay to edit this seed with Apply Build.\n")
            else:
                self.hero_state_reply(api.snapshot(editor=version == "3") if api else
                                      "disabled\tHero Builder is off for this connection\n")
            return
        if url.path == "/state.json":
            body = json.dumps({**STATE, "armory_loadouts": armory_loadouts(ARMORY_API)}).encode()
            ctype = "application/json"
        elif url.path == "/player.json":
            from .client import _get
            body = json.dumps(live_map_player(STATE, _get)).encode()
            ctype = "application/json"
        elif url.path == "/depth":
            res = DEPTH_SET(q.get("d", [""])[0]) if DEPTH_SET else {"ok": False, "error": "client not connected"}
            body, ctype = json.dumps(res).encode(), "application/json"
        elif url.path in ("/", "/index.html"):
            body, ctype = PAGE.encode(), "text/html; charset=utf-8"
        elif url.path == "/relics":
            body, ctype = RELIC_PAGE.encode(), "text/html; charset=utf-8"
        elif url.path.startswith("/relics/") and RELIC_API is None:
            body, ctype = json.dumps({"enabled": False, "ok": False, "error": "client not connected"}).encode(), \
                "application/json"
        elif url.path == "/relics/state.json":
            body, ctype = json.dumps(RELIC_API.snapshot()).encode(), "application/json"
        elif url.path == "/relics/craft":
            num = lambda key: [int(x) if x.strip().lstrip("-").isdigit() else 0  # noqa: E731
                               for x in (q.get(key, [""])[0]).split(",")] if q.get(key) else []
            body, ctype = json.dumps(RELIC_API.craft(q.get("shell", [""])[0], num("e"), num("c"))).encode(), \
                "application/json"
        elif url.path == "/relics/buy":
            body, ctype = json.dumps(RELIC_API.buy()).encode(), "application/json"
        elif url.path == "/armory":
            body, ctype = ARMORY_PAGE.encode(), "text/html; charset=utf-8"
        elif url.path.startswith("/armory/") and ARMORY_API is None:
            body, ctype = json.dumps({"enabled": False, "ok": False, "error": "client not connected"}).encode(), \
                "application/json"
        elif url.path == "/armory/state.json":
            body, ctype = json.dumps(ARMORY_API.snapshot()).encode(), "application/json"
        elif url.path == "/armory/save":
            try:
                hero = int(q.get("hero", ["0"])[0])
                lo = {k: int(v[0]) for k, v in q.items() if k != "hero" and v and v[0].isdigit()}
                res = ARMORY_API.save(hero, lo)
            except ValueError:
                res = {"ok": False, "error": "bad request"}
            body, ctype = json.dumps(res).encode(), "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:  # keep the client console quiet
        pass


def start() -> Optional[str]:
    """Start the page server once; returns its URL (None if the port is taken)."""
    global _server
    if _server is None:
        try:
            _server = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
        except OSError:
            return None
        threading.Thread(target=_server.serve_forever, name="nightreign-map", daemon=True).start()
    return f"http://127.0.0.1:{PORT}/"
