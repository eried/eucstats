"""Public website: GPU (MapLibre GL) world heatmap with a cinematic intro,
monochrome/silhouette UI, openable tool panels, and fly-to-winner. /api/v1."""
import datetime
import os
import re

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

import config
from database import get_db
from services import pairing, settings

public_router = APIRouter()

_PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"/>
<title>EUC Stats | Leaderboards & Heatmap</title>
__CLARITY__
__HIDECFG__
<meta name="description" content="Live leaderboards, records and a world activity heatmap for electric unicycle riders, powered by EUC Planet."/>
<meta property="og:title" content="EUC Stats · EUC rider leaderboards & world heatmap"/>
<meta property="og:description" content="Live leaderboards, records and a world activity heatmap for electric unicycle riders, powered by EUC Planet."/>
<meta property="og:image" content="https://eucstats.ried.no/static/logo.png"/>
<meta property="og:type" content="website"/>
<meta name="twitter:card" content="summary_large_image"/>
<link rel="icon" type="image/png" href="/static/favicon.png"/>
<link rel="manifest" href="/manifest.webmanifest"/>
<link rel="apple-touch-icon" href="/static/icons/apple-touch-icon-180.png"/>
<meta name="theme-color" content="#070a16"/>
<meta name="apple-mobile-web-app-capable" content="yes"/><meta name="mobile-web-app-capable" content="yes"/>
<meta name="apple-mobile-web-app-title" content="EUC Stats"/>
<link rel="stylesheet" href="https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css"/>
<link rel="stylesheet" href="/static/crews.css?v=__ASSETV__"/>
<link rel="stylesheet" href="/static/notify.css?v=__ASSETV__"/>
<link rel="preconnect" href="https://fonts.googleapis.com"/><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin/>
<link href="https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@400;500;600;700&family=Orbitron:wght@600;700;800&display=swap" rel="stylesheet"/>
<style>
:root{--ink:#eef1fb;--mut:#9aa6c8;--acc:#2ea8ff;--gold:#ffd24a;--line:#33457a;--surf:linear-gradient(158deg,rgba(34,52,100,.82),rgba(9,14,30,.85));--glass:rgba(13,17,32,.72);--shadow:0 12px 34px rgba(0,0,0,.6),inset 0 1px 0 rgba(130,170,255,.14);--panres:300px}
@media(max-height:620px){:root{--panres:160px}}
/* On a phone the sheet was 492px of an 844px screen -- 58% -- onto a document five screens
   long, so a member's "Leave crew" sat 3.8 screens down. The reserve above the sheet exists
   for the topbar and the dock; at phone widths the topbar is already `tight` and most of
   that reserve is empty. 150px keeps the dock and a thumb's worth of map. */
@media(max-width:560px){:root{--panres:150px}}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%;height:100dvh;font:14px/1.45 "Chakra Petch",ui-sans-serif,system-ui,Segoe UI,Roboto,sans-serif;color:var(--ink);background:#070a16;overflow:hidden}
body{position:fixed;inset:0;width:100%}
#ptitle,.champ,.chead,.chip b,.val,.rk,.pod .km,.pod .rkn,.cscore,.clab,.tab span,.dock .lbl,.recval{font-family:"Orbitron",ui-sans-serif,sans-serif;letter-spacing:.5px}
#map{position:fixed;top:0;left:0;width:100vw;height:var(--appvh,100dvh);z-index:0}
#veil{position:fixed;top:0;left:0;width:100vw;height:var(--appvh,100dvh);z-index:1;pointer-events:none;transition:opacity .25s linear;background:linear-gradient(to bottom,rgba(0,0,0,.5) 0%,rgba(0,0,0,.12) 28%,rgba(0,0,0,0) 50%),radial-gradient(ellipse 80% 84% at 50% 48%,rgba(0,0,0,0) 40%,rgba(0,0,0,.74) 100%)}
#dots{position:fixed;top:0;left:0;width:100vw;height:var(--appvh,100dvh);z-index:1;pointer-events:none;mix-blend-mode:multiply;opacity:.22;background-image:radial-gradient(circle at center,rgba(0,0,0,.8) 0,rgba(0,0,0,.8) .7px,transparent 1.2px);background-size:4px 4px}
#testwm{position:fixed;inset:0;z-index:2000;display:flex;align-items:center;justify-content:center;pointer-events:none;font:900 clamp(46px,14vw,210px)/1 "Orbitron",sans-serif;letter-spacing:.08em;text-transform:uppercase;color:rgba(255,42,42,.2);transform:rotate(-22deg);text-shadow:0 0 32px rgba(255,0,0,.22);white-space:nowrap;-webkit-text-stroke:2px rgba(255,60,60,.18)}
#intro{position:fixed;top:0;left:0;width:100vw;height:var(--appvh,100dvh);z-index:3000;object-fit:cover;background:#000;filter:blur(.5px) saturate(1.08) contrast(1.04);clip-path:circle(150% at 50% 50%);transition:clip-path 1.6s cubic-bezier(.65,0,.35,1)}#intro.done{clip-path:circle(0% at 50% 50%);pointer-events:none}
#introfx{position:fixed;top:0;left:0;width:100vw;height:var(--appvh,100dvh);z-index:3001;pointer-events:none;overflow:hidden;clip-path:circle(150% at 50% 50%);transition:clip-path 1.6s cubic-bezier(.65,0,.35,1);background:radial-gradient(ellipse 80% 84% at 50% 47%,rgba(0,0,0,0) 38%,rgba(0,0,0,.34) 72%,rgba(0,0,0,.7) 100%),linear-gradient(to bottom,rgba(0,0,0,.34),rgba(0,0,0,0) 20%,rgba(0,0,0,0) 80%,rgba(0,0,0,.42))}#introfx.done{clip-path:circle(0% at 50% 50%)}
#introfx::after{content:"";position:absolute;inset:0;background:repeating-linear-gradient(0deg,rgba(0,0,0,.45) 0,rgba(0,0,0,.45) 2px,rgba(130,180,255,.06) 2px,rgba(130,180,255,.06) 4px);background-size:100% 4px;mix-blend-mode:multiply;opacity:.72;animation:scan 2.5s linear infinite}
#introfx::before{content:"";position:absolute;inset:-12px;background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='110' height='110'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");background-size:130px 130px;mix-blend-mode:overlay;opacity:.32;animation:grain .9s steps(4) infinite}
@keyframes scan{from{background-position:0 0}to{background-position:0 3px}}
@keyframes grain{0%{transform:translate(0,0)}25%{transform:translate(-4px,3px)}50%{transform:translate(3px,-4px)}75%{transform:translate(-3px,-2px)}100%{transform:translate(0,0)}}
.cbtn{background:rgba(0,0,0,.28);border:1px solid var(--line);border-radius:8px;color:var(--mut);font-size:11px;padding:7px 11px;cursor:pointer;letter-spacing:.4px;width:100%;text-align:center;transition:color .2s,border-color .2s,background .2s}
.cbtn:hover{color:var(--acc);border-color:var(--acc)}
.cbtn:disabled{color:var(--mut);border-color:var(--line);background:rgba(0,0,0,.18);opacity:.5;cursor:not-allowed}
.cbtn.on{color:var(--gold);border-color:rgba(255,210,74,.55);background:rgba(255,210,74,.12);cursor:default;opacity:1}
.introctl{display:flex;gap:8px;align-items:center}
.introctl .cbtn{width:auto;flex:1;white-space:nowrap}
.cck{display:inline-flex;gap:5px;align-items:center;font-size:11px;color:var(--mut);cursor:pointer;white-space:nowrap}
.cck input{accent-color:var(--acc);cursor:pointer;margin:0}
.cck.dis{opacity:.45;cursor:not-allowed}
tr.gold1,tr.silv,tr.brnz{background-size:300% 100%;background-repeat:no-repeat}
tr.gold1{background-image:linear-gradient(100deg,rgba(255,213,80,.14) 0,rgba(255,226,130,.20) 30%,rgba(255,243,185,.58) 50%,rgba(255,226,130,.20) 70%,rgba(255,213,80,.14) 100%)!important;box-shadow:inset 0 0 22px rgba(255,214,90,.30)}
tr.silv{background-image:linear-gradient(100deg,rgba(205,211,224,.07) 0,rgba(220,226,238,.11) 30%,rgba(238,242,250,.38) 50%,rgba(220,226,238,.11) 70%,rgba(205,211,224,.07) 100%)!important;box-shadow:inset 0 0 20px rgba(220,226,238,.17)}
tr.brnz{background-image:linear-gradient(100deg,rgba(150,104,64,.05) 0,rgba(168,124,82,.08) 30%,rgba(198,150,108,.22) 50%,rgba(168,124,82,.08) 70%,rgba(150,104,64,.05) 100%)!important;box-shadow:inset 0 0 18px rgba(170,120,84,.10)}
.pod.gold1{position:relative;overflow:hidden;background:linear-gradient(158deg,rgba(104,84,30,.96),rgba(42,31,8,.97))!important;border-top-color:var(--gold);box-shadow:inset 0 0 26px rgba(255,214,90,.26),0 0 16px rgba(255,200,70,.18),var(--shadow)}
.pod.gold1::after{content:"";position:absolute;top:0;left:-130%;width:120%;height:100%;background:linear-gradient(100deg,transparent 0,rgba(255,242,180,0) 30%,rgba(255,242,180,.58) 50%,rgba(255,242,180,0) 70%,transparent 100%);transform:skewX(-16deg);animation:shinesweep 14s ease-in-out infinite;pointer-events:none}
@keyframes shinebg{0%{background-position:160% 0}8%{background-position:-60% 0}100%{background-position:-60% 0}}
@keyframes shinesweep{0%{left:-130%}8%{left:140%}100%{left:140%}}
.pod.silv{position:relative;overflow:hidden;background:linear-gradient(158deg,rgba(62,66,78,.95),rgba(20,23,30,.96))!important;border-top-color:#cdd3e0}
.pod.silv::after{content:"";position:absolute;top:0;left:-130%;width:120%;height:100%;background:linear-gradient(100deg,transparent 0,rgba(228,234,246,0) 30%,rgba(228,234,246,.4) 50%,rgba(228,234,246,0) 70%,transparent 100%);transform:skewX(-16deg);animation:shinesweep 14s ease-in-out .9s infinite;pointer-events:none}
.pod.brnz{position:relative;overflow:hidden;background:linear-gradient(158deg,rgba(56,40,24,.95),rgba(22,15,8,.96))!important;border-top-color:#8a6038}
.pod.brnz::after{content:"";position:absolute;top:0;left:-130%;width:120%;height:100%;background:linear-gradient(100deg,transparent 0,rgba(206,150,100,0) 30%,rgba(206,150,100,.22) 50%,rgba(206,150,100,0) 70%,transparent 100%);transform:skewX(-16deg);animation:shinesweep 14s ease-in-out 1.8s infinite;pointer-events:none}
.maplibregl-ctrl-attrib{background:none!important;box-shadow:none!important;font-size:9px;opacity:.4}.maplibregl-ctrl-attrib a{color:#7a86ad;text-shadow:0 1px 2px #000}.maplibregl-ctrl-attrib-button{display:none!important}.maplibregl-ctrl-group{background:var(--glass)!important;border:1px solid var(--line)!important;border-radius:9px!important;overflow:hidden;box-shadow:var(--shadow)}.maplibregl-ctrl-group button{background:transparent!important;width:32px;height:32px}.maplibregl-ctrl-group button+button{border-top:1px solid var(--line)!important}.maplibregl-ctrl-group button:hover{background:rgba(46,168,255,.14)!important}.maplibregl-ctrl-group button .maplibregl-ctrl-icon{filter:invert(72%) brightness(1.05)}.maplibregl-ctrl-group button:hover:not(:disabled) .maplibregl-ctrl-icon{filter:invert(100%)}.maplibregl-ctrl-group button:disabled .maplibregl-ctrl-icon{opacity:.28}
svg.ic{width:18px;height:18px;display:block}
/* `pointer-events:none` stops a mouse and not a keyboard: a <button> like this is still
   focusable and still fires click on Enter, so Tab landed on seven invisible dock controls
   and Enter on the Crews one threw during load. `inert` is the property that means "not
   there yet" to both input devices. */
.intro{opacity:0;pointer-events:none}
/* Keyboard users too. `pointer-events:none` stops a mouse and nothing else, so Tab landed on
   seven invisible dock controls and Enter on the Crews one threw during load. `inert` is the
   one property that means "not here yet" to every input device; the class is removed when the
   chrome is revealed, so this costs nothing afterwards. */
.intro:not(.show){visibility:hidden}
.intro.show{opacity:1;pointer-events:auto;transition:opacity 1s ease}
@keyframes rowin{from{opacity:0;transform:translateY(9px)}to{opacity:1;transform:none}}
.topbar{position:fixed;top:16px;left:16px;z-index:500;width:min(92vw,380px);background:var(--surf);backdrop-filter:blur(10px);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);overflow:hidden}
/* The topbar is 92vw wide and anchored 16px from the left, so on a 390px phone it runs to
   374.8 and lands on top of the map's + and - buttons: elementFromPoint at the zoom-in
   button's centre returned DIV.champ and a real click was refused outright, so the only
   way to zoom was to pinch. It keeps clear of them now. Declared here and not up with the other
   width rules: same specificity as the line above, so the later one wins and the first
   attempt at this sat fifty lines earlier and did nothing at all. Not pointer-events, because the
   card is a control itself -- the gap has to be real. */
@media(max-width:560px){.topbar{width:min(92vw,calc(100vw - 68px))}}
.champ{display:block;padding:10px 14px 11px;font-size:13px;border-bottom:1px solid var(--line);background:rgba(255,210,74,.06);position:relative;overflow:hidden;animation:champvhs 10s infinite}
.champ svg{width:16px;height:16px;color:var(--gold)}.champ b{font-weight:700;color:var(--gold)}
.chead{display:flex;align-items:center;gap:7px;font-size:10.5px;letter-spacing:.7px;text-transform:uppercase;color:var(--gold);margin-bottom:5px}
.chead>span{flex:1}
.cflag{width:17px;height:17px;overflow:visible}
.cflagwave{transform-box:fill-box;transform-origin:left center;animation:wave 2.6s ease-in-out infinite}
@keyframes wave{0%,100%{transform:skewY(0)}25%{transform:skewY(-5deg)}50%{transform:skewY(0)}75%{transform:skewY(5deg)}}
.cinfo{background:none;border:0;color:var(--mut);cursor:pointer;font-size:13px;line-height:1;padding:0}
.cinfo:hover{color:var(--gold)}
.ccol{background:none;border:0;color:var(--mut);cursor:pointer;padding:0;display:flex;align-items:center}.ccol:hover{color:var(--gold)}.ccol svg{width:15px;height:15px;transition:transform .25s}
.topbar.collapsed,.topbar.tight{max-width:none;width:auto;background:transparent;border:0;box-shadow:none;backdrop-filter:none;overflow:visible}
.topbar.collapsed .chips,.topbar.tight .chips{display:none}
.topbar.collapsed .champ,.topbar.tight .champ{width:38px;height:38px;padding:0;border-bottom:0;border-radius:9px;background:var(--surf);border:1px solid var(--line);backdrop-filter:blur(10px);box-shadow:var(--shadow);opacity:.45;cursor:pointer;transition:opacity .25s;animation:none}.topbar.collapsed .chead,.topbar.tight .chead{gap:0;margin:0;height:100%;align-items:center;justify-content:center}.topbar.collapsed .cswitch,.topbar.tight .cswitch{margin:0}
.topbar.collapsed .champ:hover{opacity:1}
/* `tight` is a fact about the window, not a preference: pressing the badge at this
   size cannot un-tighten it, because --panres follows the media query rather than the
   class. So it keeps the dimming, which says there is more here on a bigger screen,
   and drops the cursor and the hover that promise an action it does not have. */
/* `renderChampions()` sets `cursor` inline, which beats anything here -- so the rule
   that used to live here took the pointer off the COLLAPSED badge too, which does
   have a click handler. It is set with the display, beside the handler that earns
   it; see renderChampions(). */
.topbar.collapsed .chead,.topbar.tight .chead{margin:0}
.topbar.collapsed .chead>span,.topbar.collapsed .cinfo,.topbar.collapsed .ccol,.topbar.collapsed .cline,.topbar.tight .chead>span,.topbar.tight .cinfo,.topbar.tight .ccol,.topbar.tight .cline{display:none}.topbar.collapsed .crows,.topbar.tight .crows{display:none}.topbar.collapsed .cswap:not(.on),.topbar.tight .cswap:not(.on){display:none}.topbar.collapsed .cswap,.topbar.tight .cswap{width:auto;height:auto;margin:0;opacity:1;background:none;border-radius:0;pointer-events:none}.topbar.collapsed .cswap .cflag,.topbar.tight .cswap .cflag{width:18px;height:18px}
.topbar.collapsed .champ::after,.topbar.tight .champ::after{display:none}
.topbar.collapsed .cflag,.topbar.tight .cflag{width:24px;height:24px}
/* These rows are buttons that happen to be made of text, and until this said so a phone did
   not know it. A press on the crew's name started the native selection gesture instead --
   callout, two handles, the word highlighted -- and once a browser has committed a touch to
   selecting, the click never arrives. Erwin: "why in the crew domination section in the phone
   i cant tap the name of the crew? is like it selects text instead". The handler was never
   the problem: a scripted click on the same row flies the map to that crew's ground and
   lights it up.
   Three things, because it took three to be wrong at once. `user-select` and the iOS callout,
   so a press is a press. `touch-action: manipulation`, so a tap does not first wait out the
   double-tap-zoom window on a card that sits on top of a pannable map. And a height a finger
   can actually find: the row was 22px, which is half of what the platform guidance asks for,
   and it is only worth spending the space where there IS a finger. */
.cline{display:flex;align-items:center;gap:6px;font-size:12.5px;padding:2px 0;
  -webkit-user-select:none;user-select:none;-webkit-touch-callout:none;touch-action:manipulation}
@media(pointer:coarse){.cline{min-height:34px}}
.cline .clab{width:var(--clab,42px);min-width:var(--clab,42px);font-size:9.5px;letter-spacing:.6px;text-transform:uppercase;color:var(--mut)}
.cline b{color:var(--gold);font-weight:700;flex:1;min-width:0;text-align:left;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cscore{margin-left:auto;color:var(--acc);font-weight:700;font-size:12px}/* The crews deck. Its own tint and its own accent, so a glance tells you which leaderboard
   is up without reading the title; the swatch carries the crew's real colour and pattern,
   which is the same language the map speaks. */
.champ.crews{background:rgba(255,138,216,.15);border-bottom-color:rgba(255,138,216,.38)}/* The swap, as the RGB-split tear this site already runs on labels. Erwin picked it from the
   sample over slide, burn and flip, on the grounds that it is the one that already looks like
   the rest of the page.
   One element rather than two stacked ones: the card tears out, its contents are replaced at
   the midpoint where nothing is legible anyway, and it reassembles. `steps()` because a
   glitch that eases is a dissolve. */
@keyframes chslout{to{opacity:0;transform:translateX(var(--sl,-22px))}}@keyframes chslin{from{opacity:0;transform:translateX(calc(var(--sl,-22px)*-1))}}.champ.glout .crows{animation:chslout .2s cubic-bezier(.4,0,1,1) both}.champ.glin .crows{animation:chslin .26s cubic-bezier(0,0,.2,1) both}@keyframes chttear{0%{clip-path:inset(0 0 0 0);transform:none}34%{clip-path:inset(14% 0 46% 0);transform:translateX(-5px)}67%{clip-path:inset(58% 0 12% 0);transform:translateX(6px)}100%{clip-path:inset(50% 0 50% 0);opacity:0}}@keyframes chtmend{0%{clip-path:inset(50% 0 50% 0);opacity:0}44%{clip-path:inset(18% 0 34% 0);opacity:1;transform:translateX(4px)}100%{clip-path:inset(0 0 0 0);transform:none}}.champ.glout .chead>span{animation:goldflow 4.5s linear infinite,chttear .2s steps(3,end) both}.champ.glin .chead>span{animation:goldflow 4.5s linear infinite,chtmend .26s steps(4,end) both}/* Somebody who has asked not to be moved gets the swap without the tear. */
@media(prefers-reduced-motion:reduce){.champ.glout .crows,.champ.glin .crows{animation:none}.champ.glout .chead>span,.champ.glin .chead>span{animation:goldflow 4.5s linear infinite}}.champ.crews .chead{color:var(--sec,#ff8ad8)}.champ.crews .cscore{color:var(--sec,#ff8ad8)}/* The crew's name is not gold here. `.cline b` is gold because the riders card is gold; on a
   pink card it read as a third colour competing with both. */
.champ.crews .cline b{color:var(--ink)}/* Which deck is up, and a way to say which one you want. Erwin: "there is no way to manually
   check this like those banner things with 2 positions". Two dots, in the header beside the
   controls that were already there, each a 44px target around a 7px mark. */
.cswitch{display:flex;gap:1px;align-items:center;flex:0 0 auto;margin-left:-6px}.cswap{width:28px;height:28px;margin:-7px 0;flex:0 0 auto;display:flex;align-items:center;justify-content:center;background:none;border:0;padding:0;cursor:pointer;border-radius:7px;opacity:.34;transition:opacity .18s,background .18s,transform .15s}.cswap.on{opacity:1;background:rgba(255,255,255,.1)}.cswap:hover{opacity:.7}.cswap.on:hover{opacity:1}.cswap:active{transform:scale(.92)}@media(prefers-reduced-motion:reduce){.cswap{transition:none}.cswap:active{transform:none}}.cflag{font-size:13px;line-height:1;color:var(--sec,#ff8ad8);letter-spacing:-1px}.csw{width:15px;height:15px;flex:0 0 15px;border-radius:2px;box-shadow:0 0 0 1px rgba(255,255,255,.16)}.cemb{width:15px;height:15px;flex:0 0 15px;border-radius:2px;object-fit:cover;box-shadow:0 0 0 1px rgba(255,255,255,.16)}.csw[data-p=stripes]{background-image:repeating-linear-gradient(45deg,rgba(0,0,0,.45) 0 2px,transparent 2px 4px)}.csw[data-p=dots]{background-image:radial-gradient(rgba(0,0,0,.5) 1.2px,transparent 1.3px);background-size:5px 5px}.csw[data-p=hatch]{background-image:repeating-linear-gradient(90deg,rgba(0,0,0,.4) 0 1.5px,transparent 1.5px 5px)}
.cformula{margin-top:7px;font-size:10.5px;line-height:1.45;color:var(--ink);background:rgba(0,0,0,.28);border:1px solid var(--line);border-radius:7px;padding:7px 9px}
.cformula b{color:var(--gold)}
.chead>span{flex:1;background:linear-gradient(90deg,#caa12f,#fff3c0,#ffd24a,#fff3c0,#caa12f);background-size:220% 100%;-webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent;color:transparent;animation:goldflow 4.5s linear infinite}
@keyframes goldflow{0%{background-position:0 0}100%{background-position:220% 0}}
@keyframes champvhs{0%,90%,100%{text-shadow:none}92%{text-shadow:1.6px 0 rgba(255,40,90,.5),-1.6px 0 rgba(0,200,255,.5)}94%{text-shadow:-1.6px 0 rgba(255,40,90,.5),1.6px 0 rgba(0,200,255,.5)}96%{text-shadow:none}}
.champ::after{content:"";position:absolute;left:0;right:0;height:36%;top:-36%;background:linear-gradient(rgba(255,255,255,0),rgba(180,220,255,.16),rgba(255,255,255,0));pointer-events:none;animation:champroll 10s linear infinite}
@keyframes champroll{0%,82%{top:-36%}100%{top:136%}}
.rgbglitch{animation:rgbg .5s linear}
@keyframes rgbg{0%,100%{text-shadow:none}20%{text-shadow:-1.6px 0 #ff2bd0,1.6px 0 #00ffe7}45%{text-shadow:1.6px 0 #ff2bd0,-1.6px 0 #00ffe7}70%{text-shadow:-1px 0 #ff2bd0,1px 0 #00ffe7}}
#tip{position:fixed;z-index:600;max-width:240px;background:linear-gradient(158deg,rgba(26,40,78,.88),rgba(8,12,26,.89));border:1px solid var(--line);border-radius:9px;box-shadow:0 16px 50px rgba(0,0,0,.6);padding:8px 11px;font-size:11.5px;line-height:1.45;color:var(--ink);pointer-events:none;opacity:0;transform:translateY(4px);transition:opacity .15s,transform .15s}
#tip.on{opacity:1;transform:translateY(0)}#tip b{color:var(--gold)}
.tab.on{animation:tabglow .7s ease}
@keyframes tabglow{0%{box-shadow:0 0 0 0 rgba(46,168,255,.55)}100%{box-shadow:0 0 16px 3px rgba(46,168,255,0)}}
.chips{display:flex;flex-wrap:wrap}
.chip{flex:1 1 0;min-width:0;padding:9px 14px;font-size:11px;color:var(--mut);letter-spacing:.3px;border-right:1px solid var(--line);white-space:nowrap}
.chip:last-child{border-right:0}.chip b{display:block;color:var(--acc);font-weight:700;font-size:16px;letter-spacing:0;font-variant-numeric:tabular-nums}/* The chips that open a panel are real buttons: focusable, named, and reachable by keyboard. Everything here either removes what a <button> brings or puts back what `.chip` already said, except the last line -- `button.chip` is (0,1,1) and beats `.chip:last-child`, so the strip grew a border down its right edge until this said otherwise. */button.chip{background:none;border:0;border-right:1px solid var(--line);font:inherit;font-size:11px;color:var(--mut);letter-spacing:.3px;cursor:pointer;text-align:center;display:block;transition:background .15s}button.chip:last-child{border-right:0}button.chip:hover{background:rgba(255,255,255,.05)}button.chip:hover b{color:#fff}button.chip:focus-visible{outline:none;box-shadow:inset 0 0 0 2px var(--acc)}@media(prefers-reduced-motion:reduce){button.chip{transition:none}}
.rfoot{position:fixed;right:8px;top:50%;transform:translateY(-50%);z-index:500;writing-mode:vertical-rl;display:flex;flex-direction:row;align-items:center;gap:22px;white-space:nowrap;color:var(--mut);font-size:12px;letter-spacing:.6px}
.rfoot b{color:var(--ink);font-weight:700}
.rfoot a{display:inline-flex;flex-direction:row;align-items:center;gap:7px;color:var(--mut);text-decoration:none;transition:color .2s}
.rfoot a:hover{color:var(--acc)}.rfoot a:hover b{color:var(--acc)}
.rfoot.show{opacity:.4;transition:opacity .35s ease}.rfoot.show:hover{opacity:1}
.rfoot img{width:18px;height:18px}.rfoot svg{width:14px;height:14px}
.rfoot .ver{font-family:ui-monospace,monospace;font-size:11px}
.dock{position:fixed;left:50%;transform:translateX(-50%);bottom:18px;z-index:600;display:flex;gap:4px;max-width:calc(100vw - 16px);background:var(--surf);backdrop-filter:blur(14px);border:1px solid var(--line);border-radius:10px;padding:7px;box-shadow:var(--shadow),0 18px 54px rgba(0,0,0,.55)}
.dock button{display:flex;align-items:center;gap:8px;background:transparent;color:var(--ink);border:0;border-radius:8px;padding:10px 14px;font-size:13px;font-weight:600;letter-spacing:.3px;cursor:pointer;transition:background .15s,color .15s}
/* Somebody is waiting for an answer from you. The count lives on the dock because the
   panel it belongs to is shut when it matters, and the icons-only phone layout drops the
   label but keeps this. */
/* The corner, not the word. `right:4px` put the knock count on top of the "Crews" label by
   7x10px wherever the label is visible, which is every width above 560 -- and invisible to
   anyone testing at 390, where the label is hidden, which is how four reviewers missed it.
   Translated half its own width up and out so it sits on the button's corner, and the button
   keeps room for it on the right. */
.dockdot{position:absolute;top:0;right:0;transform:translate(35%,-35%);min-width:17px;height:17px;padding:0 4px;border-radius:9px;background:#ff8ad8;color:#140a11;font:700 11px/17px Orbitron,ui-sans-serif,sans-serif;text-align:center;pointer-events:none}
/* Room for the dot's overhang, so a button with a count is not clipped by its neighbour. */
.dock button:has(.dockdot:not([hidden])){margin-right:6px}
/* The news dot carries no number, and without this it inherits the 17px box a two-digit
   count needs -- a pink lozenge with nothing in it. */
.dockdot.bare{min-width:0;width:9px;height:9px;padding:0;border-radius:5px}
.dock button{position:relative}
.dock button:hover{background:rgba(255,255,255,.06)}.dock button.on{background:color-mix(in srgb,var(--sec,var(--acc)) 16%,transparent);color:var(--sec,var(--acc))}
.dock button.on svg{color:var(--sec,var(--acc))}
.dock button[data-p=riders]{--sec:#2ea8ff}.dock button[data-p=countries]{--sec:#ff6b6b}.dock button[data-p=wheels]{--sec:#ffd24a}.dock button[data-p=brands]{--sec:#ff9f43}.dock button[data-p=records]{--sec:#39d98a}.dock button[data-p=tech]{--sec:#a78bfa}.dock button[data-p=crews]{--sec:#ff8ad8}
.panel{position:fixed;left:50%;bottom:84px;transform:translateX(-50%) translateY(150%);opacity:0;visibility:hidden;z-index:550;width:min(94vw,720px);height:min(76dvh,calc(100dvh - var(--panres)));max-height:760px;overflow:clip;display:flex;flex-direction:column;background:linear-gradient(158deg,rgba(26,40,78,.86),rgba(8,12,26,.87));backdrop-filter:blur(18px);border:1px solid var(--line);border-radius:12px;box-shadow:0 30px 90px rgba(0,0,0,.65);transition:transform .32s cubic-bezier(.2,.8,.2,1),opacity .26s}
.panel.open{transform:translateX(-50%) translateY(0);opacity:1;visibility:visible}
.panel{transform-origin:50% 100%;border-top-width:2px;border-top-color:color-mix(in srgb,var(--sec,var(--acc)) 62%,transparent);box-shadow:0 30px 90px rgba(0,0,0,.65),inset 0 0 70px -52px var(--sec,transparent)}
.panel[data-sec=riders]{--sec:#2ea8ff}.panel[data-sec=crews]{--sec:#ff8ad8}.panel[data-sec=countries]{--sec:#ff6b6b}.panel[data-sec=wheels]{--sec:#ffd24a}.panel[data-sec=brands]{--sec:#ff9f43}.panel[data-sec=records]{--sec:#39d98a}.panel[data-sec=tech]{--sec:#a78bfa}
@keyframes panUp{from{opacity:0;transform:translate(-50%,46px)}to{opacity:1;transform:translate(-50%,0)}}
@keyframes panLeft{from{opacity:0;transform:translate(calc(-50% - 70px),0)}to{opacity:1;transform:translate(-50%,0)}}
@keyframes panRight{from{opacity:0;transform:translate(calc(-50% + 70px),0)}to{opacity:1;transform:translate(-50%,0)}}
@keyframes panPop{from{opacity:0;transform:translate(-50%,12px) scale(.92)}to{opacity:1;transform:translate(-50%,0) scale(1)}}
@keyframes panFlip{from{opacity:0;transform:translate(-50%,22px) perspective(800px) rotateX(20deg)}to{opacity:1;transform:translate(-50%,0) perspective(800px) rotateX(0)}}
@keyframes panBlur{from{opacity:0;filter:blur(10px);transform:translate(-50%,8px)}to{opacity:1;filter:blur(0);transform:translate(-50%,0)}}
@keyframes panDown{from{opacity:1;transform:translate(-50%,0)}to{opacity:0;transform:translate(-50%,58px)}}
.phead{display:flex;justify-content:space-between;align-items:center;padding:14px 18px;border-bottom:1px solid var(--line);flex:0 0 auto;z-index:5;background:rgba(11,15,28,.96)}
.phead b{font-size:14px;letter-spacing:.6px;text-transform:uppercase;color:var(--mut)}.phead button{background:transparent;border:0;color:var(--mut);cursor:pointer}
/* The panel title is `tabindex="-1"` and focused programmatically on every open, to put a screen reader at the top of what just appeared. It is focused inside a requestAnimationFrame, so Chromium's heuristic calls that focus-visible and paints its default ring around the title -- on every open, in 40 of one reviewer's 45 screenshots, and NOT on the Riders panel, so it read as a bug rather than a convention. Nothing is lost by removing it: -1 means no keyboard user can ever land here by tabbing, and the announcement is what the focus was for. */#ptitle:focus{outline:none}.pacts{display:flex;gap:12px;align-items:center}/* Help belongs to the one panel that has a manual. `data-sec` is written by setPanel. */#phelp{display:none}/* `flex`, not `block`. Every other button in this row is a 44px box centring an 18px
   glyph with flex; `block` won on specificity here and left the help glyph at x-offset 0
   against the others' 13 -- which reads as an extra gap beside it. */.panel[data-sec=crews] #phelp{display:flex}/* The floating gear is pinned bottom-left at 38px and the dock is centred at up to
   100vw-16px with z-index 600, so on every common phone width the dock lies on top of it:
   a tap at the gear's centre at 360, 390 and 412 opens the Riders panel instead, and
   language and units live only behind that button. They physically overlap, so raising the
   z-index would only put the gear visibly on top of a dock button. It moves into the panel
   header on touch, where every control is already 44x44 and nothing is over anything. */
#pgear{display:none}/* After the line above, not before it: both are a bare id, so
   source order decides and the first attempt at this sat ninety lines earlier and lost
   silently. The same mistake as the topbar width rule earlier today. */@media(hover:none) and (pointer:coarse){#pgear{display:flex}}#phelp[aria-haspopup]:hover{color:var(--acc)}.phead button:hover{color:var(--acc)}#ppeek.on{color:var(--gold)}/* 44px of hit area. These three measured 19x18 -- 17% of the iOS minimum by area -- while every other button in the feature is 44 tall, and one of them is the only way to the manual. The GLYPH stays 18px; the target around it grows, so nothing moves. */.phead button{min-width:44px;min-height:44px;display:flex;align-items:center;justify-content:center;margin:-13px 0}.pacts{gap:0}.phead button svg{width:18px;height:18px;display:block}#prefresh.spin svg{animation:spin .6s linear}@keyframes spin{to{transform:rotate(360deg)}}
.pbody{padding:12px 18px;flex:1;min-height:0;overflow-y:auto;scrollbar-width:thin;scrollbar-color:rgba(130,170,255,.3) transparent}.hint{color:var(--mut);font-size:11.5px;margin:2px 0 12px;letter-spacing:.3px;border-left:2px solid var(--acc);padding-left:8px}
table{width:100%;border-collapse:collapse}td,th{padding:7px 8px;text-align:left}
tr+tr{border-top:1px solid #1b2240}.rk{color:var(--acc);width:26px;font-weight:700;font-variant-numeric:tabular-nums}
.val{text-align:right;font-variant-numeric:tabular-nums;font-weight:700}
.mut{color:var(--mut)}.rider{display:flex;align-items:center;gap:9px}
.anonav{box-shadow:0 0 0 1.5px rgba(154,166,200,.55),0 1px 5px rgba(0,0,0,.5);image-rendering:pixelated}.anonflag{opacity:.9}.anonrow>span:last-child{color:var(--mut)}.av{width:24px;height:24px;border-radius:50%;background:#1b2240;object-fit:cover;flex:0 0 auto;vertical-align:middle;box-shadow:0 0 0 1.5px rgba(255,255,255,.55),0 1px 5px rgba(0,0,0,.5)}
.avph{background:linear-gradient(135deg,#2a3566,#141a30);display:inline-flex;align-items:center;justify-content:center;font:700 11px/1 Orbitron,ui-sans-serif,sans-serif;color:#9aa6c8;letter-spacing:0}
.flag{width:20px;height:15px;border-radius:2px;object-fit:cover;vertical-align:middle;box-shadow:0 0 0 1px rgba(0,0,0,.45);flex:0 0 auto}
tr.sel{cursor:pointer}tr.sel:hover{background:rgba(46,168,255,.08)}
.tabs{display:grid;grid-auto-flow:column;grid-template-rows:repeat(2,auto);grid-auto-columns:140px;gap:6px;margin-bottom:6px;overflow-x:auto;overflow-y:hidden;scroll-snap-type:x proximity;padding-bottom:6px;scrollbar-width:thin}
.tabs.onerow{grid-template-rows:auto}   /* few tabs: one line + side-scroll instead of a half-empty second row */
.tabs.threerow{grid-template-rows:repeat(3,auto)}   /* many tabs: a third row trims the horizontal scroll */
.tabs .tab{scroll-snap-align:start}
.tabcap{display:flex;align-items:center;gap:7px;min-height:16px;margin:-1px 2px 9px;font-size:12px;color:var(--mut);line-height:1.3}
.tabcap svg{width:14px;height:14px;flex:0 0 auto;opacity:.9}
.tabcap:empty{display:none}
.tabs::-webkit-scrollbar{height:6px}.tabs::-webkit-scrollbar-thumb{background:var(--line);border-radius:3px}
.pbody::-webkit-scrollbar{width:7px}.pbody::-webkit-scrollbar-track{background:transparent}.pbody::-webkit-scrollbar-thumb{background:rgba(130,170,255,.28);border-radius:4px;border:2px solid transparent;background-clip:padding-box}.pbody::-webkit-scrollbar-thumb:hover{background:rgba(130,170,255,.5)}
.tab{display:flex;align-items:center;justify-content:flex-start;gap:7px;background:transparent;border:1px solid var(--line);color:var(--mut);border-radius:7px;padding:5px 11px;min-height:36px;font-size:12px;line-height:1.15;cursor:pointer;letter-spacing:.3px;overflow:visible}
.tab>span{white-space:normal;text-align:left;overflow-wrap:anywhere}
.tab svg{flex:0 0 auto}
.tab svg{width:14px;height:14px}
.tab.on{background:rgba(46,168,255,.16);border-color:var(--acc);color:var(--acc)}
.peek{opacity:.5!important}   /* admin preview: hidden-from-public metric, shown dimmed */
.podium{display:flex;gap:12px;justify-content:center;align-items:flex-end;padding:8px 0}
/* Selectable for the same reason `.cline` was, and one tap further into the same journey: a
   podium card is pressed to open that rider or crew, and its name is the part of it a finger
   aims at. The card is big enough that the press usually wins, so this is the quieter half of
   the same bug -- but "usually" is not a control. */
.pod{background:var(--surf);border:1px solid var(--line);border-top-width:3px;border-radius:9px;padding:14px 12px;text-align:center;flex:1 1 0;min-width:0;max-width:158px;cursor:pointer;transition:transform .15s;box-shadow:var(--shadow);
  -webkit-user-select:none;user-select:none;-webkit-touch-callout:none;touch-action:manipulation}
.pod:hover{transform:translateY(-3px)}.pod .av{width:54px;height:54px;margin:0 auto 8px;display:block}
.pod.p1{border-top-color:var(--gold);margin-bottom:18px}.pod.p2{border-top-color:#cdd3e0}.pod.p3{border-top-color:#8a6038;margin-bottom:0}
.pod .km{color:var(--acc);font-weight:700;margin-top:3px}.pod .rkn{color:var(--mut);font:700 12px/1 ui-monospace,monospace;letter-spacing:1px}
/* `--mut` on a metal plate measured 3.07:1 on gold, 4.27:1 on silver and 5.80:1 on bronze for
   the same 12px label: two of the three under AA for small text, and the worst of them on the
   winner. One ink per metal, taken from each plate's own highlight. */
.pod.gold1 .rkn{color:#ffe9a8}.pod.silv .rkn{color:#e8eefb}.pod.brnz .rkn{color:#f0cfae}
.pname{margin-top:2px;font-size:12px;line-height:1.3;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.psub{color:var(--mut);font-size:10.5px;margin-top:3px}
.blogo{position:relative;width:46px;height:46px;display:inline-flex;align-items:center;justify-content:center}
.blogo img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
.bmono{font-family:Orbitron,sans-serif;font-weight:800;font-size:17px;letter-spacing:.5px;color:var(--gold);background:rgba(255,210,74,.1);border:1px solid rgba(255,210,74,.4);border-radius:9px;width:44px;height:44px;display:flex;align-items:center;justify-content:center}
.podic{width:48px;height:48px;margin:2px auto 6px;display:flex;align-items:center;justify-content:center;color:var(--acc)}
.podic svg{width:40px;height:40px}
td.sub{color:var(--mut)}
.empty{min-height:220px;display:flex;align-items:center;justify-content:center;text-align:center;color:var(--mut);padding:26px}
.recs{display:grid;grid-template-columns:repeat(auto-fit,minmax(238px,1fr));gap:10px;padding:2px 0}
.rec{display:flex;align-items:center;gap:11px;background:var(--surf);border:1px solid var(--line);border-radius:10px;padding:11px 13px;cursor:pointer;transition:transform .15s,border-color .2s}
.rec:hover{transform:translateY(-2px);border-color:var(--acc)}
.recmed{flex:0 0 auto;color:var(--gold)}.recmed svg{width:26px;height:26px;display:block}
.recmain{flex:1;min-width:0}
.reclbl{font-size:10px;letter-spacing:.6px;text-transform:uppercase;color:var(--mut)}
.recrider{display:flex;align-items:center;gap:6px;font-weight:700;margin-top:3px;min-width:0}
.recrider .av{width:22px;height:22px}.recrider span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.celln{display:inline-flex;align-items:center;gap:6px;max-width:100%;min-width:0;vertical-align:middle}.celln>span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.csel{background:rgba(0,0,0,.28);border:1px solid var(--line);border-radius:8px;color:var(--ink);font-family:inherit;font-size:12px;padding:6px 8px;cursor:pointer;width:100%}
.recval{flex:0 0 auto;color:var(--acc);font-weight:700;font-size:15px}
.vsec{margin-bottom:14px}.vtitle{font-family:Orbitron,sans-serif;font-size:11px;letter-spacing:.6px;text-transform:uppercase;color:var(--gold);margin:0 0 6px}
.blist{display:flex;flex-direction:column;gap:3px;margin-top:4px}
.brow{position:relative;display:flex;align-items:center;gap:9px;padding:6px 11px;border-radius:7px;font-size:13px;overflow:hidden;background:rgba(255,255,255,.03)}
.bfill{position:absolute;left:0;top:0;bottom:0;border-radius:7px;background:linear-gradient(90deg,rgba(46,168,255,.30),rgba(46,168,255,.09));z-index:0;transition:width .55s cubic-bezier(.2,.8,.2,1)}
.brow>:not(.bfill){position:relative;z-index:1}
.brow .brk{color:var(--mut);font-variant-numeric:tabular-nums;min-width:14px;text-align:right}
.brow .blab{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.brow .bpct{color:var(--ink);font-weight:600;font-variant-numeric:tabular-nums}
.winpin{width:36px;height:36px;border-radius:50%;border:2px solid var(--acc);background:#0e1326 center/cover;box-shadow:0 0 0 4px rgba(46,168,255,.22),0 0 20px rgba(46,168,255,.65)}
#gear{position:fixed;left:14px;bottom:14px;z-index:560;width:38px;height:38px;display:flex;align-items:center;justify-content:center;background:var(--surf);border:1px solid var(--line);border-radius:9px;color:var(--mut);cursor:pointer;box-shadow:var(--shadow);transition:color .2s}
#gear:hover{color:var(--acc)}#gear svg{width:18px;height:18px}
#gear.show{opacity:.45;transition:opacity .3s ease,color .2s}#gear.show:hover{opacity:1}/* Gone on touch, where the dock lies on top of it and the header carries one instead. This
   has to come AFTER `#gear{...display:flex...}` above: same specificity, so source order is
   the whole contest, and declared with the #pgear rule ninety lines earlier it lost and the
   phone got two gears, one of them still unreachable. */
@media(hover:none) and (pointer:coarse){#gear{display:none}}
.cfgpop{position:fixed;left:14px;bottom:60px;z-index:900;display:none;flex-direction:column;gap:12px;min-width:264px;max-width:calc(100vw - 28px);background:linear-gradient(158deg,rgba(26,40,78,.86),rgba(8,12,26,.87));backdrop-filter:blur(16px);border:1px solid var(--line);border-radius:12px;box-shadow:0 24px 70px rgba(0,0,0,.6);padding:14px}
.cfgpop.open{display:flex}
.csep{height:1px;background:var(--line);margin:2px 0}
/* "Home screen" is 100px in Spanish and Italian; these two labels may take a second line
   rather than end in an ellipsis. The rows above keep their one-line rule. */
.crow.cwrap>span{white-space:normal;line-height:1.2;overflow:visible}
/* The site's modal. Nothing here was reusable: `.cfgpop` is an anchored popover and the
   crews confirms are inline by design, so neither takes the page away from you. */
.scrim{position:fixed;inset:0;z-index:2600;display:none;align-items:center;justify-content:center;padding:16px;background:rgba(4,7,16,.72);backdrop-filter:blur(3px)}
.scrim.open{display:flex}
.sheet{width:min(96vw,560px);max-height:min(84dvh,860px);display:flex;flex-direction:column;background:linear-gradient(158deg,rgba(26,40,78,.96),rgba(8,12,26,.97));border:1px solid var(--line);border-radius:12px;box-shadow:0 30px 90px rgba(0,0,0,.7)}
.sheethead{display:flex;align-items:center;gap:12px;padding:13px 15px;border-bottom:1px solid var(--line)}
.sheethead b{flex:1;font-size:13px;letter-spacing:.5px;text-transform:uppercase;color:#cfe0ff}
.sheethead button{background:none;border:0;color:var(--mut);cursor:pointer;padding:0}
.sheethead button:hover{color:var(--acc)}
.sheethead button svg{width:18px;height:18px;display:block}
/* The body scrolls, not the dialog: a capped sheet whose CONTENT grows is a sheet
   whose close button leaves the screen. */
.sheetbody{overflow:auto;padding:15px;-webkit-overflow-scrolling:touch}
/* On a phone a dialog that is 84dvh tall inside a 96vw box reads as a card floating on a
   page you cannot use; at this width there is nothing behind it worth preserving, so it
   takes the screen. Asked for on the crew emblem view, which is one big picture plus a
   code somebody else has to scan off it. */
@media(max-width:560px){.sheet{width:96vw;max-height:94dvh}.sheetbody{padding:14px 13px 20px}}
.crow{display:grid;grid-template-columns:90px 1fr;align-items:center;gap:10px;font-size:12px;color:var(--mut);letter-spacing:.4px}
.crow>span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.segs{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.seg{display:grid;grid-template-columns:1fr 1fr;gap:4px;background:rgba(0,0,0,.28);border:1px solid var(--line);border-radius:8px;padding:3px}
.seg button{background:transparent;border:0;color:var(--mut);border-radius:6px;padding:5px 9px;font-size:11px;cursor:pointer}
.seg button.on{background:var(--acc);color:#04101f;font-weight:700}
/* Seven labelled buttons do not fit a tablet: measured 802px of dock in a 760px
   window, clipped on both sides, with the Riders icon and the App label cut off.
   Tighter rather than wordless -- dropping the labels is what the 560px query below
   is for, and a globe and a wheel glyph alone are hard to tell apart. */
@media(max-width:880px){.dock button{padding:10px 9px;gap:6px}}
/* Icons only, when the words do not fit. Set by fitDock() below rather than by a
   breakpoint, because the width that fits depends on how long the words are: the
   dock is 802px in English at 1440 and 882px in Turkish, and sixteen of nineteen
   locales outgrow the screen somewhere between 561 and 812px. Ellipsising them
   instead -- which is what this used to do -- cut all seven labels in English at
   700px, the active tab included. */
/* `nowrap` so fitDock() measures the NATURAL single-line width. Without it a label may
   wrap, and CJK breaks between characters, so `scrollWidth` returns min-content -- one
   glyph per line -- and the fit test reads 427px for a Japanese dock that needs 587.
   No ellipsis: the words are shown whole or the row drops to icons. */
.dock .lbl{white-space:nowrap}
.dock.icons .lbl{display:none}.dock.icons button{padding:11px}
/* 44px, the minimum a finger gets. With the label hidden a dock button is an 18px icon in
   11px of padding, which measures 40x40 -- the one control on a phone that is always on
   screen, and the only way into any panel. A reviewer measured it; it is app-wide rather
   than a crews thing, which is why it sat unfixed. `min-width`/`min-height` rather than
   more padding, so the icon does not move and nothing else reflows. */
@media(max-width:560px){.dock button .lbl{display:none}.dock button{padding:11px;min-width:44px;min-height:44px;justify-content:center}
/* phones: size tabs to their label (not a fixed 176px) so 4-5 fit per swipe
   instead of barely 2, and tighten them a touch for density */
.tabs{grid-auto-columns:114px;gap:5px}
.tab{min-height:34px;padding:4px 10px;font-size:11.5px;gap:6px}
.tab svg{width:13px;height:13px}}
</style></head><body>
<!-- The halftone goes INSIDE the map. It is the map's texture and nothing else's, and as a
     sibling at z-index 1 it sat above #map's whole stacking context (z-index 0) -- which
     includes everything MapLibre builds: the canvas, the crew badges, and the popup. So the
     dot screen multiplied over the crew popup too, and read most clearly inside its two
     buttons, the lightest flat surface in the box. Erwin saw it there and asked whether the
     crew pattern was leaking; it was this, at 4px pitch and 22%.
     As a CHILD it still beats the canvas, the markers and the controls, which are all
     z-index auto, and loses to .crewpop at 560 -- so the map keeps its texture and the one
     surface whose job is to be read comes out clean. -->
<div id="map"><div id="dots"></div></div>
<div id="veil"></div>
__TESTWM__
<video id="intro" autoplay muted playsinline preload="auto"><source src="/static/intro.mp4" type="video/mp4"></video>
<div id="introfx"></div>
<script>
/* Synchronous: if the intro is off (admin site-wide OR this visitor's gear-menu choice),
   kill the autoplaying video BEFORE first paint so no frame ever flashes. */
(function(){try{var c=window.__CFG__||{};
  if(c.intro_enabled===false||localStorage.getItem("eucstats_intro_off")==="1"){
    var v=document.getElementById("intro"),f=document.getElementById("introfx");
    if(v){try{v.pause();}catch(e){}v.remove();} if(f)f.remove();
  }}catch(e){}})();
</script>
<div class="topbar intro">
  <div id="champ" class="champ" style="display:none"></div>
  <div id="chips" class="chips"></div>
</div>
<div class="rfoot intro">
  <a href="https://eucplanet.ried.no" target="_blank" rel="noopener"><img src="/static/euc-planet.svg" alt=""/><span><span data-i18n="foot.poweredby">powered by</span> <b>EUC&nbsp;Planet</b></span></a>
  <a href="https://github.com/eried/eucstats" target="_blank" rel="noopener" aria-label="eucstats on GitHub"><svg viewBox="0 0 16 16" fill="currentColor"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.03 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z"/></svg><span>GitHub</span></a>
  <span class="ver" title="HTML last-modified date (auto-updated on deploy)">build __BUILD__</span>
</div>
<div class="panel" id="panel"><div class="phead"><b id="ptitle"></b><div class="pacts"><button id="phelp" data-i18n-title="crew.how.h" data-i18n-aria="crew.how.h" title="How crews work" aria-haspopup="dialog"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M9.2 9.3a3 3 0 1 1 3.8 3.4c-.7.3-1 .9-1 1.6v.4" stroke-linecap="round"/><path d="M12 17.6v.01" stroke-linecap="round" stroke-width="2.4"/></svg></button><button id="ppeek" data-i18n-title="panel.peek" title="Preview as a normal visitor" style="display:none"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></svg></button><button id="pgear" data-i18n-title="aria.settings" data-i18n-aria="aria.settings" title="Settings" aria-label="Settings"><svg class="ic" viewBox="0 0 24 24" fill="currentColor"><path d="M19.14 12.94a7.49 7.49 0 0 0 .05-.94 7.49 7.49 0 0 0-.05-.94l2.03-1.58a.5.5 0 0 0 .12-.64l-1.92-3.32a.5.5 0 0 0-.61-.22l-2.39.96a7 7 0 0 0-1.62-.94l-.36-2.54a.5.5 0 0 0-.5-.42h-3.84a.5.5 0 0 0-.5.42l-.36 2.54a7 7 0 0 0-1.62.94l-2.39-.96a.5.5 0 0 0-.61.22L2.74 8.84a.5.5 0 0 0 .12.64l2.03 1.58a7.49 7.49 0 0 0 0 1.88l-2.03 1.58a.5.5 0 0 0-.12.64l1.92 3.32a.5.5 0 0 0 .61.22l2.39-.96a7 7 0 0 0 1.62.94l.36 2.54a.5.5 0 0 0 .5.42h3.84a.5.5 0 0 0 .5-.42l.36-2.54a7 7 0 0 0 1.62-.94l2.39.96a.5.5 0 0 0 .61-.22l1.92-3.32a.5.5 0 0 0-.12-.64l-2.03-1.58ZM12 15.5A3.5 3.5 0 1 1 12 8.5a3.5 3.5 0 0 1 0 7Z"/></svg></button><button id="prefresh" data-i18n-title="act.refresh" data-i18n-aria="act.refresh" title="Refresh" aria-label="Refresh"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12a9 9 0 1 1-2.64-6.36M21 4v5h-5"/></svg></button><button id="pclose" data-i18n-aria="panel.close" data-i18n-title="panel.close"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div></div><div class="pbody" id="pbody"></div></div>
<div class="dock intro">
  <button class="intro" data-p="riders" data-i18n-aria="dock.riders" data-i18n-title="dock.riders" aria-label="Riders"><svg class="ic" viewBox="0 0 24 24" fill="currentColor"><circle cx="8" cy="8" r="3.2"/><path d="M2.5 19c0-3 2.5-5 5.5-5s5.5 2 5.5 5z"/><circle cx="17" cy="9" r="2.6"/><path d="M14.6 14.4c2.8-.7 5.6 1 6.4 4.6h-4.8z"/></svg><span class="lbl" data-i18n="dock.riders">Riders</span></button>
  <button class="intro" data-p="crews" data-i18n-aria="dock.crews" aria-label="Crews"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="3" width="8" height="8" rx="1" fill="currentColor" stroke="none"/><rect x="3" y="13" width="8" height="8" rx="1" fill="currentColor" stroke="none"/><rect x="13" y="13" width="8" height="8" rx="1"/></svg><span class="lbl" data-i18n="dock.crews">Crews</span><span class="dockdot" id="crewsdot" hidden></span></button>
  <button class="intro" data-p="countries" data-i18n-aria="dock.countries" data-i18n-title="dock.countries" aria-label="Countries"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 21V3"/><path d="M5 4h13l-2.6 4 2.6 4H5"/></svg><span class="lbl" data-i18n="dock.countries">Countries</span></button>
  <button class="intro" data-p="wheels" data-i18n-aria="title.wheels" aria-label="Wheel models"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="12" cy="12" r="9.2"/><circle cx="12" cy="12" r="5.3"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/><path d="M12 2.8v3.3M12 17.9v3.3M2.8 12h3.3M17.9 12h3.3M5.3 5.3l2.3 2.3M16.4 16.4l2.3 2.3M18.7 5.3l-2.3 2.3M7.6 16.4l-2.3 2.3" stroke-linecap="round"/></svg><span class="lbl" data-i18n="dock.wheels">Wheels</span></button>
  <button class="intro" data-p="brands" data-i18n-aria="title.brands" aria-label="Wheel brands"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M3 11V4h7l10.5 10.5L14 21 3 11Z"/><circle cx="7.3" cy="7.8" r="1.5" fill="currentColor" stroke="none"/></svg><span class="lbl" data-i18n="dock.brands">Brands</span></button>
  <button class="intro" data-p="records" data-i18n-aria="title.records" aria-label="All-time records"><svg class="ic" viewBox="0 0 24 24" fill="currentColor"><path d="M18 2H6v2H3v3a4 4 0 0 0 4 4 5 5 0 0 0 4 3.9V18H8v3h8v-3h-3v-3.1A5 5 0 0 0 17 11a4 4 0 0 0 4-4V4h-3V2Zm0 4h1v1a2 2 0 0 1-1 1.7V6ZM5 7V6h1v2.7A2 2 0 0 1 5 7Z"/></svg><span class="lbl" data-i18n="dock.records">Records</span></button>
  <button class="intro" data-p="tech" data-i18n-aria="title.tech" data-i18n-title="title.tech" aria-label="App &amp; OS"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="7" y="2" width="10" height="20" rx="2.6"/><path d="M10.5 18.5h3" stroke-linecap="round"/></svg><span class="lbl" data-i18n="dock.app">App</span></button>
</div>
<button id="gear" class="intro" data-i18n-title="aria.settings" title="Settings"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M19.14 12.94a7.49 7.49 0 0 0 .05-.94 7.49 7.49 0 0 0-.05-.94l2.03-1.58a.5.5 0 0 0 .12-.64l-1.92-3.32a.5.5 0 0 0-.61-.22l-2.39.96a7 7 0 0 0-1.62-.94l-.36-2.54a.5.5 0 0 0-.5-.42h-3.84a.5.5 0 0 0-.5.42l-.36 2.54a7 7 0 0 0-1.62.94l-2.39-.96a.5.5 0 0 0-.61.22L2.74 8.84a.5.5 0 0 0 .12.64l2.03 1.58a7.49 7.49 0 0 0 0 1.88l-2.03 1.58a.5.5 0 0 0-.12.64l1.92 3.32a.5.5 0 0 0 .61.22l2.39-.96a7 7 0 0 0 1.62.94l.36 2.54a.5.5 0 0 0 .5.42h3.84a.5.5 0 0 0 .5-.42l.36-2.54a7 7 0 0 0 1.62-.94l2.39.96a.5.5 0 0 0 .61-.22l1.92-3.32a.5.5 0 0 0-.12-.64l-2.03-1.58ZM12 15.5A3.5 3.5 0 1 1 12 8.5a3.5 3.5 0 0 1 0 7Z"/></svg></button>
<div id="cfg" class="cfgpop"></div>
<div class="scrim" id="scrim" hidden><div class="sheet" role="dialog" aria-modal="true" aria-labelledby="sheettitle"><div class="sheethead"><b id="sheettitle"></b><button id="sheetclose" data-i18n-aria="panel.close" data-i18n-title="panel.close" title="Close"><svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div><div class="sheetbody" id="sheetbody"></div></div></div>
<div id="tip"></div>
<script src="https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js"></script>
<script>
const API="/api/v1";
const j=p=>fetch(API+p).then(r=>r.json());
const HIDE=Object.assign({boards:[],app:[],records:[],groups:{countries:[],wheels:[],brands:[]},sec:{}},window.__HIDE__||{});
const ADMIN=!!window.__ADMIN__;   // logged-in admin: show hidden metrics dimmed instead of removing them
let ASPUBLIC=false;               // admin "eye" toggle: preview exactly what a normal visitor sees
function isAdminView(){return ADMIN&&!ASPUBLIC;}
const HEAT=Object.assign({zoom:0.1,radius:60,zoom_growth:1,intensity:1,glow_floor:0.45,opacity:0.62},window.__HEAT__||{});
// --- i18n: browser auto-detect or saved cogwheel choice, English fallback per key ---
const I18N=window.__I18N__||{en:{}};
const LANGS=window.__LANGS__||{en:"English"};
function _mapLang(raw){if(!raw)return null;const lc=(""+raw).toLowerCase(),base=lc.split("-")[0],reg=(lc.split("-")[1]||"").toUpperCase();
  if(base==="en")return /^(GB|UK|IE|AU|NZ|ZA|IN)$/.test(reg)?"en-GB":"en";
  if(base==="pt")return /^(PT|AO|MZ|CV|GW|ST|TL)$/.test(reg)?"pt-PT":"pt-BR";
  if(base==="in"||base==="id")return "id";
  if(base==="zh")return /(^|-)(tw|hk|mo|hant)(-|$)/.test(lc)?"zh-TW":"zh";
  if(base==="nb"||base==="nn"||base==="no")return "no";
  if(base==="es"){const LAT=["419","MX","AR","CO","CL","PE","VE","EC","GT","CU","BO","DO","HN","PY","SV","NI","CR","PA","UY","PR","US"];return LAT.indexOf(reg)>=0?"es-419":"es";}
  return LANGS[base]?base:null;}
// A stored code, or one it maps to: a cookie written before Traditional Chinese was renamed
// (zh-Hant) still lands on zh-TW instead of dropping the rider back to English.
function _knownLang(v){if(!v)return "";if(LANGS[v])return v;const m=_mapLang(v);return m&&LANGS[m]?m:"";}
// Shared with eucviewer.ried.no like the units are: a cookie on the parent domain, read before
// this site's own localStorage. The viewer has more languages; a code missing here is ignored.
function _sharedLang(){try{const m=document.cookie.match(/(?:^|;\s*)euc_lang=([^;]*)/);const v=m?decodeURIComponent(m[1]):"",k=_knownLang(v);if(k&&k!==v)_shareLang(k);return k;}catch(e){return "";}}
function _shareLang(l){try{const dom=/(^|\.)ried\.no$/.test(location.hostname)?"; domain=ried.no":"";
  document.cookie="euc_lang="+encodeURIComponent(l)+dom+"; path=/; max-age=31536000; samesite=lax";}catch(e){}}
// `?lang=` and `?units=` in the address win for this page view and are not stored, the same
// as on the viewer: a link somebody shares must not overwrite the choice the reader had made.
function _urlParam(k){try{return new URLSearchParams(location.search).get(k)||"";}catch(e){return "";}}
function _detectLang(){try{const f=_knownLang(_urlParam("lang"));if(f)return f;const c=_sharedLang();if(c)return c;const s=_knownLang(localStorage.getItem("eucstats_lang"));if(s)return s;
  const navs=(navigator.languages&&navigator.languages.length)?navigator.languages:[navigator.language||"en"];
  for(let i=0;i<navs.length;i++){const m=_mapLang(navs[i]);if(m&&LANGS[m])return m;}}catch(e){}return "en";}
let LANG=_detectLang();
// only EN + the visitor's language are injected; fetch any other on demand
async function ensureLang(l){if(l==="en"||(I18N[l]&&Object.keys(I18N[l]).length))return;
  try{const d=await j("/i18n/"+encodeURIComponent(l));if(d&&!d.detail)I18N[l]=d;}catch(e){}}
function t(k,vars){let s=(I18N[LANG]&&I18N[LANG][k]);if(s==null)s=(I18N.en&&I18N.en[k]);if(s==null)s=k;
  if(vars)for(const p in vars)s=s.split("{"+p+"}").join(vars[p]);return s;}
/* Does the nav fit, in this language, at this width?
   The buttons are flex children, so under the `max-width` cap they SHRINK rather than
   overflow and `scrollWidth` stays equal to `clientWidth` while the words are being
   squeezed -- at 700px English wants 716 and Turkish 797 against a 683 box, and a
   scrollWidth check called both of them fine. So the cap comes off for the length of
   one measurement. */
function fitDock(){var d=document.querySelector(".dock");if(!d)return;
  d.classList.remove("icons");
  var prev=d.style.maxWidth;d.style.maxWidth="none";
  var natural=d.scrollWidth;d.style.maxWidth=prev;
  if(natural>window.innerWidth-16)d.classList.add("icons");}
function applyI18n(){
  document.querySelectorAll("[data-i18n]").forEach(e=>{e.textContent=t(e.getAttribute("data-i18n"));});
  document.querySelectorAll("[data-i18n-title]").forEach(e=>{e.title=t(e.getAttribute("data-i18n-title"));});
  /* aria-label beats title for the accessible name, so a translated title on a
     hard-coded label changes nothing a screen reader says. */
  document.querySelectorAll("[data-i18n-aria]").forEach(e=>{e.setAttribute("aria-label",t(e.getAttribute("data-i18n-aria")));});
  try{document.documentElement.lang=LANG;}catch(e){}
  /* the words just changed length, which is the other half of whether they fit */
  fitDock();}
// Rider-supplied text goes into innerHTML all over this page, so it is escaped on the way in.
// A name like `<svg/onload=...>` fits the 3..20 character rule, and a flag was stored as sent.
const escH=s=>String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
// A flag is a country code (or a region such as gb-sct) and nothing else: anything else draws no flag.
const cc=c=>c&&/^[a-z]{2}(-[a-z]{2,3})?$/i.test(""+c)?`<img class="flag" src="https://flagcdn.com/24x18/${(""+c).toLowerCase()}.png" alt="${(""+c).toUpperCase()}" loading="lazy"/>`:"";
const _RN=(()=>{try{return new Intl.DisplayNames([navigator.language||"en"],{type:"region"});}catch(e){return null;}})();
const cname=c=>{if(!c)return "";try{return (_RN&&_RN.of((""+c).toUpperCase()))||c;}catch(e){return c;}};
// --- incognito riders (speed boards only) -------------------------------------------
// A speed entry above the local limit is published with no identity: the server sends an
// alias and a "mark" instead of a name, flag, avatar and rider id. Nothing here can undo
// that, because nothing here was ever given the identity. For a signed-in admin the server
// DOES send the real rider alongside the marker, so the eye toggle can show either view -
// which is why this asks isAdminView() rather than trusting the payload alone.
const anonView=e=>!!(e&&e.anon)&&!(isAdminView()&&(e.id!=null||e.country!=null));
// Deterministic pattern drawn from the mark: stable per rider (so one anonymous rider keeps
// one face across the board) and carrying nothing that can be run backwards.
function dazzle(mark){
  const h=[];for(let i=0;i<(mark||"").length;i++)h.push(parseInt(mark[i],16)||0);
  if(!h.length)h.push(0);
  const hue=((h[0]*16+(h[1]||0))*360/256)|0;
  let cells="";
  for(let y=0;y<5;y++)for(let x=0;x<3;x++){
    if((h[(y*3+x)%h.length]&1)===0)continue;
    const c=`hsl(${(hue+h[(y+x)%h.length]*7)%360},64%,${52+(h[(y*2+x)%h.length]%5)*4}%)`;
    cells+=`<rect x="${x*10}" y="${y*10}" width="10" height="10" fill="${c}"/>`;
    if(x<2)cells+=`<rect x="${(4-x)*10}" y="${y*10}" width="10" height="10" fill="${c}"/>`;
  }
  return "data:image/svg+xml;utf8,"+encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="50" height="50" viewBox="0 0 50 50">`+
    `<rect width="50" height="50" fill="hsl(${hue},34%,16%)"/>${cells}</svg>`);
}
// A neutral stand-in at exactly the same 20x15 geometry as a real flag, so rows still
// line up. Inline SVG rather than an emoji: .flag is sized and shadowed for an <img>,
// so a glyph in that box gets clipped into a rectangle, and 🌐 is missing from some
// system fonts entirely. No country colours, by design.
/* A template and a call, not a const with a hook on it: this is interpolated into
   panel HTML at render time, and applyI18n() runs at boot and on a language change,
   both before the panel re-renders -- so its querySelectorAll never met this node and
   the hook shipped eighteen translations that could not reach anybody. */
const GLOBE_TPL='<svg class="flag anonflag" viewBox="0 0 20 15" role="img" aria-label="__A__">'
  +'<rect width="20" height="15" rx="2" fill="#252d4d"/>'
  +'<circle cx="10" cy="7.5" r="4.3" fill="none" stroke="#9aa6c8" stroke-width="1.1"/>'
  +'<path d="M5.7 7.5h8.6M10 3.2c1.85 2.2 1.85 6.4 0 8.6M10 3.2c-1.85 2.2-1.85 6.4 0 8.6" fill="none" stroke="#9aa6c8" stroke-width="1.1" stroke-linecap="round"/>'
  +'</svg>';
const GLOBE=()=>GLOBE_TPL.replace("__A__",t("flag.hidden").replace(/"/g,"&quot;"));
const anonName=e=>escH(e.alias||e.name||"Rider");
// One character off a rider's name, for the disc that would otherwise be an empty circle.
// A whitelist rather than an escaper: `esc` lives in crews.js's IIFE and does not exist in
// this scope, and calling it here threw `ReferenceError` on every avatar-less rider, which
// emptied the whole territory block of every crew anybody had ridden for. For a single
// character a whitelist is the shorter answer anyway -- nothing that matters in HTML is a
// letter -- and it cannot throw.
const avInitial=e=>{
  const c=String((anonView(e)?anonName(e):(e&&e.name)||"?")).trim().charAt(0);
  return !c||/[<>&"'`\\/]/.test(c)?"?":c.toUpperCase();
};
const av=(id,has,e)=>anonView(e)?`<img class="av anonav" alt="" src="${dazzle(e.mark)}"/>`
  // An initial, not an empty disc. Four of these stacked in "who rode for it" read as four
  // broken images; the same circle with a letter in it reads as four people.
  :(has===false?`<span class="av avph">${avInitial(e)}</span>`:`<img class="av" alt="" src="${API}/riders/${encodeURIComponent(id)}/avatar" onerror="this.style.visibility='hidden'"/>`);
const rider=e=>`<span class="rider${e&&e.anon?' anonrow':''}">${av(e.id,e.has_avatar,e)}${anonView(e)?GLOBE():cc(e.flag)}<span>${anonView(e)?anonName(e):escH(e.name||'rider')}</span></span>`;
const CROWN='<svg viewBox="0 0 24 24" fill="currentColor"><path d="M3 7l4.5 4L12 4l4.5 7L21 7l-1.8 12H4.8L3 7Z"/></svg>';
const FLAG='<svg class="cflag" viewBox="0 0 24 24"><path d="M5 21V3" stroke="#caa12f" stroke-width="2" fill="none" stroke-linecap="round"/><path class="cflagwave" d="M6 4h11l-2.4 3.3L17 10.6H6z" fill="#ffd24a"/></svg>'
/* The crews deck's own mark: four held squares, which is what the mode is about. This was two
   block CHARACTERS reusing `.cflag`, the class the flag SVG above is sized by -- so it rendered
   as two plain white rectangles that read as a missing glyph. An icon beside an icon has to be
   an icon. */
const CREWMARK='<svg class="cflag" viewBox="0 0 24 24" fill="none"><rect x="3" y="3" width="8.4" height="8.4" rx="1.4" fill="#ff8ad8"/><rect x="12.6" y="3" width="8.4" height="8.4" rx="1.4" fill="#ff8ad8" opacity=".45"/><rect x="3" y="12.6" width="8.4" height="8.4" rx="1.4" fill="#ff8ad8" opacity=".45"/><rect x="12.6" y="12.6" width="8.4" height="8.4" rx="1.4" fill="#ff8ad8"/></svg>';
const CHEV='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4v3a2 2 0 0 1-2 2H4M20 9h-3a2 2 0 0 1-2-2V4M4 15h3a2 2 0 0 1 2 2v3M15 20v-3a2 2 0 0 1 2-2h3"/></svg>';
const IC={
 early:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3 18h18M12 9a4 4 0 0 1 4 4H8a4 4 0 0 1 4-4zM12 5V3M5 9 3.5 7.5M19 9l1.5-1.5"/></svg>',
 peak:'<svg viewBox="0 0 24 24" fill="currentColor"><path d="M3 20h18L14 7l-3.5 6L8 10z"/></svg>',
 energy:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M3 21V10l5 3V10l5 3V7l8 5v9z"/></svg>',
 explorer:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M15.5 8.5 13 13l-4.5 2.5L11 11z"/></svg>',
 bigday:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4M12 13v4M10 15h4" stroke-linecap="round"/></svg>',
 commuter:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>',
 frequent:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 2l4 4-4 4"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><path d="M7 22l-4-4 4-4"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/></svg>',
 marathon:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="14" r="8"/><path d="M12 14V9.5M9 2h6"/></svg>',
 pace:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 18a8 8 0 1 1 16 0"/><path d="M12 14l4-2.5"/></svg>',
 battery:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="8" width="16" height="9" rx="2"/><path d="M21 11v3" stroke-linecap="round"/><path d="M6 12.5h5" stroke-linecap="round"/></svg>',
 night:'<svg viewBox="0 0 24 24" fill="currentColor"><path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"/></svg>',
 weekend:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/><circle cx="15.5" cy="15.5" r="1.8" fill="currentColor" stroke="none"/></svg>',
 mileage:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M5 5h8a3 3 0 0 1 0 6H8a3 3 0 0 0 0 6h11"/></svg>',
 daily:'<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="12" r="4.5"/><g stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2"/></g></svg>',
 week:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/><rect x="6" y="13" width="4" height="4" fill="currentColor" stroke="none"/></svg>',
 month:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4M7 14h2M11 14h2M15 14h2M7 17h2M11 17h2"/></svg>',
 speed:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 19a8 8 0 1 1 16 0"/><path d="M12 13l4-3.5"/></svg>',
 accel:'<svg viewBox="0 0 24 24" fill="currentColor"><path d="M14 3c4 .5 6.5 3.5 7 7-3 .5-4.6 2.2-6 5l-3-3c1.4-3.6 1.2-6.6 2-9zM8 16l-4 4m6-2l-4 4m0-6l-2 2"/></svg>',
 gforce:'<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l2.6 6.6L21 11l-6.4 2.4L12 20l-2.6-6.6L3 11l6.4-2.4z"/></svg>',
 power:'<svg viewBox="0 0 24 24" fill="currentColor"><path d="M13 2 4 14h6l-1 8 9-12h-6z"/></svg>',
 current:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M2 12c2-6 4-6 6 0s4 6 6 0 4-6 6 0"/></svg>',
 voltage:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="7" width="15" height="10" rx="2"/><path d="M21 10v4"/><path d="M10 9l-2 3.5h3L9 16" stroke-linejoin="round"/></svg>',
 streak:'<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2c1 4-2 5-2 8a2 2 0 0 0 4 0c2 2 3 4 3 6a5 5 0 0 1-10 0c0-4 4-6 5-14z"/></svg>',
 ascent:'<svg viewBox="0 0 24 24" fill="currentColor"><path d="M3 20h18L14 7l-3.2 5.6L8.5 9 3 20z"/></svg>',
 range:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="7" width="17" height="10" rx="2"/><path d="M22 10v4"/><path d="M5.5 10v4M8.5 10v4M11.5 10v4" stroke-linecap="round"/></svg>',
 efficiency:'<svg viewBox="0 0 24 24" fill="currentColor"><path d="M4 20c0-9 7-15 16-15 0 10-6 16-15 16 1-4 4-7 8-9-4 1-7 3-9 8z"/></svg>',
 hours:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l3 2M9 2h6"/></svg>',
 cruise:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9h12v4a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4z"/><path d="M16 10h2a2 2 0 0 1 0 4h-2"/><path d="M7 3c0 1.2-1 1.2-1 2.5M11 3c0 1.2-1 1.2-1 2.5"/></svg>',
 globe:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.6 2.7 2.6 15.3 0 18M12 3c-2.6 2.7-2.6 15.3 0 18"/></svg>',
 altking:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M3 20l6-11 4 6 2-3 6 8z"/><path d="M9 9l1.4-3"/></svg>',
 freespin:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 4v4h-4"/></svg>',
 sag:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="7" width="15" height="10" rx="2"/><path d="M21 10v4"/><path d="M8 9l3 3-3 3"/></svg>',
 rocket:'<svg viewBox="0 0 24 24" fill="currentColor"><path d="M14 3c4 .5 6.5 3.5 7 7-3 .5-4.6 2.2-6 5l-3-3c1.4-3.6 1.2-6.6 2-9zM8 16l-4 4m6-2l-4 4m0-6l-2 2"/></svg>',
 brake:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.2"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3" stroke-linecap="round"/></svg>',
 cutouts:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.3 3.2 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.2a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/></svg>'};
const GIC_PPL='<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="9" cy="8" r="3"/><path d="M3.5 19a5.5 5.5 0 0 1 11 0z"/></svg>';
const GIC_TRIP='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M5 19c3-2 4-6 4-9a3 3 0 0 1 6 0c0 4 1 7 4 9"/></svg>';
const BOARDS=[
 {k:"mileage",c:"total_km",u:" km",conv:"dist"},
 {k:"daily",c:"best_day_km",u:" km",conv:"dist"},
 {k:"week",c:"best_week_km",u:" km",conv:"dist"},
 {k:"month",c:"best_month_km",u:" km",conv:"dist"},
 {k:"speed",c:"best_speed",u:" km/h",conv:"spd"},
 {k:"accel",c:"accel_s",u:" s"},
 {k:"gforce",c:"best_gforce",u:" g"},
 {k:"voltage",c:"peak_voltage",u:" V"},
 {k:"streak",c:"longest_streak",u:" d"},
 {k:"ascent",c:"ascent_m",u:" m",conv:"alt"},
 {k:"range",c:"range_km",u:"",conv:"dist"},
 {k:"efficiency",c:"wh_per_km",u:" Wh/km"},
 {k:"hours",c:"hours",u:" h"},
 {k:"cruise",c:"slow_km",u:"",conv:"dist"},
 {k:"globe",c:"countries",u:""},
 {k:"altking",c:"alt_range",u:" m",conv:"alt"},
 {k:"frequent",c:"trips_total",u:""},
 {k:"marathon",c:"ride_hours",u:" h"},
 {k:"pace",c:"avg_speed",conv:"spd"},
 {k:"night",c:"night_rides",u:""},
 {k:"weekend",c:"weekend_km",conv:"dist"},
 {k:"early",c:"morning_rides",u:""},
 {k:"peak",c:"peak_ascent",u:" m",conv:"alt"},
 {k:"energy",c:"energy_kwh",u:" kWh"},
 {k:"explorer",c:"areas",u:""},
 {k:"bigday",c:"rides_in_day",u:""},
 {k:"commuter",c:"weekday_km",conv:"dist"},
 {k:"freespin",c:"freespin_kmh",conv:"spd"},
 {k:"cutouts",c:"cutouts",u:""}];
BOARDS.forEach(b=>{b.nk="b."+b.k+".n";b.dk="b."+b.k+".d";});   // i18n keys (English lives in i18n.py)
// gated boards (server spec): same name per metric, gate baked in, value under "v"
const BTONE={brkg:"#ff5b6e",brk30:"#ff5b6e",brk50:"#ff5b6e",stop30:"#ff5b6e",stop50:"#ff5b6e",   // braking → red
             accg:"#36d399",acc30:"#36d399",acc50:"#36d399",sprint60:"#36d399",sprint100:"#36d399"};   // launch/accel → green
(window.__GATED__||[]).forEach(g=>{BOARDS.push({k:g.k,nk:"b."+g.base+".n",dk:"b."+g.base+".d",c:"v",u:g.u,conv:g.conv||undefined,ic:g.ic,min_s:g.min_s,min_km:g.min_km,tone:BTONE[g.base]});});
// admin drag-to-reorder: apply the saved display order (unlisted/new keys keep their natural order)
const ORDER=window.__ORDER__||{};
function orderBy(arr,ord,kf){if(!ord||!ord.length)return arr.slice();const p={};ord.forEach((k,i)=>{p[k]=i;});return arr.slice().sort((a,b)=>(p[kf(a)]!==undefined?p[kf(a)]:1e9)-(p[kf(b)]!==undefined?p[kf(b)]:1e9));}
function rowsCls(n){return n<=3?' onerow':(n>=7?' threerow':'');}   // 1 row (<=3), 3 rows (>=7), else 2
(function(){const o=orderBy(BOARDS,ORDER.boards,b=>b.k);BOARDS.length=0;o.forEach(b=>BOARDS.push(b));})();
// --- units (km/h <-> mph), remembered + smart default by REGION; + map style ---
// The default follows where the rider IS (their timezone), NOT the language their browser
// is set to. Reading the site in English says nothing about which units you use — keying
// off navigator.language served miles to every Dane, German and Japanese on an English UI.
// Only four countries use imperial road units, so we list their zones explicitly and treat
// every other (or unrecognized) zone as metric: never guess imperial.
const MI=0.621371;
const IMPERIAL_TZ={"America/Puerto_Rico":"US","America/St_Thomas":"US","Pacific/Pago_Pago":"US","Pacific/Guam":"US","Pacific/Saipan":"US","Pacific/Midway":"US","Pacific/Wake":"US","Europe/Belfast":"GB","Europe/Jersey":"GB","Europe/Guernsey":"GB","Europe/Isle_of_Man":"GB","America/New_York":"US","America/Detroit":"US","America/Kentucky/Louisville":"US","America/Kentucky/Monticello":"US","America/Indiana/Indianapolis":"US","America/Indiana/Vincennes":"US","America/Indiana/Winamac":"US","America/Indiana/Marengo":"US","America/Indiana/Petersburg":"US","America/Indiana/Vevay":"US","America/Indiana/Tell_City":"US","America/Indiana/Knox":"US","America/Chicago":"US","America/Menominee":"US","America/North_Dakota/Center":"US","America/North_Dakota/New_Salem":"US","America/North_Dakota/Beulah":"US","America/Denver":"US","America/Boise":"US","America/Phoenix":"US","America/Los_Angeles":"US","America/Anchorage":"US","America/Juneau":"US","America/Sitka":"US","America/Metlakatla":"US","America/Yakutat":"US","America/Nome":"US","America/Adak":"US","Pacific/Honolulu":"US","Europe/London":"GB","Africa/Monrovia":"LR","Asia/Yangon":"MM","Asia/Rangoon":"MM"};
// Which quantities each profile shows in imperial (d=distance/speed, t=temperature, a=altitude).
// The UK and Myanmar use miles and mph on the road but Celsius and metres for everything else,
// so "imperial" is per-quantity — one global flag handed British riders °F and feet they never use.
// The gear menu has two switches, km|mi and °C|°F; altitude has none and follows temperature
// (everywhere that reads the weather in °F also measures a hill in feet).
// Three independent flags and nothing derived: distance (and speed), temperature, altitude.
// The key is the value the shared cookie carries, <distance>-<temperature>-<altitude>.
const UNIT_PROFILES={"km-c-m":{"d":0,"t":0,"a":0},"km-c-ft":{"d":0,"t":0,"a":1},"km-f-m":{"d":0,"t":1,"a":0},"km-f-ft":{"d":0,"t":1,"a":1},"mi-c-m":{"d":1,"t":0,"a":0},"mi-c-ft":{"d":1,"t":0,"a":1},"mi-f-m":{"d":1,"t":1,"a":0},"mi-f-ft":{"d":1,"t":1,"a":1}};
function unitFor(d,t,a){return (d?"mi":"km")+"-"+(t?"f":"c")+"-"+(a?"ft":"m");}
const REGION_PROFILE={"US":"mi-f-ft","LR":"mi-f-ft","GB":"mi-c-m","MM":"mi-c-m"};
function homeRegion(){try{const tz=Intl.DateTimeFormat().resolvedOptions().timeZone;if(tz)return IMPERIAL_TZ[tz]||"";}catch(e){}return "";}
function defaultUnit(){return REGION_PROFILE[homeRegion()]||"km-c-m";}
// The choice is shared with eucviewer.ried.no through a cookie on the parent domain, which both
// sites can read (localStorage is per site). It is read first: it is the newer of the two whenever
// the units were last changed over there. The name and the value (<distance>-<temperature>-<altitude>:
// km-c-m / mi-c-m / mi-f-ft ...) must match the viewer's static/js/units.js. Older spellings are
// still read: two parts (altitude was feet with Fahrenheit then), the profile names the cookie
// carried at first, and the names this site kept in localStorage. Off ried.no (localhost, a
// fork) it stays with the host.
const SHARED_UNIT={"km-c":"km-c-m","mi-c":"mi-c-m","mi-f":"mi-f-ft","km-f":"km-f-ft","metric":"km-c-m","imperial":"mi-f-ft","road":"mi-c-m","kmh":"km-c-m","mph":"mi-f-ft","kmf":"km-f-ft"};
function normUnit(v){return v?(UNIT_PROFILES[v]?v:(SHARED_UNIT[v]||"")):"";}
function sharedUnit(){try{const m=document.cookie.match(/(?:^|;\s*)euc_units=([^;]*)/);return m?normUnit(decodeURIComponent(m[1])):"";}catch(e){return "";}}
function shareUnit(u){try{const v=normUnit(u);if(!v)return;
  const dom=/(^|\.)ried\.no$/.test(location.hostname)?"; domain=ried.no":"";
  document.cookie="euc_units="+v+dom+"; path=/; max-age=31536000; samesite=lax";}catch(e){}}
let UNIT=normUnit(_urlParam("units").trim().toLowerCase())||sharedUnit()||normUnit(localStorage.getItem("eucstats_unit"))||defaultUnit();
const RASTER=(t,a)=>({version:8,sources:{r:{type:"raster",tiles:[t],tileSize:256,attribution:a,maxzoom:19}},layers:[{id:"r",type:"raster",source:"r"}]});
const STYLES={dark:"https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",light:"https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",voyager:"https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json",satellite:RASTER("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}","© Esri, Maxar"),terrain:RASTER("https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}","© Esri")};
let MAPSTYLE=localStorage.getItem("eucstats_style")||(window.__CFG__&&window.__CFG__.map_style)||"dark";
const U=()=>UNIT_PROFILES[UNIT]||UNIT_PROFILES["km-c-m"];
const mph=()=>!!U().d, fahr=()=>!!U().t, feet=()=>!!U().a;   // per-quantity, not one imperial flag
const r1=n=>Math.round((+n||0)*10)/10, r2=n=>Math.round((+n||0)*100)/100;
const dnum=km=>mph()?(""+r1(km*MI)):(""+r1(km)), dunit=()=>mph()?"mi":"km";
const snum=kmh=>mph()?(""+r1(kmh*MI)):(""+r1(kmh)), sunit=()=>mph()?"mph":"km/h";
const tnum=c=>fahr()?(""+r1(c*9/5+32)):(""+r1(c)), tunit=()=>fahr()?"°F":"°C";   // temperature
const trnum=c=>fahr()?(""+r2(c*9/5)):(""+r2(c)), trunit=()=>fahr()?"°F/s":"°C/s";   // temp rate (a delta: scale only, no +32 offset)
const anum=m=>feet()?(""+Math.round(m*3.28084)):(""+Math.round(m)), aunit=()=>feet()?"ft":"m";   // altitude
function bval(b,v){if(v==null)v=0;
  var s;
  if(b.conv==="dist")s=dnum(v)+" "+dunit();
  else if(b.conv==="spd")s=snum(v)+" "+sunit();
  else if(b.conv==="temp")s=tnum(v)+tunit();
  else if(b.conv==="trate")s=trnum(v)+trunit();
  else if(b.conv==="alt")s=anum(v)+" "+aunit();
  else s=r2(v)+b.u;
  return b.tone?'<span style="color:'+b.tone+'">'+s+'</span>':s;}
function bt(b){return t(b.nk);}
function bd(b){var s=(b.dk==="b.accel.d"&&mph())?t("b.accel.d_mph"):t(b.dk);
  if(b.min_s){s+=" · ≥"+Math.round(b.min_s/60)+"min ≥"+dnum(b.min_km)+dunit();}   // gate, unit-aware
  return s;}
const RECCONV={mileage_king:"dist",longest_trip:"dist",top_speed:"spd"};
const RECUNIT={sustained_w:" W",sustained_a:" A",peak_voltage:" V",max_gforce:" g"};
function recval(k,v){const c=RECCONV[k];if(c==="dist")return dnum(v)+" "+dunit();if(c==="spd")return snum(v)+" "+sunit();return (Math.round(v*100)/100)+(RECUNIT[k]||"");}
let S=null,WC=null,CC=null;   // CC: crew champions, when crews are on
const REGION={America:[-98,39,4],Europe:[12,52,4.2],Asia:[100,34,3.2],Africa:[21,3,3.2],Australia:[134,-25,4],Pacific:[-150,5,3],Atlantic:[-30,35,3],Indian:[75,-15,3],Antarctica:[0,-72,2.6]};
// city/country-level centers so we land near the visitor (e.g. Oslo, not central Europe)
const TZMAP={
 "Europe/Oslo":[10,62,4.3],"Europe/Stockholm":[16,62,4.3],"Europe/Helsinki":[25,63,4.2],"Europe/Copenhagen":[11,56,5],
 "Europe/London":[-2,54,4.7],"Europe/Dublin":[-8,53,5],"Europe/Berlin":[10,51,4.7],"Europe/Paris":[2,47,4.7],
 "Europe/Madrid":[-4,40,4.7],"Europe/Lisbon":[-8,40,5],"Europe/Rome":[12,42,4.7],"Europe/Amsterdam":[5,52,5.2],
 "Europe/Brussels":[4,50,5.2],"Europe/Zurich":[8,47,5.4],"Europe/Vienna":[15,48,5],"Europe/Warsaw":[20,52,4.7],
 "Europe/Prague":[15,50,5.2],"Europe/Athens":[23,39,4.8],"Europe/Moscow":[38,56,3.6],"Europe/Kyiv":[31,49,4.4],
 "Europe/Istanbul":[35,39,4.6],"Asia/Istanbul":[35,39,4.6],
 "America/New_York":[-75,40,4.7],"America/Toronto":[-79,44,4.7],"America/Chicago":[-90,40,4.4],
 "America/Denver":[-105,39,4.7],"America/Los_Angeles":[-119,37,4.7],"America/Vancouver":[-123,49,4.7],
 "America/Mexico_City":[-99,20,4.7],"America/Sao_Paulo":[-47,-22,4.4],"America/Bogota":[-74,4,4.6],
 "America/Argentina/Buenos_Aires":[-58,-35,4.2],"America/Santiago":[-71,-34,4.4],
 "Asia/Tokyo":[138,37,4.5],"Asia/Seoul":[127,36,5],"Asia/Shanghai":[113,32,3.8],"Asia/Hong_Kong":[114,22,5.2],
 "Asia/Singapore":[104,1.3,5.4],"Asia/Bangkok":[101,14,4.6],"Asia/Kolkata":[78,22,3.9],"Asia/Dubai":[54,24,5],
 "Asia/Jerusalem":[35,31,5.4],"Australia/Sydney":[151,-33,4.7],"Australia/Melbourne":[145,-37,4.7],
 "Australia/Perth":[116,-32,4.7],"Pacific/Auckland":[174,-41,4.6],"Africa/Johannesburg":[26,-29,4.6],
 "Africa/Cairo":[31,27,4.4],"Africa/Lagos":[6,8,4.6],"Africa/Nairobi":[37,-1,4.6]};
const easeInOutCubic=t=>t<0.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2;

let map;
// FNV-1a string hash -> deterministic noise per (today + rider), so a winner's
// area is stable for the day but never their exact location (privacy).
function hashStr(s){let h=2166136261>>>0;for(let i=0;i<s.length;i++){h^=s.charCodeAt(i);h=Math.imul(h,16777619)>>>0;}return h>>>0;}
function ringCoords(lon,lat,km,n=72){const c=[],k=Math.cos(lat*Math.PI/180)||1e-6;for(let i=0;i<=n;i++){const a=2*Math.PI*i/n;c.push([lon+(km*Math.cos(a))/(111*k),lat+(km*Math.sin(a))/111]);}return c;}
const DASH=[[0,4,3],[0.5,4,2.5],[1,4,2],[1.5,4,1.5],[2,4,1],[2.5,4,0.5],[3,4,0],[0,0.5,3,3.5],[0,1,3,3],[0,1.5,3,2.5],[0,2,3,2],[0,2.5,3,1.5],[0,3,3,1],[0,3.5,3,0.5]];
let dashStep=-1,dashRunning=false;
function animateDash(){ if(map&&map.getLayer("area-line")){const s=Math.floor((performance.now()/45)%DASH.length); if(s!==dashStep){map.setPaintProperty("area-line","line-dasharray",DASH[s]);dashStep=s;}} requestAnimationFrame(animateDash); }
function showArea(lon,lat,km){
  const ring={type:"Feature",geometry:{type:"LineString",coordinates:ringCoords(lon,lat,km)}};
  if(map.getSource("area")){map.getSource("area").setData(ring);}
  else{
    map.addSource("area",{type:"geojson",data:ring});
    map.addLayer({id:"area-glow",type:"line",source:"area",paint:{"line-color":"#ffd24a","line-width":9,"line-blur":9,"line-opacity":0.3}});
    map.addLayer({id:"area-line",type:"line",source:"area",paint:{"line-color":"#ffd24a","line-width":2.5,"line-dasharray":[0,4,3]}});
  }
  if(!dashRunning){dashRunning=true;animateDash();}
}
function flyToRider(e){
  if(!e||e.lat==null||e.lon==null||!map) return;
  closePanel();
  const key=new Date().toISOString().slice(0,10)+"|"+e.id;       // changes daily, stable within a day
  const R=1.7;                                                          // max privacy noise per axis (km)
  const dxKm=((hashStr(key+"x")%1000)/1000)*2*R-R, dyKm=((hashStr(key+"y")%1000)/1000)*2*R-R;  // -R..+R
  const olat=e.lat+dyKm/111, olon=e.lon+dxKm/(111*(Math.cos(e.lat*Math.PI/180)||1e-6));
  showArea(olon,olat,2.7);                                             // dotted ring near the real area
  map.flyTo({center:[olon,olat],zoom:11.2,curve:1.9,duration:2800,easing:easeInOutCubic,essential:true});
}
// [lon, lat, zoom]. The zoom frames the country: wide for the big ones so a fly-to
// does not land on an anonymous patch of Texas or Siberia, closer for the small ones so
// Denmark is not shown mostly as its neighbours. Missing entries fall back to CTRY_ZOOM.
const CENTROIDS={US:[-98,39,4],GB:[-2,54,5],DE:[10,51,5.2],FR:[2.5,47,5],NO:[9,61,4.6],SE:[16,62,4.4],NL:[5.3,52,6.3],ES:[-3.7,40,5.2],IT:[12.5,42,5.2],PL:[19,52,5.2],CA:[-100,56,3.6],AU:[134,-25,3.9],JP:[138,37,4.6],FI:[26,64,4.4],DK:[10,56,6.2],CH:[8.2,46.8,6.4],AT:[14.5,47.5,5.8],CZ:[15.5,49.8,6.2],PT:[-8,39.5,5.8],SG:[103.8,1.35,9],BR:[-50,-12,3.7],MX:[-102,23,4.5],RU:[95,60,2.7],CN:[104,35,3.6],IN:[79,22,4.2],KZ:[67,48,4],AR:[-64,-38,3.6],ID:[118,-2,4],UA:[31,49,5],BE:[4.5,50.6,7],TR:[35,39,4.8],ZA:[25,-29,4.6],NZ:[172,-41,5],IE:[-8,53.2,6.4],HU:[19.5,47.2,6.2],RO:[25,45.9,5.8],GR:[22,39,5.6],BG:[25.5,42.7,6.2],HR:[16.5,45.2,6.4],RS:[21,44,6.4],SK:[19.7,48.7,6.6],SI:[14.8,46.1,7.4],LT:[24,55.3,6.4],LV:[24.9,56.9,6.6],EE:[25.5,58.7,6.6],KR:[128,36.5,6.2],TH:[101,15,5],PH:[122,12,5],IL:[35,31.5,7.2],AE:[54,24,6.4],CL:[-71,-35,4],CO:[-74,4.5,5],PE:[-75,-10,4.6],LU:[6.1,49.8,8.2],MT:[14.4,35.9,9.4],IS:[-19,65,5.4],HK:[114.15,22.35,9.2]};
const CTRY_ZOOM=5.8;   // fallback for a country with no framing zoom of its own
function flyToCountry(arg){
  if(!map)return;closePanel();
  const isObj=arg&&typeof arg==="object";
  const code=isObj?arg.country:arg, c=CENTROIDS[(""+code).toUpperCase()];
  const lon=(isObj&&arg.lon!=null)?arg.lon:(c?c[0]:null);   // pan to where riders actually are
  const lat=(isObj&&arg.lat!=null)?arg.lat:(c?c[1]:null);
  if(lon==null||lat==null)return;
  // Frame what is actually there. A single zoom per country cannot be right for both a
  // country and its riders: zoom 4 shows the whole US, but every US rider is in the
  // northeast, so that lands on a half-empty map. Fit the box the riders occupy instead,
  // capped so a tight cluster in a big country does not drop to street level. The
  // per-country zoom in CENTROIDS stays as that cap, and as the fallback when there is no
  // box (a country with one rider, or none of its trips carrying a start point).
  const z=(c&&c[2])||CTRY_ZOOM, bb=isObj&&arg.bbox;
  const wide=bb&&(Math.abs(bb[2]-bb[0])>0.25||Math.abs(bb[3]-bb[1])>0.25);
  if(wide){
    try{
      const b=new maplibregl.LngLatBounds([bb[0],bb[1]],[bb[2],bb[3]]);
      map.fitBounds(b,{padding:{top:90,bottom:200,left:60,right:60},maxZoom:z+1.5,
                       duration:2400,essential:true});
      return;
    }catch(e){}
  }
  map.flyTo({center:[lon,lat],zoom:z,curve:1.6,duration:2400,easing:easeInOutCubic,essential:true});
}
function fitTop3(rows,coordFn){
  if(!map||!rows||!rows.length)return;
  const pts=rows.slice(0,3).map(coordFn).filter(p=>p&&p[0]!=null&&p[1]!=null);
  if(!pts.length)return;
  const b=new maplibregl.LngLatBounds();pts.forEach(p=>b.extend(p));
  try{map.fitBounds(b,{padding:{top:90,bottom:340,left:50,right:50},maxZoom:7,duration:2200,essential:true});}catch(e){}
}
let flowRunning=false,flowTok=0,flowTimers=[];
function flowStop(){flowTimers.forEach(clearTimeout);flowTimers=[];flowRunning=false;}   // cancel a run's pending timers + loops
function flowTimer(fn,ms,tok){flowTimers.push(setTimeout(()=>{if(tok===flowTok)fn();},ms));}
function flowClear(){flowTok++;flowStop();if(!map)return;["flow-glow","flow-line","flow-pt"].forEach(l=>{if(map.getLayer(l))map.removeLayer(l);});["flow","flowpts"].forEach(s=>{if(map.getSource(s))map.removeSource(s);});}
function flowDash(tok){flowRunning=true;(function step(){if(tok!==flowTok||!flowRunning||!map.getLayer("flow-line"))return;const s=Math.floor((performance.now()/55)%DASH.length);map.setPaintProperty("flow-line","line-dasharray",DASH[s]);requestAnimationFrame(step);})();}
function arcCoords(a,b,n=48,bulge=0.22){   // curved bezier arc, always bulging UP (north) — flight-path look
  const x1=a[0],y1=a[1],x2=b[0],y2=b[1],mx=(x1+x2)/2,my=(y1+y2)/2,dx=x2-x1,dy=y2-y1;
  let ox=-dy,oy=dx;if(oy<0){ox=-ox;oy=-oy;}   // force the perpendicular bulge toward the top of the map
  const cx=mx+ox*bulge,cy=my+oy*bulge,out=[];
  for(let i=0;i<=n;i++){const t=i/n,u=1-t;out.push([u*u*x1+2*u*t*cx+t*t*x2,u*u*y1+2*u*t*cy+t*t*y2]);}
  return out;
}
function brandFlow(brand){
  if(!map)return;
  flowClear();                      // cancel any prior run's timers + wipe its layers now
  const tok=flowTok;                // this run's id; a newer selection bumps flowTok and supersedes us
  j("/groups/brand/"+encodeURIComponent(brand)+"/flow").then(d=>{
    if(tok!==flowTok)return;         // superseded by a newer brand click while fetching -> drop
    if(!d||!d.factory||!d.points||!d.points.length)return;
    closePanel();
    const F=[d.factory.lon,d.factory.lat];
    const arcs=d.points.map(p=>arcCoords(F,[p.lon,p.lat]));
    map.addSource("flow",{type:"geojson",data:{type:"FeatureCollection",features:[]}});
    map.addSource("flowpts",{type:"geojson",data:{type:"FeatureCollection",features:[{type:"Feature",properties:{f:1},geometry:{type:"Point",coordinates:F}}].concat(d.points.map(p=>({type:"Feature",properties:{f:0},geometry:{type:"Point",coordinates:[p.lon,p.lat]}})))}});
    map.addLayer({id:"flow-glow",type:"line",source:"flow",layout:{"line-cap":"round","line-join":"round"},paint:{"line-color":"#39c0ff","line-width":5,"line-blur":6,"line-opacity":0.32}});
    map.addLayer({id:"flow-line",type:"line",source:"flow",layout:{"line-cap":"round","line-join":"round"},paint:{"line-color":"#cfe9ff","line-width":1.7,"line-opacity":0.85}});
    map.addLayer({id:"flow-pt",type:"circle",source:"flowpts",paint:{"circle-radius":["case",["==",["get","f"],1],8,5],"circle-color":["case",["==",["get","f"],1],"#ffd24a","#39c0ff"],"circle-blur":0.3,"circle-opacity":0,"circle-opacity-transition":{duration:700},"circle-stroke-color":"#eaf4ff","circle-stroke-width":1.4,"circle-stroke-opacity":0,"circle-stroke-opacity-transition":{duration:700}}});
    map.flyTo({center:F,zoom:4.2,duration:1500,curve:1.5,essential:true});
    flowTimer(()=>{const b=new maplibregl.LngLatBounds();b.extend(F);d.points.forEach(p=>b.extend([p.lon,p.lat]));try{map.fitBounds(b,{padding:70,duration:3000,maxZoom:5,essential:true});}catch(e){}try{map.setPaintProperty("flow-pt","circle-opacity",0.95);map.setPaintProperty("flow-pt","circle-stroke-opacity",0.95);}catch(e){}},1500,tok);
    let t0=null;flowRunning=true;
    function grow(now){
      if(tok!==flowTok||!flowRunning||!map.getSource("flow"))return;
      if(t0===null)t0=now;const t=Math.min(1,(now-t0)/1900),e=1-Math.pow(1-t,3);
      const feats=arcs.map(a=>({type:"Feature",geometry:{type:"LineString",coordinates:a.slice(0,Math.max(2,Math.round(a.length*e)))}}));
      try{map.getSource("flow").setData({type:"FeatureCollection",features:feats});}catch(e2){}
      if(t<1)requestAnimationFrame(grow);else flowDash(tok);
    }
    flowTimer(()=>requestAnimationFrame(grow),700,tok);
    flowTimer(()=>{flowRunning=false;["flow-glow","flow-line"].forEach(l=>{try{map.setPaintProperty(l,"line-opacity-transition",{duration:700});map.setPaintProperty(l,"line-opacity",0);}catch(e){}});try{map.setPaintProperty("flow-pt","circle-opacity",0);map.setPaintProperty("flow-pt","circle-stroke-opacity",0);}catch(e){}},8200,tok);
    flowTimer(()=>flowClear(),9400,tok);
  }).catch(()=>{});
}

const pbody=document.getElementById("pbody"),panel=document.getElementById("panel"),ptitle=document.getElementById("ptitle");
let panelOpener=null;
let GANON=[];
let openPanel=null;
// `/#crews` opens the crews panel on load. The landing page a scanned QR reaches tells riders
// to open Crews and its only button went to the map, where they had to find the pink dock
// button themselves -- one more tap and a hunt, immediately after being told where to go.
// There was no route to a panel anywhere in this file.
function openFromHash(){
  // Defensive about `location` and about the panel name. This runs from `map.on("load")`,
  // and tests/intro_harness.js executes this script under node with a stubbed map and no
  // `location` at all -- it went red on `ReferenceError: location is not defined`, which is
  // the same class of mistake as the one that emptied the crew card, caught this time
  // because that harness actually RUNS the page.
  //
  // A whitelist instead of `CSS.escape`, which is also absent outside a browser: a panel name
  // is a short identifier, so anything else is not one.
  const h=(typeof location!=="undefined"&&location.hash)||"";
  const want=h.replace(/^#/,"").toLowerCase();
  if(!want||!/^[a-z]{2,16}$/.test(want))return;
  const b=document.querySelector('.dock button[data-p="'+want+'"]');
  if(b)b.click();
}
// Which tab a section opens on. Always opening the first one meant every other board went
// unseen, so pick one at random - but only ONCE per browser session, so reopening a panel
// or coming back to it does not reshuffle under the reader. A fresh page load picks again.
// Storage blocked (private mode) falls back to the first tab, as before.
function initialTab(sec,n){
  if(n<=1)return 0;
  try{
    const k="eucstats_tab_"+sec, v=parseInt(sessionStorage.getItem(k),10);
    if(v>=0&&v<n)return v;
    const i=Math.floor(Math.random()*n);
    sessionStorage.setItem(k,i);
    return i;
  }catch(e){return 0;}
}
function RA(i){return i<3?('animation:rowin .5s both, shinebg 14s ease-in-out '+(1.1+i*0.55)+'s infinite'):('animation:rowin .5s both;animation-delay:'+(i*55)+'ms');}
function GSB(i){return i===0?' gold1':i===1?' silv':i===2?' brnz':'';}
function _tipEl(){return document.getElementById("tip");}
function showTip(html,x,y){const T=_tipEl();if(!T)return;T.innerHTML=html;T.classList.add("on");const r=T.getBoundingClientRect();let nx=x-r.width/2,ny=y-r.height-10;nx=Math.max(8,Math.min(innerWidth-r.width-8,nx));if(ny<8)ny=y+22;T.style.left=nx+"px";T.style.top=ny+"px";}
function hideTip(){const T=_tipEl();if(T)T.classList.remove("on");}
function setCap(icon,desc){const c=document.getElementById("tabcap");if(c)c.innerHTML=(icon||'')+"<span>"+(desc||'')+"</span>";}
const CANHOVER=matchMedia("(hover:hover)").matches;
function bindTips(root,hoverOnly){(root||document).querySelectorAll("[data-tip]").forEach(el=>{const show=()=>{const b=el.getBoundingClientRect();showTip(el.dataset.tip,b.left+b.width/2,b.top);};if(CANHOVER){el.onmouseenter=show;el.onmouseleave=hideTip;}if(!hoverOnly)el.addEventListener("click",e=>{e.stopPropagation();const T=_tipEl();(T&&T.classList.contains("on"))?hideTip():show();});});}
document.addEventListener("click",hideTip);
function countUp(el,target,dur,dec){const t=+target||0;let from;
  if(el.dataset.cur!==undefined){from=+el.dataset.cur;}
  else{const digits=Math.max(1,Math.floor(Math.abs(t)).toString().length);const fl=Math.pow(10,digits-1);from=Math.max(fl,t*0.7);if(from>=t)from=Math.max(0,t-Math.max(1,t*0.3));}
  const delta=t-from;let s0=null;
  function step(now){if(s0===null)s0=now;let p=Math.min(1,(now-s0)/dur);p=1-Math.pow(1-p,3);const v=from+delta*p;el.textContent=dec?v.toFixed(dec):Math.round(v).toLocaleString();if(p<1)requestAnimationFrame(step);else{el.textContent=dec?t.toFixed(dec):Math.round(t).toLocaleString();el.dataset.cur=""+t;}}
  requestAnimationFrame(step);}
const DOCK=["riders","crews","countries","wheels","brands","records","tech"];
// A Clarity event, by name only: never a slug, a rider or anything typed. A no-op where the
// Clarity tag is not on the page (local, dev, tests), so it costs nothing there.
function ctag(n){try{if(typeof window.clarity==="function")window.clarity("event",n);}catch(e){}}
window.ctag=ctag;
// Bumped by every panel switch and every board asked for. A fetch that finds it moved on
// was asked for by a tab or a section the reader has already left, and paints nothing.
let NAVSEQ=0;
// Keyboard access for a row that does something when pressed, the way crews.js pressable()
// does it: a click handler on a div is a control Tab never reaches and Enter never fires.
function pressOn(el,fn){el.tabIndex=0;el.setAttribute("role","button");el.onclick=fn;
  el.onkeydown=e=>{if(e.key!=="Enter"&&e.key!==" "&&e.key!=="Spacebar")return;e.preventDefault();fn.call(el,e);};}
function setPanel(name,title,html){
  NAVSEQ++;
  const prev=openPanel;
  // territory rectangles are this mode's alone — switching away puts the heatmap back
  if(name!=="crews"&&window.EUCCrews)window.EUCCrews.hide();
  // The settings popover is anchored over the panel, so a panel switch has to take it with
  // it. Escape, an outside tap and the gear itself all closed it already; this was the one
  // way out that left it sitting over the content that replaced what it was opened on.
  { const _c=document.getElementById("cfg"); if(_c) _c.classList.remove("open"); }
  openPanel=name;ptitle.textContent=title;pbody.innerHTML=html;panel.dataset.sec=name;panel.classList.add("open");
  // Remember who opened it, so closing can hand focus back rather than dropping it on BODY.
  panelOpener=document.activeElement&&document.activeElement.closest?
    document.activeElement.closest(".dock button"):null;
  // A MOUSE click does not reliably leave focus on the button it pressed, so opening with the
  // mouse and then pressing Escape dropped focus on BODY and started the keyboard again at
  // the top of the document. The keyboard path was right, which is why this lasted -- the fix
  // that added focus return was tested with the keyboard. The panel knows its own name and
  // the dock button carries it, so there is always a correct answer here.
  panelOpener=panelOpener||document.querySelector('.dock button[data-p="'+name+'"]');
  // And move focus INTO the panel. `#panel` is before `.dock` in the document, so a keyboard
  // user who pressed Enter on the dock button was left outside it with forward Tab walking
  // away: 39 stops to get inside what they had just opened.
  ptitle.setAttribute("tabindex","-1");
  // On the next frame, not now: `open` has only just been added and the sheet animates in
  // from `visibility:hidden`, and focusing a hidden element is silently ignored -- measured
  // `focusInPanel: false` with the call made inline here.
  requestAnimationFrame(()=>{try{ptitle.focus({preventScroll:true});}catch(e){}});
  if(prev!==name)ctag("panel_"+name);   // a Clarity event per panel a reader opens, not per refresh
  if(prev!==name){   // animate on open/switch only — NOT on in-place refresh (prev===name)
    let anim="panUp";
    if(prev!==null){const oi=DOCK.indexOf(prev),ni=DOCK.indexOf(name);anim=(ni>oi)?"panRight":"panLeft";}
    panel.style.animation="none";void panel.offsetWidth;
    panel.style.animation=anim+" .4s cubic-bezier(.2,.8,.2,1)";
  }
  // `aria-expanded` wherever `.on` goes. The button carried its state for sighted readers
  // and nothing for anybody else.
  document.querySelectorAll(".dock button").forEach(b=>{
    const mine=b.dataset.p===name;
    b.classList.toggle("on",mine);
    b.setAttribute("aria-expanded",mine?"true":"false");
  });
}
function closePanel(){
  if(openPanel===null&&!panel.classList.contains("open"))return;
  // Back to the control that opened it. Without this, closing drops focus on BODY and the
  // keyboard starts again from the top of the document.
  const back=panelOpener;panelOpener=null;
  // the panel closes but the territory stays: you have to close it to look at the map, and a
  // mode that erases itself the moment you try to see it is not a mode. The pairing poll
  // does stop though, since nobody is looking at the code any more.
  if(window.EUCCrews&&window.EUCCrews.panelClosed)window.EUCCrews.panelClosed();
  openPanel=null;
  document.querySelectorAll(".dock button").forEach(b=>{
    b.classList.remove("on");
    b.setAttribute("aria-expanded","false");
  });
  panel.style.animation="none";void panel.offsetWidth;
  panel.style.animation="panDown .28s ease both";
  setTimeout(()=>{panel.classList.remove("open");panel.style.animation="";},280);
  if(back&&back.focus){try{back.focus({preventScroll:true});}catch(e){}}
}
document.getElementById("pclose").onclick=closePanel;
// Escape closes it. A reader who cannot see the X in the corner had no way out but Tab, and
// the panel is the only sheet on the site.
document.addEventListener("keydown",e=>{
  if(e.key!=="Escape")return;
  // A confirm prompt inside the panel owns Escape first; crews cancels its own.
  if(document.querySelector(".crewask"))return;
  if(panel.classList.contains("open")){e.preventDefault();closePanel();}
});
function refreshPanel(){const p=openPanel;if(p)HANDLERS[p]();}   // reload in place, no re-animate
document.getElementById("prefresh").onclick=()=>{const b=document.getElementById("prefresh");b.classList.add("spin");refreshPanel();setTimeout(()=>b.classList.remove("spin"),650);};
// admin-only "eye": flip between the dimmed preview and exactly what a normal visitor sees
(function(){const pk=document.getElementById("ppeek");if(!pk)return;
  if(!ADMIN){pk.style.display="none";return;}
  pk.style.display="";
  pk.onclick=()=>{ASPUBLIC=!ASPUBLIC;pk.classList.toggle("on",ASPUBLIC);
    pk.title=ASPUBLIC?"Showing the public view. Click to reveal hidden.":"Preview as a normal visitor";
    applyDock();const p=openPanel;if(p){openPanel=null;HANDLERS[p]();}};})();

const MEDAL='<svg viewBox="0 0 24 24" fill="currentColor"><path d="M18 2H6v2H3v3a4 4 0 0 0 4 4 5 5 0 0 0 4 3.9V18H8v3h8v-3h-3v-3.1A5 5 0 0 0 17 11a4 4 0 0 0 4-4V4h-3V2Zm0 4h1v1a2 2 0 0 1-1 1.7V6ZM5 7V6h1v2.7A2 2 0 0 1 5 7Z"/></svg>';
const WHEELIC='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="12" cy="12" r="9.2"/><circle cx="12" cy="12" r="5.3"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/><path d="M12 2.8v3.3M12 17.9v3.3M2.8 12h3.3M17.9 12h3.3M5.3 5.3l2.3 2.3M16.4 16.4l2.3 2.3M18.7 5.3l-2.3 2.3M7.6 16.4l-2.3 2.3" stroke-linecap="round"/></svg>';
const BRANDIC='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M3 11V4h7l10.5 10.5L14 21 3 11Z"/><circle cx="7.3" cy="7.8" r="1.5" fill="currentColor" stroke="none"/></svg>';
const BRANDSLUG=n=>(""+n).toLowerCase().replace(/[^a-z0-9]+/g,"");
function brandLogo(name){const mono=(name||"?").replace(/[^A-Za-z0-9]/g,"").slice(0,2).toUpperCase();
  return `<span class="blogo"><span class="bmono">${mono}</span><img alt="" src="/static/brands/${BRANDSLUG(name)}.png" onerror="this.remove()"></span>`;}
function podList(rows,cfg){
  if(!rows||!rows.length) return '<div class="empty">'+t("empty.nodata")+'</div>';
  const o=[1,0,2],rkn=[t("pod.1"),t("pod.2"),t("pod.3")],cls=["gold1","silv","brnz"],top=rows.slice(0,3),fl=e=>anonView(e)?GLOBE():(cfg.flag?cc(cfg.flag(e)):'');
  const pod=`<div class="podium">`+o.filter(i=>top[i]).map(i=>{const e=top[i];return `<div class="pod p${i+1} ${cls[i]}" data-i="${i}" style="animation:rowin .55s both;animation-delay:${i*90}ms"><div class="rkn">${rkn[i]}</div>${cfg.av?av(e.id,e.has_avatar,e):(cfg.iconFn?`<div class="podic">${cfg.iconFn(e)}</div>`:(cfg.icon?`<div class="podic">${cfg.icon}</div>`:''))}<div class="pname">${fl(e)} ${cfg.label(e)}</div><div class="km">${cfg.val(e)}</div>${cfg.sub?`<div class="psub">${cfg.sub(e)}</div>`:''}</div>`;}).join("")+`</div>`;
  const rest=rows.slice(3);let list='';
  if(rest.length) list=`<table><tbody>`+rest.map((e,i)=>`<tr class="${cfg.click?'sel':''}" data-i="${i+3}" style="animation:rowin .5s both;animation-delay:${i*45}ms"><td class=rk>${i+4}</td><td><span class="celln">${cfg.av?av(e.id,e.has_avatar,e):''}${fl(e)}<span>${cfg.label(e)}</span></span></td><td class=val>${cfg.val(e)}</td>${cfg.sub?`<td class="val sub">${cfg.sub(e)}</td>`:''}</tr>`).join("")+`</tbody></table>`;
  return pod+list;
}
function showRiders(){
  const isH=b=>HIDE.boards.includes(b.k);
  const vis=isAdminView()?BOARDS:BOARDS.filter(b=>!isH(b));
  const sel=initialTab("riders",vis.length);
  setPanel("riders",t("title.riders"),`<div class="tabs${rowsCls(vis.length)}">${vis.map((b,i)=>`<button class="tab${i===sel?' on':''}${isH(b)?' peek':''}" data-b="${b.k}" data-tip="${(bd(b)||'').replace(/"/g,'&quot;')}">${IC[b.k]||IC[b.ic]||''}<span>${bt(b)}</span></button>`).join("")}</div><div class="tabcap" id="tabcap"></div><div id="lb"></div>`);
  pbody.querySelectorAll(".tab").forEach(t=>t.onclick=()=>{pbody.querySelectorAll(".tab").forEach(x=>x.classList.remove("on"));t.classList.add("on");loadBoard(t.dataset.b);});
  bindTips(pbody,true);if(vis[sel])loadBoard(vis[sel].k);
}
async function loadBoard(k){
  const my=++NAVSEQ;
  const b=BOARDS.find(x=>x.k===k),rows=(await j(`/leaderboards/${k}?limit=30`)).entries,cont=document.getElementById("lb");
  if(!cont||my!==NAVSEQ)return;
  if(b){var ci=IC[b.k]||IC[b.ic]||'';setCap(b.tone?'<span style="color:'+b.tone+'">'+ci+'</span>':ci,bd(b));}
  cont.innerHTML=podList(rows,{av:true,flag:e=>anonView(e)?null:e.flag,label:e=>anonView(e)?anonName(e):escH(e.name||'rider'),val:e=>bval(b,e[b.c]),click:true});
  cont.querySelectorAll("[data-i]").forEach(el=>pressOn(el,()=>flyToRider(rows[+el.dataset.i])));
  fitTop3(rows,e=>[e.lon,e.lat]);
}
const GBOARDS=[
 {k:"dist",key:"total_km",conv:"dist",ic:IC.mileage},
 {k:"speed",key:"top_speed",conv:"spd",ic:IC.speed},
 {k:"accel",key:"accel_s",u:" s",asc:true,ic:IC.accel},
 {k:"gforce",key:"max_gforce",u:" g",ic:IC.gforce},
 {k:"power",key:"sustained_w",u:" W",ic:IC.power},
 {k:"current",key:"sustained_a",u:" A",ic:IC.current},
 {k:"voltage",key:"peak_voltage",u:" V",ic:IC.voltage},
 {k:"riders",key:"riders",u:"",ic:GIC_PPL},
 {k:"trips",key:"trips",u:"",ic:GIC_TRIP},
 {k:"ascent",key:"ascent_m",u:" m",ic:IC.ascent},
 {k:"range",key:"range_km",conv:"dist",ic:IC.range},
 {k:"eff",key:"wh_per_km",u:" Wh/km",asc:true,ic:IC.efficiency},
 {k:"climb",key:"climb_m",conv:"alt",ic:IC.peak},
 {k:"alt",key:"max_alt",conv:"alt",ic:IC.altking},
 {k:"temp",key:"max_temp",conv:"temp",ic:IC.rocket},
 {k:"cutout",key:"cutout_rate",ic:IC.cutouts}];
// group-board i18n keys: names reuse the rider trophies where they match; descs are the short "g.*" set
const GNK={dist:"b.mileage.n",speed:"b.speed.n",accel:"b.accel.n",gforce:"b.gforce.n",power:"b.power.n",current:"b.current.n",voltage:"b.voltage.n",riders:"g.riders",trips:"g.rides",ascent:"b.ascent.n",range:"b.range.n",eff:"b.efficiency.n",climb:"b.peak.n",alt:"b.althigh.n",temp:"b.temphigh.n",cutout:"b.cutout.n"};
GBOARDS.forEach(b=>{b.nk=GNK[b.k]||("b."+b.k+".n");b.dk="g."+b.k+".d";});
let GROWS=null;
function gval(b,e){const v=e[b.key];if(v==null)return "·";if(b.k==="cutout")return r1(mph()?v*1.609:v)+" /1000"+(mph()?"mi":"km");if(b.conv==="dist")return dnum(v)+" "+dunit();if(b.conv==="spd")return snum(v)+" "+sunit();if(b.conv==="alt")return anum(v)+" "+aunit();if(b.conv==="temp")return tnum(v)+tunit();if(b.conv==="trate")return trnum(v)+trunit();return r2(v)+(b.u||"");}
function renderGroup(b,cfg){
  const cont=document.getElementById("lb");if(!cont||!GROWS)return;
  setCap(b.ic||'',bd(b));
  // The detached speeds belong to this one board: their countries cannot be named, so
  // they carry no distance, climb or rider stats to show anywhere else.
  const src=(b.key==="top_speed"&&GANON.length)?GROWS.concat(GANON):GROWS;
  const rows=src.filter(e=>e[b.key]!=null).slice().sort((x,y)=>b.asc?((x[b.key]||1e9)-(y[b.key]||1e9)):((y[b.key]||0)-(x[b.key]||0)));
  cont.innerHTML=podList(rows,Object.assign({label:e=>escH(e.name||e.country),val:e=>gval(b,e),sub:e=>ridersN(e.riders)},cfg));
  if(cfg.click){cont.querySelectorAll("[data-i]").forEach(el=>pressOn(el,()=>flyToCountry(rows[+el.dataset.i])));
    fitTop3(rows,e=>{const c=CENTROIDS[(e.country||"").toUpperCase()];return c?[c[0],c[1]]:null;});}
  if(cfg.flow) cont.querySelectorAll("[data-i]").forEach(el=>pressOn(el,()=>brandFlow(rows[+el.dataset.i].name)));
}
async function showGroupPanel(kind,name,title,cfg){
  const my=++NAVSEQ;
  const _g=await j("/groups/"+kind);
  if(my!==NAVSEQ)return;
  GROWS=_g.entries; GANON=_g.anon_speed||[];   // real speeds with no country attached
  const hid=(HIDE.groups&&HIDE.groups[name])||[];   // each section keeps its own hidden tabs
  const isH=b=>hid.includes(b.k);
  const gord=orderBy(GBOARDS,ORDER[{countries:"gcountries",wheels:"gwheels",brands:"gbrands"}[name]],b=>b.k);
  const vis=isAdminView()?gord:gord.filter(b=>!isH(b));
  const sel=initialTab(name,vis.length);
  setPanel(name,title,`<div class="tabs${rowsCls(vis.length)}">${vis.map((b,i)=>`<button class="tab${i===sel?' on':''}${isH(b)?' peek':''}" data-b="${i}" data-tip="${(bd(b)||'').replace(/"/g,'&quot;')}">${b.ic||''}<span>${bt(b)}</span></button>`).join("")}</div><div class="tabcap" id="tabcap"></div><div id="lb"></div>`);
  pbody.querySelectorAll(".tab").forEach(t=>t.onclick=()=>{pbody.querySelectorAll(".tab").forEach(x=>x.classList.remove("on"));t.classList.add("on");renderGroup(vis[+t.dataset.b],cfg);});
  bindTips(pbody,true);if(vis[sel])renderGroup(vis[sel],cfg);
}
function showCountries(){showGroupPanel("country","countries",t("title.countries"),{flag:e=>e.anon?null:e.country,label:e=>escH(e.anon?e.name:(cname(e.country)||e.country)),click:true});}
// "1 riders" was on every country and wheel with one rider. The singular, and the 2-to-4
// form the Slavic languages need, come from the same rule the Crews panel counts with;
// before that script has loaded, one and many is as much as can be said.
function ridersN(n){const C=window.EUCCrews,k=C&&C.pluralKey?C.pluralKey("u.rider1","u.riders.few","u.riders",n):(n===1?"u.rider1":"u.riders");return t(k,{n:n});}
function showWheels(){showGroupPanel("wheel","wheels",t("title.wheels"),{icon:WHEELIC,label:e=>escH(e.name),sub:e=>(e.brand?escH(e.brand)+" · ":"")+ridersN(e.riders||0)});}
function showBrands(){showGroupPanel("brand","brands",t("title.brands"),{iconFn:e=>brandLogo(e.name),flow:true});}
async function showRecords(){
  const my=++NAVSEQ,_r=await j("/records");
  if(my!==NAVSEQ)return;
  const recs=orderBy(_r.filter(r=>r.value!=null&&(isAdminView()||!HIDE.records.includes(r.key))),ORDER.records,r=>r.key);
  setPanel("records",t("title.records"),`<div class="recs">${recs.map((r,i)=>`<div class="rec sel${HIDE.records.includes(r.key)?' peek':''}" data-i="${i}" style="animation:rowin .5s both;animation-delay:${i*60}ms"><div class="recmed">${MEDAL}</div><div class="recmain"><div class="reclbl">${t("rec."+r.key)}</div><div class="recrider">${anonView(r.rider)?GLOBE():cc(r.rider.flag)}${av(r.rider.id,r.rider.has_avatar,r.rider)}<span>${anonView(r.rider)?anonName(r.rider):escH(r.rider.name||'rider')}</span></div></div><div class="recval">${recval(r.key,r.value)}</div></div>`).join("")||'<div class="empty">'+t("empty.norecords")+'</div>'}</div>`);
  pbody.querySelectorAll(".rec.sel").forEach(el=>pressOn(el,()=>flyToRider(recs[+el.dataset.i].rider)));
}
async function showTech(){
  const d=await j("/stats/versions");
  const fn=e=>`${cc(e.country)} ${cname(e.country)}`;
  const rl=e=>`<span class="celln">${av(e.id,e.has_avatar,e)}${anonView(e)?GLOBE():cc(e.flag)}<span>${anonView(e)?anonName(e):escH(e.name||'rider')}</span></span>`;
  const sec=(key,t,h)=>{var hid=HIDE.app.includes(key);if(hid&&!isAdminView())return "";return `<div class="vsec${hid?' peek':''}"><div class="vtitle">${t}</div>${h}</div>`;};
  const tbl=(arr,lab,val)=>`<table>${(arr||[]).slice(0,8).map((e,i)=>`<tr><td class=rk>${i+1}</td><td>${lab(e)}</td><td class=val>${val(e)}</td></tr>`).join("")||'<tr><td class=mut>'+t("empty.nodata")+'</td></tr>'}</table>`;
  const bars=(arr,lab)=>{const a=(arr||[]).slice(0,8),tot=a.reduce((s,e)=>s+(e.riders||0),0)||1;return a.length?`<div class=blist>${a.map((e,i)=>{const pct=Math.round(100*(e.riders||0)/tot);return `<div class=brow><span class=bfill style="width:${pct}%"></span><span class=brk>${i+1}</span><span class=blab>${lab(e)}</span><span class=bpct>${pct}%</span></div>`;}).join("")}</div>`:'<p class=mut>'+t("empty.nodata")+'</p>';};
  const body=sec("adoption","📊 "+t("tech.adoption"),d.latest?`<p class=mut style="margin:2px 0 0">${t("tech.adoptionPct",{pct:d.latest_pct,ver:d.latest})}</p>`:'<p class=mut>'+t("empty.nodata")+'</p>')+
    sec("adopters","🚀 "+t("tech.adopters"),tbl(d.adopters,rl,e=>"v"+(e.ver||"?")))+
    sec("laggards","🐢 "+t("tech.laggards"),tbl(d.laggards,rl,e=>"v"+(e.ver||"?")))+
    sec("appvers","📱 "+t("tech.appvers"),bars(d.appvers,e=>"v"+e.version))+
    sec("osvers","🤖 "+t("tech.osvers"),bars(d.osvers,e=>e.version))+
    sec("countries","🌍 "+t("tech.countries"),bars(d.countries,e=>`${cc(e.country)} ${cname(e.country)||e.country} · v${e.version||"?"}`));
  setPanel("tech",t("title.tech"),body||'<div class="empty">'+t("empty.noapp")+'</div>');
}
// Crews lives in /static/crews.js: it is a static file, so the browser caches it and nginx can
// serve it without the application being involved. The page hands it the map and setPanel.
function showCrews(){ if(window.EUCCrews) window.EUCCrews.show(); }
(function(){ // with the mode switched off the button is removed, not disabled
  const on=window.__CREWCFG__&&window.__CREWCFG__.enabled;
  if(!on){const b=document.querySelector('.dock button[data-p=crews]');if(b)b.remove();}
})();
const HANDLERS={riders:showRiders,crews:showCrews,countries:showCountries,wheels:showWheels,brands:showBrands,records:showRecords,tech:showTech};
document.querySelectorAll(".dock button").forEach(b=>b.onclick=()=>{if(openPanel===b.dataset.p)closePanel();else HANDLERS[b.dataset.p]();});
function applyDock(){const SEC=HIDE.sec||{};
  document.querySelectorAll('.dock button[data-p]').forEach(b=>{var hid=SEC[b.dataset.p];
    if(hid&&isAdminView()){b.classList.add('peek');b.style.display='';}
    else if(hid){b.classList.remove('peek');b.style.display='none';}
    else{b.classList.remove('peek');b.style.display='';}});}
applyDock();

function reveal(el,d){ if(el) setTimeout(()=>el.classList.add("show"),d); }
/* A link that names a panel already skipped the VIDEO. It did not skip this, which is the
   part that was actually in the way: the chrome fades in over four and a half seconds while
   the crew panel opens as soon as crews.js is ready, so a rider arriving from a crew QR
   watched their crew appear first and the site assemble itself around it afterwards. The
   video was never the problem on that path; the choreography was. */
function runIntro(fast){
  const D=fast?0:1;
  reveal(document.querySelector(".topbar"),1100*D);
  setTimeout(()=>animateChips(!fast),fast?60:1450);   // slow count-up once the topbar is fading in (so it's visible)
  reveal(document.querySelector(".dock"),2300*D);
  document.querySelectorAll(".dock button").forEach((b,i)=>reveal(b,fast?0:2700+i*320));
  reveal(document.querySelector(".rfoot"),4100*D);
  reveal(document.querySelector("#gear"),4450*D);
}

function renderHeader(){renderChips();renderChampions();}
function renderChips(){
  const chips=[[t("chip.riders"),S.riders,0,"riders"],[t("chip.trips"),S.trips,0,"trips"],/* Whole kilometres. A tenth of a km on a site-wide odometer reading 12428.0 is six
     significant figures of which the last is noise, and it is the only chip of the four
     carrying a decimal. */
  [t("chip.total",{unit:dunit()}),Math.round(mph()?S.total_km*MI:S.total_km),0,"total"],[t("chip.countries"),S.countries,0,"countries"]];
  /* Each chip opens the panel it is already a summary of. Erwin: "if user click Riders we
     can open riders panel details, same with countries, and total km could open Records --
     just to add more functionality for free". It is free in the literal sense: every one of
     these panels already has a dock button and a handler, so this is a second door onto
     screens that exist.

     Trips goes to Records with Total km. Four chips and three answers would have left one
     that looks identical to its neighbours and does nothing when pressed, which is worse
     than two doors onto one room.

     A chip for a section the admin has hidden stays a <span>: `applyDock` takes that button
     out of the dock, and a chip that opens a panel with no way back to it is a trapdoor. */
  const CHIPGO={riders:"riders",trips:"records",total:"records",countries:"countries"};
  const SEC=(HIDE&&HIDE.sec)||{};
  document.getElementById("chips").innerHTML=chips.map(([l,v,dec,k])=>{
    const go=CHIPGO[k], live=go&&HANDLERS[go]&&(!SEC[go]||isAdminView());
    const inner=`<b data-cv="${v}" data-dec="${dec}" data-k="${k}">0</b> ${l}`;
    if(!live) return `<span class="chip">${inner}</span>`;
    const nm=t("dock."+go);
    return `<button type="button" class="chip" data-p="${go}" title="${nm}" aria-label="${nm}">${inner}</button>`;
  }).join("");
  document.querySelectorAll("#chips button[data-p]").forEach(b=>b.onclick=()=>{
    if(openPanel===b.dataset.p)closePanel();else HANDLERS[b.dataset.p]();});
}
function animateChips(slow){const durs=slow?[2700,3500,3000,3900]:[850,1250,1050,1450];document.querySelectorAll("#chips b[data-cv]").forEach((b,i)=>countUp(b,+b.dataset.cv,durs[i%4],+b.dataset.dec));}
const GLITCHSEL=".clab,.cline b,.dock .lbl,.chip b,.cscore,.tab span,.rk,.recval,.reclbl";
function randomGlitch(){const _C=window.__CFG__||{};const _gi=_C.glitch_intensity||2;const _gb=(_C.glitch_secs||4)*1000;const els=[].slice.call(document.querySelectorAll(GLITCHSEL)).filter(e=>e.offsetParent!==null);if(els.length){const n=1+((Math.random()*_gi)|0);for(let k=0;k<n;k++){const el=els[(Math.random()*els.length)|0];el.classList.remove("rgbglitch");void el.offsetWidth;el.classList.add("rgbglitch");setTimeout(()=>el.classList.remove("rgbglitch"),650);}}setTimeout(randomGlitch,_gb*0.6+Math.random()*_gb*0.8);}
if(!(window.__CFG__&&window.__CFG__.glitch_enabled===false))setTimeout(randomGlitch,2800);
async function pollStats(){
  try{const ns=await j("/stats/summary"),nc=await j("/champions");S=ns;WC=nc;
    try{CC=await j("/crews/champions");}catch(_){}
    const map={riders:ns.riders,trips:ns.trips,total:mph()?r1(ns.total_km*MI):r1(ns.total_km),countries:ns.countries};
    document.querySelectorAll("#chips b[data-k]").forEach(b=>{const tgt=map[b.dataset.k];if(""+tgt!==b.dataset.cv){b.dataset.cv=""+tgt;countUp(b,tgt,1000,+b.dataset.dec);}});
    renderChampions();
  }catch(e){}
}
function renderChampions(){
  const ch=document.getElementById("champ");
  const C=WC||{};
  if(!(C.day||C.week||C.month)){ch.style.display="none";return;}
  ch.style.display="block";ch.style.cursor="default";ch.onclick=null;
  const line=(lab,c)=>c?`<div class="cline" data-sid="${c.id}"><span class="clab">${lab}</span>${cc(c.flag)}<b>${escH(c.name||'rider')}</b><span class="cscore">${t("champ.pts",{n:Math.round(c.score)})}</span></div>`:`<div class="cline"><span class="clab">${lab}</span><span class="mut">${t("champ.norides")}</span></div>`;
  const tip=((C.formula?`<b>${C.formula}</b><br>`:"")+t("champ.tip")).replace(/"/g,"&quot;");
  // Two decks in one slot when crews are on: riders, then crews, swapping on a timer.
  //
  // The crews card is deliberately a different animal -- its own title, and the crew's own
  // colour and pattern where the rider card shows a flag -- because a reader glancing up has
  // to know which leaderboard they are looking at without reading it. Erwin: "maybe the crews
  // should look different".
  //
  // What it is NOT different about any more is the unit. It used to print squares held beside
  // a Day/Week/Month row that had been chosen on kilometres ridden, while the board one panel
  // away ranked the same crews on points: three quantities, one subject. Erwin: "there is a
  // mismatch now, crew domination shows squares and who owns the streets shows pts". It is
  // the first three rows of that board now, in its order and its unit, so the two screens
  // cannot disagree. `pod.1/2/3` are the same rank words the podium uses.
  const RKW=[t("pod.1"),t("pod.2"),t("pod.3")];
  const crewLine=(lab,c)=>`<div class="cline" data-crew="${escH(c.slug)}"><span class="clab">${lab}</span><img class="cemb" alt="" src="/api/v1/crews/${encodeURIComponent(c.slug)}/emblem"/><b>${escH(c.name)}</b><span class="cscore">${t("crew.board.pts",{n:(c.score||0).toFixed(1)})}</span></div>`;
  const crewTop=(CC&&CC.top)||[];
  const haveCrews=crewTop.length>0;
  // The crews deck is ranked on the standing, not on the rider formula, so it cannot borrow
  // the riders tip -- it was explaining a score this card does not show.
  const tipCrews=t("champ.tip.crews").replace(/"/g,"&quot;");
  const decks=[{cls:"",label:t("champ.title"),mark:FLAG,tip:tip,
                rows:line(t("champ.day"),C.day)+line(t("champ.week"),C.week)+line(t("champ.month"),C.month)}];
  if(haveCrews)decks.push({cls:" crews",label:t("champ.crews"),mark:CREWMARK,tip:tipCrews,
                rows:crewTop.map((c,i)=>crewLine(RKW[i]||("#"+(i+1)),c)).join("")});
  // Crews first when the visitor was sent here by a crew link, which is the one case where we
  // know what they came for. Erwin asked for this explicitly.
  const crewFirst=haveCrews&&(/^#?crews$/i.test(location.hash||"")||/[?&]crew=/.test(location.search||""));
  if(crewFirst)decks.reverse();
  // Which deck is showing outlives this render. `renderChampions` runs again on every poll,
  // and on a language or a unit change, and the deck used to be a fresh `0` each time -- so
  // the poll put the reader back on the default card, instantly and at a moment of its own
  // choosing. Erwin: "when I switch to the crews info thingy in the top left, sometimes it
  // justs switch back by itself". Remembered by the deck's own class and not by its index,
  // because `crewFirst` reverses the pair and the crews deck comes and goes with the data.
  let deck=Math.max(0,decks.findIndex(d=>d.cls===ch._pick));
  const paint=()=>{const d=decks[deck];
    ch.className="champ"+d.cls;
    const q=x=>String(x).replace(/"/g,"&quot;");
    const mark=decks.length<2?d.mark
      :`<div class="cswitch">`+decks.map((x,i)=>
          `<button class="cswap${i===deck?" on":""}" data-go="${i}"`
          +` aria-current="${i===deck}" title="${q(x.label)}" aria-label="${q(x.label)}">`
          +`${x.mark}</button>`).join("")+`</div>`;
    ch.innerHTML=`<div class="chead">${mark}<span>${d.label}</span><button class="cinfo" data-tip="${d.tip}">&#9432;</button><button class="ccol" title="${t("champ.toggle")}">${CHEV}</button></div><div class="crows">${d.rows}</div>`;
    fitClab();wire();};
  // "Day / Week / Month" sat in a 42px column, which is the English. "Semana" is 52px and
  // "Settimana" 70, and the label ran into the name beside it in ten languages. The column
  // is as wide as the longest of the three words now. Zero widths are skipped (the card is
  // collapsed, or not laid out yet) and it runs again when the fonts land, because Orbitron
  // is wider than the fallback this would otherwise have measured.
  const fitClab=()=>{const ls=ch.querySelectorAll(".clab");let m=0;
    ls.forEach(l=>{l.style.width="max-content";l.style.minWidth="0";m=Math.max(m,l.getBoundingClientRect().width);l.style.width=l.style.minWidth="";});
    if(m>0)ch.style.setProperty("--clab",Math.max(42,Math.ceil(m))+"px");};
  if(document.fonts&&document.fonts.ready)document.fonts.ready.then(fitClab);
  // The tear. Content is swapped at the midpoint, where the card is clipped to a single line
  // and nothing in it is legible, so the change itself is never seen happening.
  const swapTo=(i)=>{
    const back=i<deck;
    deck=i;ch._pick=decks[i].cls;             // the automatic swap moves it too, so a poll
                                              // lands on the deck that is actually showing
    const reduced=window.matchMedia&&window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if(reduced){paint();return;}
    // The direction is the one you pressed: choosing the deck on the right sends this one out
    // to the left and brings that one in from the right. One property reverses both halves.
    ch.style.setProperty("--sl",(back?22:-22)+"px");
    ch.classList.remove("glin");ch.classList.add("glout");
    setTimeout(()=>{
      paint();                                  // repaint clears the class with the innerHTML
      ch.classList.remove("glout");ch.classList.add("glin");
      setTimeout(()=>ch.classList.remove("glin"),280);
    },200);
  };
  const wire=()=>{
  // Pressing it restarts the clock too, so asking for a deck does not leave you two seconds
  // from being moved off the one you just asked for.
  ch.querySelectorAll(".cswap").forEach(b=>{b.onclick=e=>{
    e.stopPropagation();
    const i=+b.dataset.go;
    if(i!==deck)swapTo(i);
    if(decks.length>1&&ch._restart)ch._restart();
  };});
  // Pressing a ROW holds the deck too, for the same reason pressing a dot does: acting on a
  // name and then being moved off it nine seconds later, while you are still looking at what
  // the map just did, reads as the card changing its mind. `_restart` is the same 30s grace
  // the switch takes.
  const held=()=>{if(decks.length>1&&ch._restart)ch._restart();};
  ch.querySelectorAll(".cline[data-sid]").forEach(el=>{el.style.cursor="pointer";pressOn(el,()=>{const c=[C.day,C.week,C.month].find(x=>x&&x.id===el.dataset.sid);if(c)flyToRider(c);held();});});
  // A crew row opens that crew, the way a rider row flies to that rider.
  ch.querySelectorAll(".cline[data-crew]").forEach(el=>{el.style.cursor="pointer";pressOn(el,(e)=>{
    e.stopPropagation();
    if(window.EUCCrews&&window.EUCCrews.openCrew)window.EUCCrews.openCrew(el.dataset.crew);
    held();
  });});
  const tb=document.querySelector(".topbar");
  const setC=(v)=>{if(tb)tb.classList.toggle("collapsed",v);if(ch)ch.style.cursor=(tb&&tb.classList.contains("tight"))?"default":"pointer";try{localStorage.setItem("eucstats_champ_collapsed",v?"1":"0");}catch(_){}};
  const col=ch.querySelector(".ccol");
  if(col)col.onclick=(e)=>{e.stopPropagation();setC(!(tb&&tb.classList.contains("collapsed")));};
  ch.onclick=()=>{if(tb&&tb.classList.contains("collapsed"))setC(false);};
  setC(localStorage.getItem("eucstats_champ_collapsed")==="1");
  bindTips(ch);
  };
  paint();
  // The swap. Paused while a finger or a pointer is on the card, so it never changes under
  // somebody reading it, and not started at all when there is only one deck.
  const stop=()=>{clearInterval(ch._rot);clearTimeout(ch._rotWait);ch._rot=null;ch._rotWait=null;};
  stop();ch._restart=null;ch._pause=null;ch._resume=null;
  if(decks.length>1){
    const tick=()=>swapTo((deck+1)%decks.length);
    const SWAP_MS=9000, AFTER_PRESS_MS=30000;
    // The grace a press buys, and whether a pointer is resting on the card, live on the
    // element for the same reason the deck does: this function runs again every poll, and
    // both of them used to be local to it. A render in the middle of a read threw the 30s
    // hold away and started the 9s pace again -- under the pointer, which is also how the
    // "paused while you are reading it" promise was lost. `_rot` and `_rotWait` are nulled
    // rather than merely cleared, so "is anything armed" is a question with an answer.
    //
    // `pointerleave` resumes from the grace rather than from the ordinary pace, which was the
    // earlier half of this: pressing a deck and taking your hand away called start() with no
    // delay and replaced the hold with a 9s interval. On a phone it was worse, because a tap
    // fires pointerenter and pointerleave around it, so the grace died as the finger lifted.
    const start=(delay)=>{
      stop();
      if(ch._hover)return;                    // a pointer is on the card: nothing is armed
      const run=()=>{stop();ch._rot=setInterval(tick,SWAP_MS);};
      if(delay>0){ch._rotWait=setTimeout(()=>{tick();run();},delay);return;}
      run();
    };
    const left=()=>Math.max(0,(ch._grace||0)-Date.now());
    ch._restart=()=>{ch._grace=Date.now()+AFTER_PRESS_MS;start(AFTER_PRESS_MS);};
    ch._pause=()=>{ch._hover=true;stop();};
    ch._resume=()=>{ch._hover=false;start(left());};
    // Bound once, for good. Every render added another pair of listeners, each closing over
    // its own render's timers, so one pointerleave eventually ran a dozen handlers racing for
    // the same `_rot`. The pair calls through the element, so it is always the live render.
    if(!ch._rotBound){
      ch._rotBound=true;
      ch.addEventListener("pointerenter",()=>{if(ch._pause)ch._pause();});
      ch.addEventListener("pointerleave",()=>{if(ch._resume)ch._resume();});
      // And if the browser takes the gesture away mid-touch, which is the one path that could
      // leave `_hover` set with no leave event behind it and the card held forever.
      ch.addEventListener("pointercancel",()=>{if(ch._resume)ch._resume();});
    }
    start(left());      // the ordinary pace on load, the rest of the grace after a render
  }
}
let CELLS=null;
function addHeat(){
  if(!CELLS||map.getSource("activity")) return;
  // buffer:512 + a low source maxzoom stop the heat from being clipped at tile seams when you pan.
  // A cell's glow can be far wider than a normal map tile, and MapLibre renders heatmaps per-tile —
  // so by default a cell only paints into its own tile (+128px) and its glow gets chopped at the
  // seam, and cells that scroll off-screen stop contributing entirely. Tiling the points coarsely
  // (few big tiles) with a full buffer makes each cell's glow bleed across the whole viewport, so
  // panning shows every blob it should and there are no straight-line cutoffs. tolerance:0 keeps
  // point positions exact.
  map.addSource("activity",{type:"geojson",buffer:512,maxzoom:9,tolerance:0,data:{type:"FeatureCollection",
    features:CELLS.map(c=>({type:"Feature",geometry:{type:"Point",coordinates:[c.lon,c.lat]},properties:{r:c.rider_count||0}}))}});
  // Heat radius grows EXPONENTIALLY with zoom — true web-mercator scaling (k=1):
  // pixels-per-metre double every zoom level, so the glow doubles too. A couple of cells
  // that look like dots when zoomed out blend into a broad warm area as you zoom in
  // (their on-screen gap and their glow grow at the same rate). Anchored to the admin
  // "Heat radius" at Zref=9 (≈ city/island zoom — the showcase): at that zoom the glow ≈ the
  // admin radius, then it scales geographically both ways. A small floor when zoomed out (RMIN)
  // keeps far views a tight dot, not a giant blob. RMAX is the street-zoom ceiling and is tied to
  // the VIEWPORT (≈0.8·width, hard ceiling 1400): big enough on a desktop to keep the coarse cell
  // grid flattened into one smooth blob as you zoom in (instead of the cell peaks poking through as
  // separate dots), but never wider than the screen — a radius larger than the viewport just paints
  // everything one flat colour (a wash). On a narrow/phone screen the cap is naturally smaller, so
  // it self-limits instead of washing. ["exponential",2] makes the interpolation follow 2^zoom.
  const Rb=HEAT.radius,Zref=9,k=HEAT.zoom_growth,RMIN=Math.max(10,Rb*0.15),RMAX=Math.min(Rb*24,Math.round(innerWidth*0.8),1400);
  const rAt=z=>Math.max(RMIN,Math.min(RMAX,Rb*Math.pow(2,(z-Zref)*k)));
  // z13 is an explicit stop so the (capped) curve hits its full value there instead of the sparse
  // [12,14] interpolation undershooting the street-zoom flattening radius.
  const rRadius=["interpolate",["exponential",2],["zoom"]].concat(
    [3,7,10,12,13,14,16,20].reduce((a,z)=>a.concat([z,Math.round(rAt(z))]),[]));
  map.addLayer({id:"heat",type:"heatmap",source:"activity",paint:{
    // BRIGHTNESS = a steady, always-visible floor that scales up with distinct riders.
    // A lone rider (r=1) reads as a clear cyan glow (~0.45); each doubling of riders steps
    // it toward white (~8+ riders). Quiet cells stay visibly fainter than busy ones but
    // never disappear. log2 so each doubling of riders is one even step.
    "heatmap-weight":["min",1,["+",HEAT.glow_floor,["*",0.20,["/",["ln",["max",1,["get","r"]]],["ln",2]]]]],
    // INTENSITY a touch stronger when zoomed OUT (sparse far cells read better) and settles
    // to the dialed value through the mid zooms. Above z12 it ramps up gently: at street zoom
    // the radius is held to a small cap (see RMAX) so the heat stays a localized glow instead of
    // a screen-wide wash — but a capped radius still spreads each cell's weight, so this small
    // intensity bump keeps the glow visible and merged rather than fading out. Stops at/below z12
    // are unchanged, so the dialed-in z8–12 look is preserved exactly.
    "heatmap-intensity":["interpolate",["linear"],["zoom"],3,1.45*HEAT.intensity,11,1.3*HEAT.intensity,
      12,1.3*HEAT.intensity,13,1.8*HEAT.intensity,15,2.0*HEAT.intensity,18,2.2*HEAT.intensity],
    "heatmap-radius":rRadius,
    "heatmap-opacity":0,
    "heatmap-color":["interpolate",["linear"],["heatmap-density"],
      0,"rgba(0,0,0,0)",0.1,"rgba(22,35,94,0.6)",0.3,"#2b6fd6",0.5,"#1fb6c9",0.7,"#3fe6a8",0.86,"#c8f7e6",1,"#ffffff"]}});
  map.setPaintProperty("heat","heatmap-opacity-transition",{duration:1500});
  requestAnimationFrame(()=>map.setPaintProperty("heat","heatmap-opacity",HEAT.opacity));   // softer, more organic
}
/* The one map layer a visitor can be surprised by.
   It switches itself on when the Crews panel opens and off when another panel takes over, and
   until now nothing on screen said so -- Erwin: "the crew ones is constantly toggled based on
   if the crew is selected or not, which gives the user the illusion of control". So the state
   gets a box. Ticking it paints the territory and dims the heatmap; unticking it gives the
   plain map back and leaves the panel exactly where it was, which is the half that was
   impossible before.
   Absent entirely when crews are off site-wide, and when crews.js has not finished loading --
   a checkbox whose handler does not exist yet is worse than no checkbox. */
function crewLayerRow(){
  if(!(window.__CREWCFG__&&window.__CREWCFG__.enabled))return"";
  if(!(window.EUCCrews&&window.EUCCrews.setOverlay))return"";
  const on=window.EUCCrews.overlayOn();
  return `<div class="crow"><span>${t("cfg.layers")}</span><label class="cck"><input type="checkbox" id="crewsqchk"${on?' checked':''}> ${t("cfg.crewsq")}</label></div>`;
}

/* Called by crews.js whenever it turns the overlay on or off by itself, so an open popover
   does not go on showing the state from before the panel opened. */
window.syncCrewLayerBox=function(on){
  const b=document.getElementById("crewsqchk");
  if(b)b.checked=!!on;
};

function setupCfg(){
  const gear=document.getElementById("gear"),cfg=document.getElementById("cfg");
  function render(){
    const _C=window.__CFG__||{};
    const adminOff=_C.intro_enabled===false;              // intro turned off site-wide by admin
    const on=!adminOff && localStorage.getItem("eucstats_intro_off")!=="1";   // this visitor's choice
    const maps=[["dark",t("map.dark")],["light",t("map.light")],["voyager",t("map.voyager")],["satellite",t("map.satellite")],["terrain",t("map.topo")]];
    const langs=Object.keys(LANGS).map(l=>`<option value="${l}" ${LANG===l?'selected':''}>${LANGS[l]}</option>`).join("");
    cfg.innerHTML=`<div class="crow"><span>${t("cfg.language")}</span><select id="langsel" class="csel">${langs}</select></div>`+
      `<div class="crow"><span>${t("cfg.distance")}</span><div class="seg"><button data-ud="0" class="${U().d?'':'on'}">km</button><button data-ud="1" class="${U().d?'on':''}">mi</button></div></div>`+
      `<div class="crow"><span>${t("cfg.temp")}</span><div class="seg"><button data-ut="0" class="${U().t?'':'on'}">°C</button><button data-ut="1" class="${U().t?'on':''}">°F</button></div></div>`+
      `<div class="crow"><span>${t("cfg.alt")}</span><div class="seg"><button data-ua="0" class="${U().a?'':'on'}">m</button><button data-ua="1" class="${U().a?'on':''}">ft</button></div></div>`+
      `<div class="crow"><span>${t("cfg.map")}</span><select id="mapsel" class="csel">${maps.map(([v,l])=>`<option value="${v}" ${MAPSTYLE===v?'selected':''}>${l}</option>`).join("")}</select></div>`+
      crewLayerRow()+
      `<div class="crow"><span>${t("cfg.intro")}</span><span class="introctl">`+
        `<label class="cck${adminOff?' dis':''}" title="${adminOff?t('cfg.intro_off'):t('cfg.intro_play')}"><input type="checkbox" id="introchk"${on?' checked':''}${adminOff?' disabled':''}> ${t("cfg.enabled")}</label>`+
        `<button id="introbtn" class="cbtn"${on?'':' disabled'}>${t("cfg.replay")}</button>`+
      `</span></div>`+appRows();
    const lsel=cfg.querySelector("#langsel");
    if(lsel)lsel.onchange=async()=>{LANG=lsel.value;try{localStorage.setItem("eucstats_lang",LANG);}catch(e){}_shareLang(LANG);await ensureLang(LANG);applyI18n();renderHeader();animateChips();const p=openPanel;if(p){openPanel=null;HANDLERS[p]();}render();try{window.EUCNotify&&window.EUCNotify.syncLang();}catch(e){}};
    cfg.querySelectorAll("[data-ud],[data-ut],[data-ua]").forEach(b=>b.onclick=()=>{UNIT=unitFor(b.dataset.ud!=null?+b.dataset.ud:U().d,b.dataset.ut!=null?+b.dataset.ut:U().t,b.dataset.ua!=null?+b.dataset.ua:U().a);localStorage.setItem("eucstats_unit",UNIT);shareUnit(UNIT);render();renderHeader();animateChips();const p=openPanel;if(p){openPanel=null;HANDLERS[p]();}});
    const ms=cfg.querySelector("#mapsel");if(ms)ms.onchange=()=>{MAPSTYLE=ms.value;localStorage.setItem("eucstats_style",MAPSTYLE);map.setStyle(STYLES[MAPSTYLE]);};
    const sq=cfg.querySelector("#crewsqchk");
    if(sq) sq.onchange=()=>{ try{window.EUCCrews.setOverlay(sq.checked);}catch(e){} };
    const chk=cfg.querySelector("#introchk"),ib=cfg.querySelector("#introbtn");
    if(chk) chk.onchange=()=>{ if(chk.checked){localStorage.removeItem("eucstats_intro_off");}else{localStorage.setItem("eucstats_intro_off","1");} if(ib)ib.disabled=!chk.checked; };
    if(ib) ib.onclick=()=>{ if(ib.disabled)return; try{localStorage.removeItem("eucstats_intro_seen");}catch(e){} ib.disabled=true; location.reload(); };
    const inst=cfg.querySelector("#instbtn"),ntf=cfg.querySelector("#ntfbtn");
    if(inst) inst.onclick=e=>{e.stopPropagation();cfg.classList.remove("open");window.EUCNotify.install();};
    if(ntf) ntf.onclick=e=>{e.stopPropagation();cfg.classList.remove("open");window.EUCNotify.open();};
  }
  // "Home screen" only where installing is possible and has not happened (notify.js knows),
  // "Notifications" only while the admin has push switched on. Neither says on or off: the
  // dialog works the real state out when it opens.
  function appRows(){
    const N=window.EUCNotify;
    const home=N&&N.canInstall()?`<div class="crow cwrap"><span>${t("cfg.home")}</span><button id="instbtn" class="cbtn">${t("cfg.install")}</button></div>`:"";
    const bell=N&&window.__PUSH__?`<div class="crow cwrap"><span>${t("cfg.notif")}</span><button id="ntfbtn" class="cbtn">${t("cfg.manage")}</button></div>`:"";
    return home||bell?`<div class="csep"></div>`+home+bell:"";
  }
  render();
  // One toggle, two buttons: the floating gear on a pointer that can reach it, and the
  // panel-header one on touch, where it cannot. `pgear` is in the markup from the start,
  // so this binds once and the stylesheet decides which is on screen.
  // Re-rendered on the way open, not only when something inside it changes. The Crew squares
  // row cannot exist before crews.js has loaded and told us the mode is there, and the box's
  // tick has to be the state right now rather than the state at first paint.
  const toggleCfg=e=>{e.stopPropagation();if(!cfg.classList.contains("open"))render();cfg.classList.toggle("open");};
  gear.onclick=toggleCfg;
  { const pg=document.getElementById("pgear"); if(pg) pg.onclick=toggleCfg; }
  // Escape and a click outside. It opened on the gear and closed on the gear, and on nothing
  // else -- so a reviewer who pressed Escape measured it still 185px tall, clicked the map and
  // measured it still open, and it spent that whole time sitting on top of the crews panel
  // covering three leaderboard rows and the last line of the map key. A popover anchored over
  // the content is the one kind that has to be dismissible without finding its button again.
  document.addEventListener("keydown",e=>{
    // Only when it is open, and then the key is SPENT. Without the guard this removed a
    // class that was not there and let Escape through to the panel as well, so one press
    // closed the popover AND the whole crews panel -- measured panelTop 119 -> 1081 on a
    // phone. Every other way out of this popover (the gear again, a tap outside, switching
    // panels) closes only the popover; Escape was the one that took the page with it.
    if(e.key!=="Escape"||!cfg.classList.contains("open"))return;
    cfg.classList.remove("open");
    e.preventDefault();e.stopPropagation();
  },true);
  document.addEventListener("pointerdown",e=>{
    if(!cfg.classList.contains("open"))return;
    const pg=document.getElementById("pgear");
    if(cfg.contains(e.target)||gear.contains(e.target)||(pg&&pg.contains(e.target)))return;
    cfg.classList.remove("open");
  });
// The site's modal. `openModal(title, html)` puts a sheet over everything and gives it back
// when it closes; nothing else here does that, and the crews manual is the first thing that
// wanted it. Exposed on `window` because crews.js is a separate file.
window.openModal=function(title,html){
  const sc=document.getElementById("scrim");
  const body=document.getElementById("sheetbody");
  document.getElementById("sheettitle").textContent=title||"";
  body.innerHTML=html||"";
  // Who to give focus back to. The panel learned this the hard way: closing without it drops
  // the keyboard on BODY and starts again at the top of the document.
  sc._opener=document.activeElement;
  sc.hidden=false;sc.classList.add("open");
  body.scrollTop=0;
  const close=document.getElementById("sheetclose");
  close.focus();
  // A cycle, or Tab walks out of a dialog into a page the reader cannot see. The focusables
  // are read each time: the body's content is whatever the caller passed.
  sc._keys=function(e){
    if(e.key==="Escape"){
      // Stopped, not just defaulted. The page closes the panel on Escape, and this
      // handler closes the modal first, so anything downstream reading "is the modal
      // open" would already be told no -- Escape shut the dialog and the panel under
      // it in one press. This listener is on `document` in the capture phase, so for a
      // real keypress it runs before the event reaches whatever has focus in the sheet.
      e.preventDefault();e.stopPropagation();window.closeModal();return;}
    if(e.key!=="Tab")return;
    const f=[...sc.querySelectorAll('a[href],button:not([disabled]),input,select,textarea,summary,[tabindex]:not([tabindex="-1"])')].filter(x=>x.offsetParent!==null);
    if(!f.length)return;
    const first=f[0],last=f[f.length-1];
    if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
    else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
  };
  document.addEventListener("keydown",sc._keys,true);
};
window.closeModal=function(){
  const sc=document.getElementById("scrim");
  if(!sc||sc.hidden)return;
  sc.classList.remove("open");sc.hidden=true;
  document.getElementById("sheetbody").innerHTML="";
  if(sc._keys)document.removeEventListener("keydown",sc._keys,true);
  sc._keys=null;
  // Back where it came from, so the keyboard carries on from the control that opened it.
  if(sc._opener&&sc._opener.focus){try{sc._opener.focus();}catch(e){}}
  sc._opener=null;
};
document.getElementById("sheetclose").onclick=()=>window.closeModal();
// The scrim itself, and only the scrim: a click that started inside the sheet must not close
// it on the way out.
document.getElementById("scrim").addEventListener("mousedown",function(e){
  if(e.target===this)window.closeModal();
});
}

(function(){function sv(){var h=(window.visualViewport&&window.visualViewport.height)||window.innerHeight;document.documentElement.style.setProperty("--appvh",h+"px");/* the matching half of @media(max-height:620px): the champion card drops to its badge, because below that height the panel needs the 110px more than the stats strip does. */var tb=document.querySelector(".topbar");if(tb)tb.classList.toggle("tight",h<=620);fitDock();}sv();addEventListener("resize",sv);addEventListener("orientationchange",sv);if(window.visualViewport)window.visualViewport.addEventListener("resize",sv);})();
async function init(){
  // Wire the autoplaying intro <video> FIRST, before any network await. Otherwise the
  // repeat-visit "seek to the end + reveal" attaches only after the i18n/stats fetches,
  // by which time the video has played its full length (hidden), then the map loads.
  let mapReady=false,videoDone=false,introRan=false;
  const tzFull=Intl.DateTimeFormat().resolvedOptions().timeZone||"";
  const [rlon,rlat,rz]=TZMAP[tzFull]||REGION[tzFull.split("/")[0]]||[10,30,3];
  function pickTarget(){   // don't zoom to empty space: if the visitor's region has no data, go to the busiest area
    let t=[rlon,rlat,rz];
    if(CELLS&&CELLS.length){
      const near=CELLS.some(c=>Math.abs(c.lon-rlon)<8&&Math.abs(c.lat-rlat)<6);
      if(!near){const top=CELLS.slice().sort((a,b)=>(b.total_km||0)-(a.total_km||0))[0]; t=[top.lon,top.lat,rz];}
    }
    return t;
  }
  // Declared before `doIntro`, which reads it. A `const` is in its temporal dead zone until
  // the line that declares it runs, and `doIntro` fires from a map or video callback -- the
  // comment below records what a ReferenceError in here costs: a map and no chrome at all.
  const _deepLink=(()=>{
    const h=(typeof location!=="undefined"&&location.hash||"").replace(/^#/,"").toLowerCase();
    // And an alert's tap (`#crews/lost/<id>`, `#crews/mine/...`): it was sent to one thing too.
    return /^[a-z]{2,16}$/.test(h)||/^crews\//.test(h);
  })();
  function doIntro(){
    if(introRan||!mapReady||!videoDone) return; introRan=true;
    teardown();                       // safe to clear the video now: there is a map behind it
    const [tlon,tlat,tz]=pickTarget();
    map.flyTo({center:[tlon,tlat],zoom:Math.max(1.5,tz-0.5),duration:5000,curve:1.5,easing:easeInOutCubic,essential:true});  // -0.5: settle slightly further out
    runIntro(_deepLink);
    // The signal notify.js waits on before it moves the camera: anything framed before this
    // line is carried off by the fly-to above, anything framed after it interrupts it.
    document.documentElement.dataset.intro="done";
  }
  const vid=document.getElementById("intro"),fx=document.getElementById("introfx");
  // Declared HERE, in init() scope, because doIntro() above calls it. A const inside the
  // else-branch below is block-scoped and invisible to doIntro, which threw a ReferenceError
  // and took the whole UI down with it - the page loaded a map and no chrome.
  //
  // Clearing the video waits for the map: the chrome only appears from doIntro(), so tearing
  // down first left a skipped intro looking like a page that had failed to load. Holding the
  // last frame costs nothing when the map is already there, and covers the gap when it isn't.
  let tornDown=false;
  const teardown=()=>{ if(tornDown) return; tornDown=true;
    if(vid){vid.classList.add("done"); setTimeout(()=>{vid&&vid.remove();},2000);}
    if(fx){fx.classList.add("done"); setTimeout(()=>{fx&&fx.remove();},2000);} };
  const _C=window.__CFG__||{};
  const _introOff=localStorage.getItem("eucstats_intro_off")==="1";   // visitor opted out via the gear menu
  // A link that names a panel skips the cinematic. `/#crews` is where the QR landing page
  // sends a rider, and the intro sits at z-index 3000 over everything for about fourteen
  // seconds -- so the one visitor guaranteed to arrive by that link, a first-timer with a
  // phone camera, was shown a film instead of the thing they were sent to. A tap did skip it
  // and nothing said so.
  if(_C.intro_enabled===false||_introOff||_deepLink){ if(vid)vid.remove(); if(fx)fx.remove(); videoDone=true; }
  /* And on a deep link the chrome comes up NOW, not when the map finishes loading.
     `doIntro` waits for mapReady, which lands after crews.js has already opened the panel --
     measured at 1338ms for the panel against 1729ms for the topbar, so the crew still arrived
     before the site it belongs to, just by less. There is no video to hide behind on this
     path, so there is nothing to wait for: the chrome is markup that is already in the DOM
     and the map paints behind it. `runIntro` only adds a class, so `doIntro` running it again
     later is harmless. */
  if(_deepLink) runIntro(true);
  else {
  if(vid&&_C.intro_src){const _so=vid.querySelector("source"); if(_so&&_so.getAttribute("src")!==_C.intro_src){_so.setAttribute("src",_C.intro_src); vid.load();}}
  const introSeen=localStorage.getItem("eucstats_intro_seen");
  // Skipping is just a fourth trigger for the single exit path below (the others being the
  // video ending, erroring, and the safety timeout), so it needs no state of its own.
  let skipOff=null;
  const endVideo=()=>{ if(videoDone) return; videoDone=true;
    if(skipOff){skipOff();skipOff=null;}
    try{localStorage.setItem("eucstats_intro_seen","1");}catch(e){}
    if(mapReady) teardown();
    doIntro(); };
  if(vid){
    vid.onended=endVideo; vid.onerror=endVideo;
    // Click/tap or Esc runs the video to its end instead of cutting it short: seek into the
    // last second and let it finish, so `onended` fires exactly as it always did and the
    // closing frames still play. Nothing below is touched by this - the full first view, the
    // seek-to-the-end repeat view and the "no intro" setting all keep their own logic.
    // The listener is on window rather than the video: the video is under a full-screen
    // overlay and its own clip-path, and nothing else is clickable during the intro anyway
    // (the dock and gear are .intro without .show), so this steals no clicks.
    const skip=e=>{
      if(e.type==="keydown"&&!(e.key==="Escape"||e.key==="Enter"||e.key===" "))return;
      var seeked=false;
      try{ var target=vid.duration-0.4;
        if(isFinite(target)&&target>vid.currentTime){ vid.currentTime=target; seeked=true;
          var p2=vid.play&&vid.play(); if(p2&&p2.catch)p2.catch(()=>{}); }
      }catch(_){}
      if(!seeked) endVideo();   // duration unknown, or already inside the last second
    };
    addEventListener("pointerdown",skip); addEventListener("keydown",skip);
    skipOff=()=>{removeEventListener("pointerdown",skip);removeEventListener("keydown",skip);};
    if(introSeen){   // repeat visit: hide frame 0, seek to the final second, then reveal
      vid.style.filter="brightness(0)";
      const reveal1=()=>{vid.style.filter="";};
      vid.onseeked=reveal1;
      const seekEnd=()=>{try{if(isFinite(vid.duration)&&vid.duration>1.3){vid.currentTime=vid.duration-0.9;}else{reveal1();}}catch(e){reveal1();}};
      if(vid.readyState>=2)seekEnd(); else vid.onloadeddata=seekEnd; setTimeout(endVideo,4500);
    } else { setTimeout(endVideo,14000); }   // first visit: full intro (with a safety timeout)
    const pp=vid.play&&vid.play(); if(pp&&pp.catch)pp.catch(()=>{});
  } else { videoDone=true; }
  }
  // now localize the chrome, fetch data, and build the map
  await ensureLang(LANG); applyI18n();
  S=await j("/stats/summary"); WC=await j("/champions");
  // 404 when crews are switched off, which is the normal case and not an error: the card
  // simply never appears. `j()` throws on a bad status, so this swallows its own failure
  // rather than taking the header down with it.
  try{CC=await j("/crews/champions");}catch(_){CC=null;}
  renderHeader();
  const _ps=(window.__CFG__&&typeof window.__CFG__.poll_secs==="number")?window.__CFG__.poll_secs:30; if(_ps>0){setInterval(()=>{if(!document.hidden)pollStats();},_ps*1000);/* a hidden tab asked every 30 s: 4,280 polls a week from 58 page loads */document.addEventListener("visibilitychange",()=>{if(!document.hidden)pollStats();});}
  // maxZoom stops where the coarse ~1-3km privacy-grid heat still reads well; past this the bins
  // can't be flattened without washing the screen, and street-level rider presence isn't shown.
  map=new maplibregl.Map({container:"map",style:STYLES[MAPSTYLE],center:[rlon,rlat],zoom:1.5,maxZoom:13.23,attributionControl:true});
  map.addControl(new maplibregl.NavigationControl({showCompass:false}),"top-right");
  addEventListener("resize",()=>map.resize()); addEventListener("orientationchange",()=>setTimeout(()=>map.resize(),120)); if(window.visualViewport)window.visualViewport.addEventListener("resize",()=>map.resize()); setTimeout(()=>map.resize(),80);
  const veil=document.getElementById("veil");
  const setVeil=()=>{const z=map.getZoom();veil.style.opacity=Math.max(0,Math.min(1,(6-z)/4.5));};
  map.on("zoom",setVeil); setVeil();
  map.on("style.load",addHeat);   // re-add heat after a style switch
  setupCfg();
  map.on("load",async ()=>{
    CELLS=await j("/map/cells?zoom="+HEAT.zoom); addHeat();
    window.EUCMap=map;                     // notify.js outlines the squares an alert is about
    const startCrews=()=>{
      if(window.EUCCrews&&window.__CREWCFG__&&window.__CREWCFG__.enabled)
        window.EUCCrews.init(map,{setPanel:setPanel,closePanel:closePanel,t:t,
          podList:podList,av:av,cc:cc,mph:mph,
          // Best riders under a crew flies to a rider the same way the boards do -- the ring,
          // the daily jitter and the closed panel all live in that one function, and a second
          // copy of it inside the panel would be a second privacy decision to keep in step.
          flyToRider:flyToRider});   // same podium AND same unit switch as every other board
      // After the crews panel is registered, so `/#crews` can actually reach it. Also on a
      // later hash change, because the landing page's link may be followed from an open tab.
      openFromHash();
      if(typeof window!=="undefined"&&window.addEventListener)
        window.addEventListener("hashchange",openFromHash);
    };
    mapReady=true; doIntro();
    // crews.js is deferred and large. After a deploy it downloads fresh while the map comes
    // from cache, so the map can finish first; checking once and moving on left the Crews
    // button dead for the whole visit. Deferred scripts have all run by DOMContentLoaded
    // ("interactive" is not enough: they are still downloading then); `load` is the fallback
    // for a crews.js that never came, so the hash is still followed.
    let crewsStarted=false;
    const tryCrews=()=>{
      if(crewsStarted||(!window.EUCCrews&&document.readyState!=="complete"))return;
      crewsStarted=true; startCrews();
    };
    tryCrews();
    document.addEventListener("DOMContentLoaded",tryCrews);
    addEventListener("load",tryCrews);
  });
}
init().catch(()=>{const c=document.getElementById("chips");c.classList.add("show");c.innerHTML='<span class="chip">'+t("empty.apierror")+'</span>';});
</script>
<script src="/static/crews.js?v=__ASSETV__" defer></script>
<script src="/static/notify.js?v=__ASSETV__" defer></script>
</body></html>"""


def _asset_version() -> str:
    """A stamp from the stamped assets' own timestamps (every file loaded with ?v=__ASSETV__).

    They are cached for a week, which is right for files whose names never change and wrong
    without this: a deploy would leave browsers on the old stylesheet for seven days. The
    stamp changes when the file does, so the cache is long AND correct.
    """
    v = 0
    for name in ("crews.css", "crews.js", "notify.css", "notify.js"):
        f = config.BASE_DIR / "web" / "static" / name
        if f.exists():
            v = max(v, int(f.stat().st_mtime))
    return str(v)


def _build_date():
    try:
        return datetime.datetime.fromtimestamp(os.path.getmtime(__file__), datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ""


def _clarity_tag():
    """Microsoft Clarity loader, only when a (safe, alphanumeric) project id is set."""
    cid = config.CLARITY_ID
    if not cid or not cid.isalnum():
        return ""
    return ('<script>(function(c,l,a,r,i,t,y){c[a]=c[a]||function(){(c[a].q=c[a].q||[]).push(arguments)};'
            't=l.createElement(r);t.async=1;t.src="https://www.clarity.ms/tag/"+i;'
            'y=l.getElementsByTagName(r)[0];y.parentNode.insertBefore(t,y);})'
            '(window,document,"clarity","script","' + cid + '");</script>')


def _hide_cfg(db, admin=False, accept_language=""):
    import json
    from web import i18n
    h = settings.get_hidden(db)
    hide = {"boards": h["boards"], "app": h["app"], "records": h["records"],
            "groups": h["groups"], "sec": settings.sections_fully_hidden(db)}
    hm = settings.get_heatmap(db)
    heat = {"zoom": hm["cell_size"], "radius": hm["radius"], "zoom_growth": hm["zoom_growth"],
            "intensity": hm["intensity"], "glow_floor": hm["glow_floor"], "opacity": hm["opacity"]}
    gated = [{"k": b["k"], "base": b["base"], "u": b["u"], "conv": b["conv"], "ic": b["ic"],
              "min_s": b["min_s"], "min_km": b["min_km"]}
             for b in settings.gated_boards() + settings.ungated_new_boards()]
    # inject only English + the visitor's language (others lazy-load via /api/v1/i18n/{loc})
    loc = i18n.pick(accept_language)
    i18n_small = {"en": i18n.EN}
    if loc != "en":
        i18n_small[loc] = i18n.locale_table(loc)
    return ('<script>window.__HIDE__=' + json.dumps(hide)
            + ';window.__GATED__=' + json.dumps(gated)
            + ';window.__ADMIN__=' + ('true' if admin else 'false')
            + ';window.__CFG__=' + json.dumps(settings.get_behaviour(db))
            + ';window.__PUSH__=' + json.dumps(settings.get_push(db)["enabled"])
            + ';window.__HEAT__=' + json.dumps(heat)
            + ';window.__CREWCFG__=' + json.dumps(_crew_cfg(db))
            + ';window.__I18N__=' + json.dumps(i18n_small, ensure_ascii=False)
            + ';window.__LANGS__=' + json.dumps(i18n.LANG_NAMES, ensure_ascii=False)
            + ';window.__ORDER__=' + json.dumps(settings.get_metric_order(db))
            + ';</script>')


def _crew_cfg(db):
    """What the crews front-end needs to know before it draws anything.

    The palette travels with the page so the create form can offer it without a round trip,
    and `enabled` is what hides the dock button entirely: with crews off, the mode is not
    there to be found rather than there and broken.
    """
    from services.crews import PALETTE, PATTERNS
    from services.pairing import MIN_APP
    from services.territory import RIDER_TILE_WEEK_CAP_KM
    c = settings.get_crews(db)
    return {"enabled": c["enabled"], "opacity": c["opacity"], "zoom": c["zoom"],
            "window_days": c["window_days"], "seed": c["seed"],
            "creation_open": c["creation_open"], "cooldown_days": c["cooldown_days"],
            "heat_ghost": c["heat_ghost"], "numbers": c["numbers"],
            # Both of these are rules the panel STATES. `max_members` never crossed at all, and
            # the weekly cap was a 6 typed into crews.js beside the sentence that prints it --
            # in another file, in another language, from the model that enforces it. The manual
            # has to read the thing that decides, or it is a rule only by coincidence.
            "max_members": c["max_members"],
            "rider_week_cap_km": RIDER_TILE_WEEK_CAP_KM,
            "palette": PALETTE, "patterns": list(PATTERNS),
            "min_app": MIN_APP}


_MANIFEST = {
    "name": "EUC Stats", "short_name": "EUC Stats",
    "description": "Leaderboards, records, crews and a world heatmap for electric unicycle riders.",
    "start_url": "/?source=app", "scope": "/", "display": "standalone",
    "background_color": "#070a16", "theme_color": "#070a16",
    "icons": [
        {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png",
         "purpose": "maskable"},
    ],
}


@public_router.get("/manifest.webmanifest")
def manifest():
    """What installing the site as an app reads: its name, icons and that it opens standalone."""
    import json
    from fastapi.responses import Response
    return Response(json.dumps(_MANIFEST), media_type="application/manifest+json",
                    headers={"Cache-Control": "public, max-age=3600"})


@public_router.get("/sw.js")
def service_worker():
    """The service worker, from the root so its scope is the whole site. Never cached: a
    stale worker is the one file that can outlive a deploy in the browser."""
    from fastapi.responses import Response
    body = (config.BASE_DIR / "web" / "static" / "sw.js").read_text(encoding="utf-8")
    return Response(body, media_type="text/javascript",
                    headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@public_router.get("/test", include_in_schema=False)
@public_router.get("/test/", include_in_schema=False)
def pass_test():
    """An unlisted page that tries a crew pass from start to end, with a real code. It uses the
    game's pairing and signs its key out at once. Nothing links here, on purpose."""
    body = (config.BASE_DIR / "web" / "pass_test.html").read_text(encoding="utf-8")
    return HTMLResponse(body, headers={"Cache-Control": "no-cache",
                                       "X-Robots-Tag": "noindex, nofollow"})


@public_router.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    import html as _html
    admin = bool(request.session.get("admin_auth"))   # logged-in admin previews hidden metrics dimmed
    accept = request.headers.get("accept-language", "")
    tm = settings.get_test_mode()
    testwm = f'<div id="testwm">{_html.escape(tm["text"])}</div>' if tm["enabled"] else ''
    return HTMLResponse(_PAGE.replace("__ASSETV__", _asset_version())
                        .replace("__BUILD__", _build_date())
                        .replace("__CLARITY__", _clarity_tag())
                        .replace("__HIDECFG__", _hide_cfg(db, admin, accept))
                        .replace("__TESTWM__", testwm),
                        # Revalidate, don't guess. The assets are cached for a week and busted
                        # by `?v=<mtime>`, and that stamp is written into THIS document -- so a
                        # browser holding an old copy of it holds an old stamp, and a deploy
                        # never reaches them. With no header at all the browser picks its own
                        # lifetime from `Last-Modified`, which is exactly that situation.
                        # `no-cache` keeps the copy and asks first: one conditional request,
                        # and the long asset cache becomes safe instead of a week-long trap.
                        headers={"Cache-Control": "no-cache"})


# --- the public crew page -------------------------------------------------------------------

_CREW_PAGE = r"""<!doctype html>
<html lang="__LANG__"><head>
<meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"/>
<title>__TITLE__</title>
<meta name="description" content="__BLURB__"/>
<meta property="og:title" content="__OGTITLE__"/>
<meta property="og:description" content="__BLURB__"/>
<meta property="og:image" content="__ORIGIN__/api/v1/crews/__SLUG__/emblem"/>
<meta property="og:url" content="__URL__"/>
<meta property="og:type" content="profile"/>
<meta name="twitter:card" content="summary"/>
<link rel="canonical" href="__URL__"/>
<link rel="icon" type="image/png" href="/static/favicon.png"/>
<link rel="stylesheet" href="/static/crews.css?v=__ASSETV__"/>
<style>
  :root { --bg: #f4f6fc; --pan: #fff; --ink: #11162a; --mut: #5a6484; --line: #d8deef;
          --acc: #8c0f5d; }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--ink); font: 15px/1.5 ui-sans-serif,
         system-ui, -apple-system, "Segoe UI", sans-serif; }
  /* One column, centred, with a 16px gutter: this is a page people open from a phone camera
     while standing next to the backpack they scanned it off. */
  .wrap { max-width: 440px; margin: 0 auto; padding: 24px 16px 40px; }
  .card { background: var(--pan); border: 1px solid var(--line); border-radius: 12px;
          padding: 18px; }
  .top { display: flex; gap: 14px; align-items: center; }
  .emb { width: 64px; height: 64px; flex: 0 0 64px; object-fit: cover; border-radius: 0;
         box-shadow: 0 0 0 1px rgba(255,255,255,.14); background: rgba(0,0,0,.3); }
  h1 { font-size: 21px; line-height: 1.2; margin: 0 0 4px; overflow-wrap: anywhere; }
  .sw { width: 15px; height: 15px; display: inline-block; vertical-align: -2px;
        border: 1px solid rgba(255,255,255,.55); position: relative; }
  .meta { color: var(--mut); font-size: 13px; }
  .desc { margin: 14px 0 0; color: var(--ink); overflow-wrap: anywhere; }
  .nums { display: flex; gap: 20px; margin: 16px 0 0; padding-top: 14px;
          border-top: 1px solid var(--line); }
  .num b { display: block; font-size: 23px; line-height: 1.1; font-variant-numeric: tabular-nums; }
  .num span { color: var(--mut); font-size: 12px; }
  .go { display: block; margin: 16px 0 0; padding: 12px; text-align: center; border-radius: 8px;
        background: var(--acc); color: #1a0d16; font-weight: 700; text-decoration: none; }
  .qr { margin: 22px 0 0; text-align: center; }
  .qr svg { width: 190px; height: 190px; background: #fff; padding: 8px; border-radius: 8px; }
  .qr p { color: var(--mut); font-size: 12px; margin: 8px 0 0; }
  .url { display: block; margin: 4px 0 0; color: var(--acc); font-size: 12px;
         word-break: break-all; text-decoration: none; }
  /* Printed, this IS the sticker: white paper, the code, the crew's name and the address
     under it. Everything that only makes sense on a screen comes off. */
  @media print {
    body { background: #fff; color: #000; }
    .card { background: #fff; border: 0; padding: 0; }
    /* `.nums` and `.desc` used to go too, which left a poster carrying an emblem, a name,
       a member count and a QR -- no pitch and no number. The description is the crew's own
       one line ("Up is the only direction.") and the figure is what they are bragging about;
       between them they are the whole reason a stranger with a phone stops walking. The
       button goes, because a printed link is not pressable. */
    .go { background: none; color: #000; padding: 6px 0 0; font-weight: 600;
          text-align: center; }
    .nums { border-top: 1px solid #ccc; }
    .num b { color: #000; }
    /* `--mut` again. The rule two lines down already catches it for `.meta` and the QR
       caption at 2.42:1 on white; the unit labels under the figures are the same grey and
       were only not caught because this block used to hide them. */
    .num span { color: #333; }
    .desc { color: #333; }
    /* Darker than `--mut` even so: the screen grey is comfortable on #f4f6fc and thin on
       paper, and this is the surface whose entire purpose is to come out of a printer. */
    .qr p, .meta { color: #333; }
    .qr svg { width: 260px; height: 260px; padding: 0; }
    .url { color: #000; }
  }
  .go { color: #fff; }
</style>
</head><body>
<div class="wrap">
  <div class="card">
    <div class="top">
      <img class="emb" src="/api/v1/crews/__SLUG__/emblem" alt="" width="64" height="64"/>
      <div>
        <h1>__NAME__</h1>
        <div class="meta"><span class="sw crewsw" data-p="__PATTERN__"
             style="background:__COLOUR__"></span> __RIDERS__ &middot; __POLICY__</div>
      </div>
    </div>
    __DESC__
    <div class="nums">
      <div class="num"><b>__TILES__</b><span>__TILESW__</span></div>
      <div class="num"><b>__KM2__</b><span>km&sup2;</span></div>
    </div>
    <a class="go" href="/?crew=__SLUG____INV__#crews">__OPEN__</a>
  </div>
  <div class="qr">
    __QRSVG__
    <p>__SCAN__</p>
    <a class="url" href="__URL__">__URLTEXT__</a>
  </div>
</div>
</body></html>"""

_PLACEHOLDER = re.compile(r"__[A-Z0-9]+__")


def _fill_crew_page(values: dict) -> str:
    """The crew page with every placeholder filled in one pass.

    A chain of `.replace()` re-read its own output, so a crew named or described with a later
    placeholder (`__DESC__`, `__QRSVG__`) had it substituted again. One pass never looks at
    what it has already put in.
    """
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(0), m.group(0)), _CREW_PAGE)


def _qr_svg(text: str) -> str:
    """The code as inline SVG, one rect per dark module run.

    SVG rather than the PNG beside it because this page is meant to be PRINTED: a sticker
    comes out of a printer at whatever DPI it has, and a 33x33 bitmap scaled to 60mm is a
    blurred code that readers refuse. Runs rather than one rect per module keeps it to about
    a third of the elements with identical output.
    """
    from services.pairing import qr_rows
    rows = qr_rows(text)
    n = len(rows)
    parts = []
    for y, row in enumerate(rows):
        x = 0
        while x < n:
            if row[x] == "1":
                run = 1
                while x + run < n and row[x + run] == "1":
                    run += 1
                parts.append(f'<rect x="{x}" y="{y}" width="{run}" height="1"/>')
                x += run
            else:
                x += 1
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" '
            f'shape-rendering="crispEdges" role="img" aria-hidden="true">'
            f'<rect width="{n}" height="{n}" fill="#fff"/>'
            f'<g fill="#000">{"".join(parts)}</g></svg>')


@public_router.get("/c/{slug}", response_class=HTMLResponse)
def crew_page(slug: str, request: Request, db: Session = Depends(get_db)):
    """A crew's own page, for a link in a chat and a code on a backpack.

    This exists because the thing a crew wants to hand out has to outlive its invite code. The
    panel's Copy link carries `?crew=&code=`, which is right for inviting one person today and
    wrong for anything printed: rotate the code, or switch to invite-only, and every sticker
    already stuck to a backpack stops working. A slug cannot be rotated, so that is what the
    printed code carries -- and what it lands on says what the crew is and offers the way in,
    whatever the join policy happens to be that week.

    Public on purpose, and no more public than the board already is: name, emblem, colours,
    what it holds and how many ride for it, all of which the standings show to a signed-out
    visitor. Not the roster, not the invite code, not where anybody rides.
    """
    from html import escape as _e
    from web import i18n
    from models import Clan, ClanMember
    from web.crews_api import _origin

    loc = i18n.pick(request.headers.get("accept-language", ""))
    tbl = i18n.locale_table(loc) or {}

    def t(key, **kw):
        s = tbl.get(key) or i18n.EN.get(key, key)
        return s.format(**kw) if kw else s

    clan = (db.query(Clan).filter(Clan.slug == slug, Clan.disbanded_at.is_(None)).first())
    if clan is None:
        # A folded crew gets a page saying so rather than a 404 wall: somebody is standing in
        # front of a backpack with their camera out, and "not found" tells them they scanned it
        # wrong when in fact they scanned it right.
        gone = (db.query(Clan).filter(Clan.slug == slug).first())
        name = _e(gone.name) if gone else _e(slug)
        return HTMLResponse(
            _fill_crew_page({
                "__LANG__": _e(loc), "__TITLE__": name, "__OGTITLE__": name,
                "__BLURB__": _e(t("crew.pub.folded")), "__NAME__": name, "__SLUG__": _e(slug),
                "__DESC__": f'<p class="desc">{_e(t("crew.pub.folded"))}</p>',
                "__INV__": "", "__RIDERS__": "", "__POLICY__": "",
                "__PATTERN__": "solid", "__COLOUR__": "#4a4a4a",
                "__TILES__": "0", "__TILESW__": "", "__KM2__": "0",
                "__OPEN__": _e(t("crew.pub.open",
                                 host=_origin(request).split("://", 1)[-1].rstrip("/"))),
                "__QRSVG__": "", "__SCAN__": "", "__URL__": "", "__URLTEXT__": "",
                "__ORIGIN__": _e(_origin(request)), "__ASSETV__": _asset_version()}),
            status_code=404, headers={"Cache-Control": "public, max-age=60"})

    n = (db.query(ClanMember)
         .filter(ClanMember.clan_id == clan.clan_id, ClanMember.status == "active",
                 ClanMember.left_at.is_(None)).count())
    # The SAME pair the board ranks on and the join list prints: the biggest patch held in one
    # piece. This showed `terr_tiles` and `terr_km2` -- everything the crew holds anywhere --
    # so one crew read 91 squares on the board and 119 on its own public page, and 137 km2 in
    # the join list against 209 on the map marker. A stranger reading the sticker and a member
    # reading the board were looking at different crews. The manual explains biggest-patch; it
    # is the figure every surface should carry.
    tiles = clan.terr_best_tiles or 0
    origin = _origin(request)
    url = f"{origin}/c/{clan.slug}"

    import hmac
    inv = (request.query_params.get("i") or "").strip().upper()
    if not (inv and clan.invite_code
            and hmac.compare_digest(inv, (clan.invite_code or "").upper())):
        inv = ""
    desc = (f'<p class="desc">{_e(clan.description)}</p>' if clan.description else "")

    # Whether the reader is already in this crew. The page told the crew's own LEADER to
    # "Ask to join" -- it is rendered entirely server-side and had never looked at the cookie.
    #
    # Only consulted when a session cookie is actually present, and when it is, the response
    # is marked private. The whole point of this page is to be scanned off a sticker and
    # shared, so the stranger's version must stay exactly as cacheable as it was; a
    # personalised page served from a shared cache would hand one rider another's view.
    joined = False
    if request.cookies.get(pairing.COOKIE):
        try:
            from models import ClanMember as _CM
            ws = pairing.session(db, request.cookies.get(pairing.COOKIE))
            if ws is not None:
                joined = db.query(_CM).filter(
                    _CM.clan_id == clan.clan_id, _CM.store_id == ws.store_id,
                    _CM.status == "active", _CM.left_at.is_(None)).first() is not None
        except Exception:
            joined = False     # a page that cannot read a cookie is still a page

    host = origin.split("://", 1)[-1].rstrip("/")
    cta_text = (t("crew.pub.open", host=host) if joined
                else t("crew.pub.joinvia", host=host))
    resp = HTMLResponse(
        _fill_crew_page({
            "__LANG__": _e(loc),
            "__TITLE__": _e(f"{clan.name} · EUC Stats"),
            "__OGTITLE__": _e(clan.name),
            "__BLURB__": _e(clan.description or t("crew.pub.what")),
            "__NAME__": _e(clan.name),
            "__SLUG__": _e(clan.slug),
            # A permanent invite arrives as /c/<slug>?i=<key> and has to survive the hop into the
            # app, or an invite-only crew asks the holder of a valid invitation for a code. The key
            # rides across as `code`, which is the parameter the panel already reads and which
            # `crews.join` now accepts either half of. Echoed only when it is the real one: this
            # value comes off the query string, so anything else is somebody else's text.
            "__INV__": ("&code=" + _e(inv)) if inv else "",
            "__COLOUR__": _e(clan.colour or "#a9a9a9"),
            "__PATTERN__": _e(clan.pattern or "solid"),
            "__RIDERS__": _e(t("crew.rider1" if n == 1 else "crew.riders", n=n)),
            "__POLICY__": _e(t(f"crew.policy.{clan.join_policy}")),
            "__DESC__": desc,
            "__TILES__": f"{tiles:,}".replace(",", " "),
            # "squares IN ONE PIECE". The figure is the biggest connected patch, and the label
            # said only "squares" -- so a stranger reads 91 as everything the crew holds, which
            # for Holmenkollen is 119. The crew's own card has always been explicit about this;
            # the page strangers actually read was not. `crew.mine.ao` is that phrase already,
            # so this costs no new string in nineteen tables.
            "__TILESW__": _e(t("crew.tile1" if tiles == 1 else "crew.tiles", n="").strip()
                + " " + t("crew.mine.ao")),
            "__KM2__": f"{clan.terr_best_km2 or 0:.0f}",
            # The page a stranger reaches by scanning a backpack is a recruitment page, and
            # its only control said "Open in EUC Stats" -- it stated "anyone can join" and
            # then offered no way to. One button, labelled by the policy it will meet:
            # an open crew says join, an approval crew says ask, and an invite-only crew
            # says open, because without a code that is honestly all this can do.
            "__OPEN__": _e(cta_text),
            "__QRSVG__": _qr_svg(url),
            "__SCAN__": _e(t("crew.pub.scan")),
            "__URL__": _e(url),
            "__URLTEXT__": _e(url.split("://", 1)[-1]),
            "__ORIGIN__": _e(origin),
            "__ASSETV__": _asset_version(),
        }),
        # Cacheable for a stranger, private for a reader it knows.
        #
        # This was unconditionally `public, max-age=60`, on the stated grounds that no cookie
        # is read here and nothing depends on who is asking. The first half of that is no
        # longer true -- the button now says "Open in EUC Stats" rather than "Ask to join" to
        # somebody already in the crew -- and a personalised page served from a shared cache
        # for a minute is one rider being handed another's view.
        #
        # So the stranger's page is byte-identical to what it was and just as cacheable; only
        # a request that actually carried a session cookie becomes private, and `Vary: Cookie`
        # keeps the two apart in anything between here and the reader.
        headers=({"Cache-Control": "private, no-store", "Vary": "Cookie"}
                 if (request.cookies.get(pairing.COOKIE) or inv)
                 else {"Cache-Control": "public, max-age=60"}))
    return resp
