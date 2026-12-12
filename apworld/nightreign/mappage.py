"""Companion map page: http://127.0.0.1:38302/ (local only). Shows the detected layout's POIs and which still
hold Archipelago checks. Served from a stdlib HTTP server thread; the client updates `STATE` every sync."""
from __future__ import annotations

import json
import math
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

PORT = 38302
STATE: dict = {"in_expedition": False}
RELIC_API = None  # set by the client: relics.RelicBuilder (snapshot / craft / buy)
ARMORY_API = None  # set by the client: armory.Armory (snapshot / save)
HERO_API = None  # set only for a connected Hero Builder seed
DEPTH_SET = None  # set by the client: NightreignContext.set_depth_choice (Deep of Night depth picker)
HEIGHT_SET = None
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


def ordinary_purchases(ctx, level):
    """The vanilla item names are shared by other shops; list check status against the merchant instead."""
    from .merchant_data import MERCHANT_ROWS
    purchases = [(loc, MERCHANT_ROWS[flag]) for loc, flag in ctx.location_flags.items() if flag in MERCHANT_ROWS]
    purchases.sort(key=lambda entry: entry[1][:2])
    taken = sum(loc in ctx.checked_locations for loc, _ in purchases)
    lines = []
    if level == "category" and purchases:
        lines.append(f"Ordinary merchant purchases · {taken}/{len(purchases)} checked")
    elif level in ("check", "full"):
        for loc, (merchant, item, price, _) in purchases:
            mark = "bought" if loc in ctx.checked_locations else "open check"
            lines.append(f"{merchant}: {item} ({price:,} runes) · {mark}")
    return taken, len(purchases), lines


def shop_inventory(ctx, level):
    """Format seed-configured shop slots at the requested spoiler level, including while in the Hold."""
    from . import SHOP_AP_SLOTS, shopap

    if level == "off":
        return []
    by_flag = {flag: loc for loc, flag in ctx.location_flags.items()}
    lines = []
    total = bought = 0
    sd = ctx.slot_data or {}
    shared_flags = set((sd.get("shared_merchant") or {}).get("flags", ()))
    if shared_flags:
        shared_done = sum(by_flag.get(f) in ctx.checked_locations for f in shared_flags)
        bought += shared_done
        total += len(shared_flags)
        if level != "presence":
            lines.append(f"Shared expedition merchant checks · {shared_done}/{len(shared_flags)} bought")
    for shop, cfg in shopap.shop_configs(sd, getattr(ctx, "merchant_deals", {})).items():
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
        if not shared_flags.intersection(cfg["flags"]):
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
    purchased, ordinary_count, ordinary_lines = ordinary_purchases(ctx, level)
    bought += purchased
    total += ordinary_count
    lines.extend(ordinary_lines)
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
:root{--bg:#06070c;--bg2:#0b0e18;--panel:rgba(17,20,33,.82);--panel2:#151a2a;--panel3:#1c2236;--line:#262d44;--line2:#353d5a;
--fg:#ece6d6;--dim:#8f8a7c;--faint:#5d5a52;--acc:#d8b062;--acc2:#f3d791;--ok:#7fc58e;--bad:#e2725f;
--red:#e0604f;--blue:#5b97ea;--yellow:#e9c54b;--green:#5fc27f;--deep:#9b6cf2;--curse:#c9473f;
--serif:"Cinzel","Trajan Pro","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif}
*{box-sizing:border-box}
html{color-scheme:dark}
body{margin:0;min-height:100vh;color:var(--fg);font:14px/1.5 system-ui,"Segoe UI",sans-serif;
background:radial-gradient(1200px 600px at 15% -10%,#18213d 0%,transparent 60%),radial-gradient(900px 500px at 100% 0%,#1c1430 0%,transparent 55%),linear-gradient(#06070c,#05060a) fixed;background-color:var(--bg)}
a{color:var(--dim);text-decoration:none}a:hover{color:var(--acc2)}
small{color:var(--dim)}code{color:var(--acc2)}
header{position:sticky;top:0;z-index:5;display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;padding:12px 20px;
background:linear-gradient(rgba(8,10,18,.95),rgba(8,10,18,.82));backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
header::after{content:"";position:absolute;left:0;right:0;bottom:-1px;height:1px;background:linear-gradient(90deg,transparent,var(--acc) 30%,var(--acc) 70%,transparent);opacity:.45}
.brand{display:flex;align-items:center;gap:10px;margin-right:auto}
.brand svg{width:26px;height:26px;color:var(--acc);filter:drop-shadow(0 0 6px rgba(216,176,98,.5))}
h1{margin:0;font:600 19px/1 var(--serif);letter-spacing:.12em;text-transform:uppercase;color:var(--acc2)}
.chip{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;background:var(--panel2);border:1px solid var(--line);font-size:12.5px;white-space:nowrap}
.chip b{color:var(--acc2);font-size:14px}
#builds b{font-size:16px}
.rules{font-size:12px;padding:5px 11px;border-radius:999px;border:1px solid var(--line2);color:var(--acc2);background:rgba(216,176,98,.07)}
main{max-width:1180px;margin:0 auto;padding:20px 16px 48px;display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:18px;align-items:start}
.col{display:grid;gap:18px;min-width:0}
.side{position:sticky;top:76px}
section{position:relative;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px;box-shadow:0 10px 30px rgba(0,0,0,.35)}
section.off{border-color:var(--bad);background:rgba(60,20,20,.5)}
h2{display:flex;align-items:center;gap:10px;margin:0 0 14px;font:600 13px/1.2 var(--serif);letter-spacing:.16em;text-transform:uppercase;color:var(--acc)}
h2 .n{display:grid;place-items:center;width:24px;height:24px;border-radius:50%;border:1px solid var(--acc);color:var(--acc2);font-size:12px;letter-spacing:0;box-shadow:0 0 10px rgba(216,176,98,.25)}
h2{flex-wrap:wrap}h2 .sub{margin-left:auto;font:12px system-ui,sans-serif;letter-spacing:0;text-transform:none;color:var(--dim)}
.steps{display:flex;gap:6px;align-items:center;list-style:none;margin:0;padding:0;font-size:12px;color:var(--dim)}
.steps li{display:flex;align-items:center;gap:6px}
.steps li+li::before{content:"";width:22px;height:1px;background:var(--line2)}
.steps i{display:grid;place-items:center;width:18px;height:18px;border-radius:50%;border:1px solid var(--line2);font-style:normal;font-size:10px}
.steps li.done i{background:var(--acc);border-color:var(--acc);color:#1a1408}
.steps li.done{color:var(--fg)}
/* step 1: shells */
.shellrow{display:grid;grid-template-columns:78px minmax(0,1fr);gap:10px;align-items:start;margin-bottom:12px}
.shellrow>b{padding-top:12px;font:600 11px var(--serif);letter-spacing:.14em;text-transform:uppercase;color:var(--dim)}
.shellrow.deeprow>b{color:var(--deep)}
.shellgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(132px,1fr));gap:8px}
.shell{--c:var(--acc);position:relative;display:flex;align-items:center;gap:9px;padding:9px 10px;border-radius:10px;cursor:pointer;text-align:left;
color:var(--fg);background:linear-gradient(160deg,var(--panel3),var(--panel2));border:1px solid var(--line);font:inherit;transition:border-color .15s,transform .15s,box-shadow .15s}
.shell:hover{border-color:color-mix(in srgb,var(--c) 60%,var(--line));transform:translateY(-1px)}
.shell.sel{border-color:var(--c);box-shadow:0 0 0 1px var(--c),0 0 18px color-mix(in srgb,var(--c) 35%,transparent);background:linear-gradient(160deg,color-mix(in srgb,var(--c) 16%,var(--panel3)),var(--panel2))}
.shell.deep{background:linear-gradient(160deg,#1d1530,#12101f)}
.shell.deep.sel{background:linear-gradient(160deg,color-mix(in srgb,var(--c) 14%,#22163a),#12101f)}
.shell .gem{width:24px;height:28px;flex:none}
.shell .nm{display:block;font-weight:600;font-size:13px;line-height:1.2}
.shell .meta{display:flex;gap:3px;align-items:center;font-size:11px;color:var(--dim)}
.pip{width:7px;height:7px;border-radius:50%;background:var(--curse);box-shadow:0 0 5px var(--curse)}
.gem{color:var(--c);filter:drop-shadow(0 0 5px color-mix(in srgb,var(--c) 55%,transparent))}
.deep .gem{filter:drop-shadow(0 0 5px var(--deep)) drop-shadow(0 0 2px var(--c))}
/* step 2: slots */
.slots{display:grid;gap:10px}
.slot{position:relative;display:grid;gap:8px;padding:12px 12px 12px 48px;border-radius:12px;background:var(--panel2);border:1px solid var(--line)}
.slot::before{content:attr(data-n);position:absolute;left:10px;top:30px;display:grid;place-items:center;width:28px;height:28px;
clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%);background:color-mix(in srgb,var(--c,var(--acc)) 22%,var(--panel3));color:var(--c,var(--dim));font:700 12px var(--serif)}
.slot.filled::before{background:var(--c);color:#0b0d16}
.slot.filled{border-color:color-mix(in srgb,var(--c) 45%,var(--line))}
.picker{position:relative}
.picker label{display:flex;gap:8px;align-items:center;margin-bottom:4px;font-size:11.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim)}
.picker.cursed label{color:var(--curse)}
.picker input{width:100%;padding:10px 12px 10px 34px;border-radius:9px;font:inherit;font-size:14px;color:var(--fg);
background:#0c0f1a url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' fill='none' stroke='%238f8a7c' stroke-width='2'%3E%3Ccircle cx='7' cy='7' r='5'/%3E%3Cpath d='m11 11 4 4'/%3E%3C/svg%3E") no-repeat 11px 50%;
border:1px solid var(--line2);outline:none;transition:border-color .15s,box-shadow .15s}
.picker input:focus{border-color:var(--acc);box-shadow:0 0 0 3px rgba(216,176,98,.15)}
.picker.cursed input{border-color:#4a2228;background-color:#140b10}
.picker.cursed input:focus{border-color:var(--curse);box-shadow:0 0 0 3px rgba(201,71,63,.18)}
.picker.has input{border-color:color-mix(in srgb,var(--c,var(--acc)) 55%,var(--line2))}
.picker.cursed.has input{border-color:var(--curse)}
.matches{position:absolute;z-index:6;left:0;right:0;top:calc(100% + 4px);max-height:22em;overflow:auto;padding:4px;
background:#0d111d;border:1px solid var(--line2);border-radius:10px;box-shadow:0 18px 40px rgba(0,0,0,.6)}
.matches [role=option],.matches small{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:8px 10px;border-radius:7px;cursor:pointer}
.matches small{cursor:default}
.matches [role=option] .t{flex:1 1 220px}
.matches [aria-selected=true],.matches [role=option]:hover{background:var(--panel3);color:var(--acc2)}
.matches mark{background:none;color:var(--acc2);font-weight:700;text-decoration:underline;text-decoration-color:rgba(216,176,98,.5);text-underline-offset:2px}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:10.5px;letter-spacing:.03em;color:var(--dim);border:1px solid var(--line2);background:rgba(255,255,255,.02);white-space:nowrap}
.tag.tier{color:var(--acc);border-color:rgba(216,176,98,.35)}
.tag.ns{color:#e7a35c;border-color:rgba(231,163,92,.4)}
.tag.cur{color:var(--curse);border-color:rgba(201,71,63,.45)}
.msg{min-height:1.4em;margin-top:10px;font-size:13px}.msg:empty{display:none}
.msg.ok{color:var(--ok)}.msg.bad{color:var(--bad)}
#warn{color:#e9b46a}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:12px;font-size:12px;color:var(--dim)}
/* step 3: preview + craft */
.forge{display:grid;grid-template-columns:150px 1fr;gap:18px;align-items:center}
.relic{--c:var(--acc);position:relative;display:grid;place-items:center;height:170px;border-radius:12px;
background:radial-gradient(circle at 50% 46%,color-mix(in srgb,var(--c) 28%,transparent),transparent 62%),#090b14;border:1px solid var(--line)}
.relic .gem{width:84px;height:100px;animation:breathe 4s ease-in-out infinite}
.relic.deep{background:radial-gradient(circle at 50% 46%,color-mix(in srgb,var(--c) 22%,transparent),transparent 45%),radial-gradient(circle at 50% 50%,rgba(155,108,242,.32),transparent 70%),#0b0816;border-color:#3a2a5e}
.relic.deep .gem{filter:drop-shadow(0 0 14px var(--deep)) drop-shadow(0 0 4px var(--c))}
.relic .lbl{position:absolute;bottom:8px;left:0;right:0;text-align:center;font:600 10.5px var(--serif);letter-spacing:.14em;text-transform:uppercase;color:var(--dim)}
@keyframes breathe{50%{transform:translateY(-3px) scale(1.03)}}
@media (prefers-reduced-motion:reduce){.relic .gem{animation:none}}
.pv h3{margin:0 0 2px;font:600 17px var(--serif);letter-spacing:.06em;color:var(--fg)}
.pv .kind{font-size:12px;color:var(--dim);margin-bottom:10px}
.pv ol{list-style:none;margin:0 0 14px;padding:0;display:grid;gap:5px}
.pv li{display:flex;gap:8px;align-items:baseline;font-size:13.5px}
.pv li::before{content:"";flex:none;width:7px;height:7px;transform:rotate(45deg) translateY(-1px);background:var(--c,var(--acc));box-shadow:0 0 6px var(--c,var(--acc))}
.pv li.empty{color:var(--faint)}.pv li.empty::before{background:none;border:1px solid var(--faint);box-shadow:none}
.pv li.cur{padding-left:16px;color:var(--curse);font-size:12.5px}.pv li.cur::before{background:var(--curse);box-shadow:0 0 6px var(--curse)}
.craftrow{display:flex;flex-wrap:wrap;gap:10px 14px;align-items:center}
button{font:inherit;cursor:pointer;border-radius:9px;color:var(--fg);background:var(--panel3);border:1px solid var(--line2);padding:8px 14px;transition:filter .15s,box-shadow .15s}
button:hover:not(:disabled){filter:brightness(1.15)}
button:disabled{opacity:.42;cursor:not-allowed}
button.primary{padding:11px 26px;border:1px solid #f0d68f;color:#1b1407;font:700 14px var(--serif);letter-spacing:.14em;text-transform:uppercase;
background:linear-gradient(#f3d791,#c99a45);box-shadow:0 0 0 1px rgba(0,0,0,.4) inset,0 6px 22px rgba(216,176,98,.32)}
button.primary:hover:not(:disabled){box-shadow:0 0 0 1px rgba(0,0,0,.4) inset,0 6px 30px rgba(216,176,98,.55)}
#buy{font-size:12.5px;padding:6px 12px}
/* side: groups + history */
.groups{display:flex;flex-wrap:wrap;gap:6px}
.g{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;font-size:12px;color:var(--faint);border:1px dashed var(--line2)}
.g::before{content:"";width:6px;height:6px;border-radius:50%;border:1px solid var(--faint)}
.g.on{color:var(--fg);border:1px solid rgba(216,176,98,.45);background:rgba(216,176,98,.08)}
.g.on::before{background:var(--acc);border-color:var(--acc);box-shadow:0 0 6px var(--acc)}
#groupHint{display:block;margin-top:10px}
.hist{display:grid;gap:8px;max-height:460px;overflow:auto}
.card{--c:var(--acc);position:relative;padding:10px 12px 10px 14px;border-radius:10px;background:var(--panel2);border:1px solid var(--line);overflow:hidden}
.card::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--c);box-shadow:0 0 10px var(--c)}
.card.deep{background:linear-gradient(160deg,#1a1330,var(--panel2))}
.card b{display:block;font:600 12.5px var(--serif);letter-spacing:.06em;color:var(--c);margin-bottom:3px}
.card div{font-size:12.5px;line-height:1.45}.card div.cur{color:var(--curse)}
@media (max-width:920px){main{grid-template-columns:1fr}.side{position:static}}
@media (max-width:560px){header{position:static;padding:10px 16px}.chip,.rules{white-space:normal}.steps{display:none}h2 .sub{margin-left:0;width:100%}.shellgrid{grid-template-columns:repeat(2,minmax(0,1fr))}.shellrow{grid-template-columns:minmax(0,1fr)}.shellrow>b{padding:0}
.forge{grid-template-columns:1fr}.relic{height:140px}.slot{padding-left:12px}.slot::before{display:none}section{padding:14px}}
</style></head><body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
<symbol id="gem" viewBox="0 0 100 120"><polygon points="50,4 92,38 78,104 50,116 22,104 8,38" fill="currentColor" opacity=".35"/>
<polygon points="50,4 92,38 50,50 8,38" fill="currentColor"/><polygon points="8,38 50,50 22,104" fill="currentColor" opacity=".72"/>
<polygon points="92,38 78,104 50,50" fill="currentColor" opacity=".5"/><polygon points="22,104 50,50 78,104 50,116" fill="currentColor" opacity=".85"/>
<polygon points="50,4 70,21 50,30 30,21" fill="#fff" opacity=".35"/><polygon points="50,4 92,38 78,104 50,116 22,104 8,38" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="1.5"/></symbol>
</defs></svg>
<header><div class="brand"><svg viewBox="0 0 100 120"><use href="#gem"/></svg><h1>Relic Builder</h1></div>
<ol class="steps" id="steps"><li class="done"><i>1</i>Vessel</li><li id="st2"><i>2</i>Effects</li><li id="st3"><i>3</i>Craft</li></ol>
<span class="chip" id="builds">Builds: …</span><span class="rules" id="rules"></span><span class="chip" id="murk">Murk: …</span>
<button id="buy">Buy a build</button><a href="/">← map</a></header>
<main><div class="col">
<section id="off" class="off" hidden><b>The relic builder isn't enabled for this seed.</b> <small>Set <code>relic_mode: relic_builder</code> in your YAML.</small></section>
<section><h2><span class="n">1</span>Choose a relic<span class="sub">Standard → chalice slots 1-3 · Deep → slots 4-6</span></h2><div id="shells"></div>
<small>Deep of Night: effects marked <span class="tag cur">☠ curse</span> carry a curse. The relic's size and curse count follow your effects.</small></section>
<section><h2><span class="n">2</span>Bind effects<span class="sub" id="slotSub"></span></h2>
<div class="slots" id="slots"></div><div class="msg" id="warn"></div>
<div class="legend"><span><span class="tag ns">⊘ no stack</span> a second equipped relic with the same effect adds nothing</span><span>Type any fragment, e.g. <code>fp rest</code></span></div></section>
<section><h2><span class="n">3</span>Craft</h2>
<div class="forge"><div class="relic" id="relicArt"><svg class="gem" viewBox="0 0 100 120"><use href="#gem"/></svg><span class="lbl" id="relicLbl"></span></div>
<div class="pv" id="preview"></div></div>
<div class="craftrow"><button class="primary" id="craft">Craft relic</button>
<small>Uses one Relic Build. The relic appears in your relic list (at the Roundtable, outside an expedition, is safest).</small></div>
<div class="msg" id="result"></div>
<div id="pending" hidden class="msg bad"><span id="ptext"></span><br>
<button id="arrived">It arrived</button> <button id="missing">It did not arrive</button></div></section>
</div><aside class="col side">
<section><h2>Effect groups<span class="sub" id="groupCount"></span></h2><div class="groups" id="groups"></div>
<small id="groupHint">Locked groups unlock when you receive their "Relic Effects: …" item.</small></section>
<section><h2>Crafted</h2><div class="hist" id="history"><small>Nothing yet.</small></div></section>
</aside></main>
<script>
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let S = null, shell = null, picks = [0, 0, 0], curses = [0, 0, 0];
let busy = false;  // one request at a time: a double click must not send a second craft or purchase
const socketColours = {Burning:'red', Drizzly:'blue', Luminous:'yellow', Tranquil:'green'};
const clean = s => String(s).replace(/\s+/g, ' ').trim();
const gemSvg = '<svg class="gem" viewBox="0 0 100 120" aria-hidden="true"><use href="#gem"/></svg>';
const isBearing = id => !!id && (S.curse_bearing || []).includes(id);
// The curse picker of slot i: next to a curse-bearing effect on a Deep relic (any slot in Super Free).
function curseShown(i){
  const v = S.shells[shell], slot = v.slots[i];
  if(!slot || !slot.curse) return false;
  return S.super_free ? true : v.deep && isBearing(picks[i]);
}
const colourOf = name => { const base = name.replace(/^Deep /, '').replace(/ \(.*\)$/, ''); return socketColours[base] || 'acc'; };
async function load(){
  S = await (await fetch('/relics/state.json', {cache:'no-store'})).json();
  document.getElementById('off').hidden = S.enabled;
  document.getElementById('builds').innerHTML = `Builds <b>${esc(S.counts.available)}</b>`;
  document.getElementById('rules').textContent = S.rules ? "Game's relic rules: ON" : S.super_free ? 'Super Free · full catalog' : 'Free · unlocked groups';
  document.getElementById('groupHint').hidden = !!S.super_free;
  const lim = S.purchase_limit, bought = S.counts.bought, capped = lim !== null && bought >= lim;
  document.getElementById('murk').textContent = `Murk: ${S.murk ?? '?'}` + (S.cost && lim !== 0 ? ` · build costs ${S.cost}` : '')
    + (lim !== null && lim > 0 ? ` · bought ${bought}/${lim}` : '');
  const buy = document.getElementById('buy');
  buy.disabled = !S.enabled || !S.cost || capped || (S.murk !== null && S.murk < S.cost);
  buy.textContent = capped ? (lim === 0 ? 'Buying off' : 'Purchase limit reached') : 'Buy a build';
  if(!shell || !S.shells[shell]) shell = Object.keys(S.shells)[0];
  const row = deep => Object.entries(S.shells).filter(([,v]) => v.deep === deep).map(([k,v]) => {
    const colour = socketColours[v.colour];
    const meta = deep ? '<span class="pip"></span> curse per ☠ effect' : colour;
    return `<button class="shell ${deep?'deep':''} ${k===shell?'sel':''}" style="--c:var(--${colour})" data-k="${esc(k)}" title="${esc(k)}">${gemSvg}<span><span class="nm">${esc(v.colour)}</span><span class="meta">${meta}</span></span></button>`;
  }).join('');
  document.getElementById('shells').innerHTML = `<div class="shellrow"><b>Standard</b><div class="shellgrid">${row(false)}</div></div><div class="shellrow deeprow"><b>Deep</b><div class="shellgrid">${row(true)}</div></div>`;
  document.querySelectorAll('.shell').forEach(b => b.onclick = () => {
    shell = b.dataset.k;
    const slots = S.shells[shell].slots;
    picks = picks.map((id,i) => !slots[i].pos || slots[i].pos.includes(id) ? id : 0);
    curses = curses.map((id,i) => slots[i].curse?.includes(id) && curseShown(i) ? id : 0);
    document.querySelectorAll('.shell').forEach(el => el.classList.toggle('sel', el === b));
    renderSlots();
  });
  document.getElementById('groups').innerHTML = S.all_groups.map(g => `<span class="g ${S.groups.includes(g)?'on':''}">${esc(g)}</span>`).join('');
  document.getElementById('groupCount').textContent = `${S.groups.length}/${S.all_groups.length} unlocked`;
  document.getElementById('history').innerHTML = S.history.length ? S.history.slice().reverse().map(h => {
    const deep = /^Deep /.test(h.shell);
    return `<div class="card ${deep?'deep':''}" style="--c:var(--${colourOf(h.shell)})"><b>${esc(h.shell)}</b>` + h.effects.map(e => {
      const cur = String(e).startsWith('(curse) ');
      return `<div class="${cur?'cur':''}">${esc(clean(cur ? e.slice(8) : e))}</div>`;
    }).join('') + '</div>';
  }).join('') : '<small>Nothing yet.</small>';
  // A craft or purchase whose answer was lost: the player says whether it happened (relic token journal).
  const p = S.pending, pd = document.getElementById('pending');
  pd.hidden = !p;
  if(p) document.getElementById('ptext').textContent = p.kind === 'craft'
    ? `Waiting for your answer: did "${p.entry.shell}: ${p.entry.effects.join(' · ')}" appear in your relics?`
    : `Waiting for your answer: did a Relic Build purchase take ${p.cost} Murk?`;
  if(p || busy) buy.disabled = true;
  if(!document.activeElement.closest('.picker')) renderSlots();
}
function pickerFields(){
  const slots = S.shells[shell].slots;
  const effects = S.effects.map(([id,label,group,compat,mark]) => ({id,label:clean(label),group,compat,mark}));
  const debuffs = S.curses.map(([id,label]) => ({id,label:clean(label),group:'Curse',compat:(S.curse_compat || {})[id] ?? -1}));
  function field(items, ids, values, index){
    const allowed = ids && new Set(ids);
    return {pool:allowed ? items.filter(item => allowed.has(item.id)) : items, values, index};
  }
  return slots.map((slot,i) => field(effects, slot.pos, picks, i))
    .concat(slots.map((slot,i) => field(debuffs, curseShown(i) ? slot.curse : [], curses, i)));
}
function candidates(fields, editing){
  const current = fields.map((f,i) => i === editing ? null : f.pool.find(e => e.id === f.values[f.index]));
  if(!S.rules){
    const same = editing < 3 ? picks : curses, at = editing % 3;
    return fields[editing].pool.filter(e => S.super_free || !same.some((id,i) => i !== at && id === e.id));
  }
  const occupied = current.filter(Boolean);
  const fits = (e, used) => used.every(other => e.id !== other.id && (e.compat < 0 || e.compat !== other.compat));
  // A choice must leave a legal completion, even if only a few AP groups are unlocked.
  // Standard relics fill all three slots; a Deep relic may have 1-3 effects, and each ☠ effect needs its curse.
  const pending = fields.filter((f,i) => i !== editing && !current[i] && (i < 3 ? !S.shells[shell].deep : curseShown(i-3)))
    .map(f => f.pool.filter(e => fits(e, occupied))).sort((a,b) => a.length - b.length);
  function canFinish(index, used){
    if(index === pending.length) return true;
    return pending[index].some(e => fits(e, used) && canFinish(index+1, used.concat(e)));
  }
  return fields[editing].pool.filter(e => fits(e, occupied) && canFinish(0, [e]));
}
// Display helpers: split "(tier N)" into a badge and drop a "[Hero] " prefix that repeats the group tag.
function parts(e){
  let name = e.label, tier = '';
  const t = name.match(/\s*\(tier (\d+)\)$/i);
  if(t){ tier = 'Tier ' + t[1]; name = name.slice(0, t.index); }
  const h = name.match(/^\[([^\]]+)\]\s*/);
  if(h && h[1] === e.group) name = name.slice(h[0].length);
  return {name, tier};
}
function marked(text, words){
  const lower = text.toLowerCase(), hit = new Array(text.length).fill(false);
  for(const w of words){ if(!w) continue; let at = lower.indexOf(w); while(at >= 0){ hit.fill(true, at, at + w.length); at = lower.indexOf(w, at + 1); } }
  let out = '', open = false;
  for(let i = 0; i < text.length; i++){
    if(hit[i] !== open){ out += hit[i] ? '<mark>' : '</mark>'; open = hit[i]; }
    out += esc(text[i]);
  }
  return out + (open ? '</mark>' : '');
}
function renderSlots(){
  const fields = pickerFields();
  const container = document.getElementById('slots');
  const colour = socketColours[S.shells[shell].colour];
  container.style.setProperty('--c', `var(--${colour})`);
  container.replaceChildren();
  function addPicker(parent, number, title){
    const field = fields[number], box = document.createElement('div');
    const key = 'relic-pick-' + number;
    box.className = 'picker' + (number >= 3 ? ' cursed' : '');
    box.innerHTML = '<label for="'+key+'">'+title+'</label><input id="'+key+'" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="'+key+'-list" autocomplete="off" spellcheck="false">'+
      '<div class="matches" id="'+key+'-list" role="listbox" aria-label="'+title+'" hidden></div>';
    parent.append(box);
    const input = box.querySelector('input'), list = box.querySelector('.matches');
    input.placeholder = number < 3 ? 'Search effects…' : 'Search curses…';
    const chosen = () => field.pool.find(e => e.id === field.values[field.index])?.label || '';
    input.value = chosen();
    box.classList.toggle('has', !!input.value);
    let choices = [], matches = [], active = -1;
    function close(){
      input.value = chosen();
      box.classList.toggle('has', !!input.value);
      list.hidden = true;
      input.setAttribute('aria-expanded','false');
      input.removeAttribute('aria-activedescendant');
    }
    function select(id){
      const before = number < 3 && curseShown(number);
      field.values[field.index] = id;
      if(number < 3 && !curseShown(number)) curses[number] = 0;
      close();
      if(number < 3 && before !== curseShown(number)) renderSlots(); else check();
    }
    function highlight(i){
      if(i < 0 || i >= matches.length) return;
      if(active >= 0) list.children[active].setAttribute('aria-selected','false');
      active = i;
      const option = list.children[i];
      option.setAttribute('aria-selected','true');
      input.setAttribute('aria-activedescendant',option.id);
      option.scrollIntoView({block:'nearest'});
    }
    function show(query){
      const words = query.trim().toLowerCase().split(/\s+/);
      matches = choices.filter(e => {
        const text = (e.label+' '+e.group).toLowerCase();
        return words.every(word => text.includes(word));
      });
      if(!query && field.values[field.index]) matches.unshift({id:0,label:'Clear slot'});
      list.replaceChildren();
      active = -1;
      input.removeAttribute('aria-activedescendant');
      matches.forEach((e,i) => {
        const option = document.createElement('div');
        option.id = key+'-option-'+i;
        option.setAttribute('role','option');
        option.setAttribute('aria-selected','false');
        if(!e.id) option.textContent = e.label;
        else {
          const p = parts(e);
          option.innerHTML = '<span class="t">'+marked(p.name, words)+'</span>'+(p.tier ? '<span class="tag tier">'+p.tier+'</span>' : '')
            +(e.mark ? '<span class="tag ns" title="Doesn\'t stack with itself">⊘</span>' : '')
            +(number < 3 && S.shells[shell].deep && isBearing(e.id) ? '<span class="tag cur" title="Picking it adds a curse">☠ curse</span>' : '')
            +'<span class="tag'+(number >= 3 ? ' cur' : '')+'">'+marked(e.group, words)+'</span>';
        }
        option.onmousedown = ev => ev.preventDefault();
        option.onclick = () => select(e.id);
        list.append(option);
      });
      if(!matches.length){
        const empty = document.createElement('small');
        empty.textContent = 'No eligible matches';
        list.append(empty);
      }
      input.setAttribute('aria-expanded','true');
      list.hidden = false;
    }
    function open(){
      choices = candidates(fields, number);
      input.select();
      show('');
    }
    input.onfocus = open;
    input.onclick = () => { if(list.hidden) open(); };
    input.oninput = () => { if(list.hidden) choices = candidates(fields, number); show(input.value); };
    input.onblur = close;
    input.onkeydown = ev => {
      if(ev.key === 'Escape'){ close(); return; }
      if(ev.key === 'ArrowDown' || ev.key === 'ArrowUp'){
        ev.preventDefault();
        if(list.hidden) open();
        highlight(ev.key === 'ArrowDown' ? Math.min(active+1,matches.length-1) : active <= 0 ? matches.length-1 : active-1);
      } else if(ev.key === 'Enter' && !list.hidden){
        ev.preventDefault();
        if(matches.length) select(matches[Math.max(active,0)].id);
      }
    };
  }
  S.shells[shell].slots.forEach((slot,i) => {
    const panel = document.createElement('div');
    panel.className = 'slot' + (picks[i] ? ' filled' : '');
    panel.dataset.n = String(i+1);
    container.append(panel);
    addPicker(panel,i,'Effect '+(i+1));
    if(curseShown(i)) addPicker(panel,i+3,(S.rules ? 'Curse (required) ' : 'Curse (optional) ')+(i+1));
  });
  const n = S.shells[shell].slots.filter((s,i) => curseShown(i) && !S.super_free).length;
  document.getElementById('slotSub').textContent = (S.rules ? (S.shells[shell].deep ? 'Only effects a Deep relic can roll · 1-3 effects' : 'Only effects this relic can roll') : S.super_free ? 'Full catalog · repeats allowed' : 'Any effect from your unlocked groups')
    + (n ? ` · ${n} curse${n === 1 ? '' : 's'}` : '');
  check();
}
function preview(){
  const v = S.shells[shell], colour = socketColours[v.colour];
  const info = Object.fromEntries(S.effects.map(e => [e[0], e])), cname = Object.fromEntries(S.curses);
  const art = document.getElementById('relicArt');
  art.className = 'relic' + (v.deep ? ' deep' : '');
  art.style.setProperty('--c', `var(--${colour})`);
  document.getElementById('relicLbl').textContent = v.deep ? 'Depth of Night' : 'Standard';
  let items = '';
  v.slots.forEach((slot,i) => {
    const e = info[picks[i]];
    items += e ? `<li>${esc(clean(e[1]))}${e[4] ? ' <span class="tag ns">⊘</span>' : ''}</li>` : `<li class="empty">Empty effect slot</li>`;
    if(curseShown(i)) items += curses[i] ? `<li class="cur">${esc(clean(cname[curses[i]] || curses[i]))}</li>` : `<li class="cur empty">${S.rules ? 'Curse required' : 'No curse'}</li>`;
  });
  const count = picks.filter(Boolean).length, k = curses.filter((c,i) => c && picks[i]).length;
  const size = v.deep ? (['', 'Delicate ', 'Polished ', 'Grand '][count] || '') : 'Grand ';
  const pips = v.deep && k ? ' · ' + '<span class="pip"></span>'.repeat(k) + ` ${k} curse${k === 1 ? '' : 's'}` : '';
  document.getElementById('preview').innerHTML = `<h3 style="color:var(--${colour})">${esc(shell)}</h3><div class="kind">${size}${v.deep ? 'Deep relic · chalice slots 4-6' : 'Standard relic · chalice slots 1-3'}${pips}</div><ol style="--c:var(--${colour})">${items}</ol>`;
}
function check(){
  const slots = S.shells[shell].slots;
  const missing = S.rules && ((!S.shells[shell].deep && picks.includes(0)) || slots.some((s,i) => curseShown(i) && !curses[i]));
  document.getElementById('warn').textContent = missing && picks.some(Boolean) ? 'Fill each effect and required curse slot.' : '';
  document.getElementById('craft').disabled = busy || !S.enabled || !picks.some(Boolean) || missing || S.counts.available <= 0 || !!S.pending;
  document.querySelectorAll('#slots .slot').forEach((el,i) => el.classList.toggle('filled', !!picks[i]));
  document.getElementById('st2').classList.toggle('done', picks.some(Boolean) && !missing);
  document.getElementById('st3').classList.toggle('done', !document.getElementById('craft').disabled);
  preview();
}
for(const [id, v] of [['arrived', 1], ['missing', 0]]) document.getElementById(id).onclick = async () => {
  const r = await (await fetch(`/relics/resolve?arrived=${v}`, {cache:'no-store'})).json();
  const el = document.getElementById('result'); el.className = 'msg ' + (r.ok ? 'ok' : 'bad');
  el.textContent = r.ok ? (v ? 'Recorded: it arrived.' : 'Recorded: it did not arrive (build returned).') : r.error; load();
};
document.getElementById('craft').onclick = async () => {
  if(busy) return; busy = true; document.getElementById('craft').disabled = true;
  let r;
  try { r = await (await fetch(`/relics/craft?shell=${encodeURIComponent(shell)}&e=${picks.join(',')}&c=${curses.join(',')}`, {cache:'no-store'})).json(); }
  finally { busy = false; }
  const el = document.getElementById('result');
  el.className = 'msg ' + (r.ok ? 'ok' : 'bad');
  el.textContent = r.ok ? `Crafted! Check your relics. (read back: ${JSON.stringify(r.result.read_back)})` : r.error;
  if(r.ok){ picks = [0,0,0]; curses = [0,0,0]; }
  load();
};
document.getElementById('buy').onclick = async () => {
  if(busy) return; busy = true; document.getElementById('buy').disabled = true;
  let r;
  try { r = await (await fetch('/relics/buy', {cache:'no-store'})).json(); } finally { busy = false; }
  const el = document.getElementById('result'); el.className = 'msg ' + (r.ok ? 'ok' : 'bad');
  el.textContent = r.ok ? 'Bought a Relic Build.' : r.error; load();
};
load(); setInterval(() => { if(!document.activeElement.closest('.picker')) load(); }, 5000);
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
<section><h2>2. Starting loadout</h2><p id="rentalhelp" hidden>Rent gear at the Small Jar Bazaar. You can arrange rented gear here until your next expedition ends.</p><div class="slots" id="slotgrid"></div>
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
    const opts = (S.unlocked[kind]||[]).map(([g, l]) => {
      const [price, rented] = (S.rentals || {})[kind+'/'+g] || [0, false];
      const cost = S.paid ? (rented ? ' · rented' : ' · '+price+' Murk') : '';
      return `<option value="${g}" ${+draft[k]===g?'selected':''} ${price && !rented?'disabled':''}>${esc(l+cost)}</option>`;
    }).join('');
    return `<div class="slot"><label>${esc(label)}</label><select data-k="${k}"><option value="">(${k==='R1'?'signature weapon':'vanilla / empty'})</option>${opts}</select></div>`;
  }).join('');
  document.querySelectorAll('#slotgrid select').forEach(sel => sel.onchange = () => { draft[sel.dataset.k] = sel.value ? +sel.value : 0; dirty = true; render(); });
  document.getElementById('save').disabled = !S.enabled || hero === null || over;
  document.getElementById('rentalhelp').hidden = !S.paid;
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
.poi.possible{border-color:#c395e8}.poi.check{border-color:var(--check)}.poi.killed{border-color:var(--killed)}.poi.boss{border-color:var(--boss)}
.poi small{color:var(--dim)}.legend span{margin-right:12px}.dot{display:inline-block;width:10px;height:10px;
border-radius:50%;margin-right:4px;vertical-align:middle}
svg text{font-size:11px;fill:var(--fg);paint-order:stroke;stroke:#000;stroke-width:3px}
.kits{display:flex;flex-wrap:wrap;gap:8px 24px;padding:0 16px}
.kits section{flex:1 1 300px;padding:4px 0 12px}.kits h2{margin:0 0 4px;font-size:15px}
.kits section div{white-space:pre-line;line-height:1.5}
</style></head><body>
<header><h1 id="title">Nightreign AP Map</h1><span id="sub">waiting for the client...</span>
<span class="legend"><span><i class="dot" style="background:var(--check)"></i>holds a check</span>
<span><i class="dot" style="background:#c395e8"></i>possible check or count progress</span>
<span><i class="dot" style="background:var(--killed)"></i>cleared or collected</span>
<span><i class="dot" style="background:var(--boss)"></i>boss (no check left)</span>
<span><i class="dot" style="background:var(--poi)"></i>other POI</span></span>
<a href="/relics" style="color:var(--dim)">Relic builder →</a> <a href="/armory" style="color:var(--dim)">Armory →</a>
<span><label><input type="checkbox" id="fx"> flip ↔</label> <label><input type="checkbox" id="fz"> flip ↕</label></span>
<label id="heightControl" hidden>Elevation <select id="heightPick" aria-label="Great Hollow elevation"></select></label></header>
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
function kind(p){ return ({c:'check', u:'possible', d:'killed', b:'boss', p:'poi'})[p.status] || 'poi'; }
const color = {possible:'#c395e8', check:'var(--check)', killed:'var(--killed)', boss:'var(--boss)', poi:'var(--poi)'};
let placePlayer = null, missingSince = 0, fieldSeen = false;
function renderDeepNight(d){
  const hist = d.history || [], sm = d.summary || {};
  document.getElementById('results').hidden = !hist.length;
  document.getElementById('reslist').textContent = hist.length
    ? `${sm.runs} runs, ${sm.wins} wins${sm.quits ? `, ${sm.quits} quit out` : ''} · Deep of Night ${sm.don_wins}/${sm.don_runs}\n` + hist.join('\n') : '';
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
const heightControl = document.getElementById('heightControl'), heightPick = document.getElementById('heightPick');
function showElevations(s){
  heightControl.hidden = !s.height_bands;
  if (heightControl.hidden) return;
  const values = s.height_bands.join(',');
  if(heightPick.dataset.values !== values){
    heightPick.replaceChildren(new Option('All elevations','all'),
      ...s.height_bands.map(b => new Option(b+' to '+(b+25)+' m', String(b))));
    heightPick.dataset.values = values;
  }
  if(document.activeElement !== heightPick) heightPick.value = String(s.height_band ?? 'all');
}
heightPick.onchange = async () => {
  try { await fetch('/map-height?band='+encodeURIComponent(heightPick.value), {cache:'no-store'}); }
  finally { heightPick.blur(); }
};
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
  showElevations(s);
  const pr = s.progress;
  const offers = s.shops || [];
  document.getElementById('shops').hidden = !offers.length;
  document.getElementById('offers').textContent = offers.join('\n');
  const loadouts = s.armory_loadouts || [];
  document.getElementById('kits').hidden = !loadouts.length;
  document.getElementById('loadouts').textContent = loadouts.join('\n');
  renderDeepNight(s.deep_night || {});
  const CN = {field:'Field bosses', poi_boss:'POI bosses', great_church:'Great churches', castle_basement:'Castle basement', castle_rooftop:'Castle rooftop', night:'Night bosses', evergaol:'Evergaols', flask:'Flask charges', rise:"Sorcerer's Rises"};
  document.getElementById('prog').innerHTML = pr ? `<b style="color:var(--fg)">Checks ${pr.done}/${pr.total}</b> · `
    + Object.entries(pr.checks).sort().map(([c,[d,t]]) => `${esc(c)} ${d}/${t}`).join(' · ')
    + (Object.keys(pr.counters).length ? '<br>Counters: ' + Object.entries(pr.counters).map(([k,[v,n]]) => `${esc(CN[k]||k)} ${v <= n ? v + "/" + n : v + " total (final target " + n + ")"}`).join(' · ') : '') : '';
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
  const order = {poi:0, boss:1, killed:2, possible:3, check:4};
  const pois = [...s.pois].sort((a,b)=>order[kind(a)]-order[kind(b)]);
  for(const p of pois){
    const k = kind(p), r = k==='poi' ? 5 : 9;
    const tip = (p.hover || '') + (['check','full'].includes(s.level) ? [
      ...(p.open_checks||[]).map(c=>'Check: '+c), ...(p.possible_checks||[]).map(c=>'Possible: '+c),
      ...(p.done_checks||[]).map(c=>'Done: '+c)
    ].map(line=>'\n'+line).join('') : '');
    const altitude = Number.isFinite(p.elevation) ? '\nElevation '+Math.round(p.elevation)+' m' : '';
    g += `<g><title>${esc(tip+altitude)}</title><circle cx="${X(p.x)}" cy="${Y(p.z)}" r="${r}" fill="${color[k]}" ${p.certain?'':'stroke="#fff" stroke-dasharray="3 3" fill-opacity="0.5"'}/>`;
    const label = p.type === 'Night boss arena' ? p.type : p.bosses[0] || p.map;
    if(k!=='poi') g += `<text x="${X(p.x)+12}" y="${Y(p.z)+4}">${esc(label)}</text>`;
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
    + (p.possible_checks?.length ? `<br><small>Possible: ${p.possible_checks.map(esc).join('<br>')}</small>` : '')
    + (p.shared_sites > 1 && (p.open_checks.length || p.possible_checks?.length) ? `<br><small>Named rewards are shared across ${p.shared_sites} sites on this layout.</small>` : '')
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
        template_action = self.path.rsplit("/", 1)[-1]
        template_edit = self.path in {"/hero-builder/defaults", "/hero-builder/browse", "/hero-builder/activate"}
        if self.path not in paths and not template_edit:
            self.send_error(404)
            return
        port = self.server.server_address[1]
        legacy = self.path == "/hero-builder/equip"
        supported = ("1", "2") if legacy else ("4",) if template_edit else ("3", "4")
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
            if template_edit and template_action != "defaults":
                expected.add("index")
            if set(fields) != expected or any(len(values) != 1 for values in fields.values()):
                raise ValueError("Invalid Hero Builder form fields.")
            scope, revision = fields["scope"][0], fields["revision"][0]
            if template_edit:
                result = api.template_action(scope, revision, template_action, int(fields.get("index", ["0"])[0]))
            elif edit_slot:
                edit = api.equip if legacy else api.edit_draft
                result = edit(scope, revision, fields["part"][0], fields["donor"][0] or None)
            else:
                result = api.finish_draft(scope, revision, apply=self.path == "/hero-builder/apply",
                                          library=self.headers.get("X-NR-Hero-Builder") == "4")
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
        version = self.headers.get("X-NR-Hero-Builder")
        if version == "4" and self.headers.get("X-NR-Expedition-Draft") == "1":
            snapshot = snapshot.replace("\naccess\taway\n", "\naccess\tdraft\n")
        if version != "4":
            snapshot = "".join(line for line in snapshot.splitlines(keepends=True)
                               if not line.startswith(("templates\t", "template_summary\t", "next_launch\t", "target_actor\t")))
        if version not in ("2", "3", "4"):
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
                self.hero_state_reply(api.snapshot(editor=version in ("3", "4")) if api else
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
        elif url.path == "/map-height":
            result = HEIGHT_SET(q.get("band", [""])[0]) if HEIGHT_SET else {"ok": False}
            body, ctype = json.dumps(result).encode(), "application/json"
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
        elif url.path == "/relics/resolve" and q.get("arrived", [""])[0] in ("0", "1"):
            body, ctype = json.dumps(RELIC_API.resolve(q["arrived"][0] == "1")).encode(), "application/json"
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


class _PageServer(ThreadingHTTPServer):
    # On Windows HTTPServer's SO_REUSEADDR lets two companions accept edits for
    # different slots on the very same address. Reserve the overlay port instead.
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")
    allow_reuse_port = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def start() -> Optional[str]:
    """Start the page server once; returns its URL (None if the port is taken)."""
    global _server
    if _server is None:
        try:
            _server = _PageServer(("127.0.0.1", PORT), _Handler)
        except OSError:
            return None
        threading.Thread(target=_server.serve_forever, name="nightreign-map", daemon=True).start()
    return f"http://127.0.0.1:{PORT}/"
