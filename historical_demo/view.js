"use strict";

const data = JSON.parse(document.getElementById("football").textContent);
const mode = document.body.dataset.page;
const players = data.people;
const buttons = document.getElementById("positions");
const output = document.getElementById("output");
const picker = document.getElementById("player-picker");
let position = "QB";
let selected = null;
const bands = document.getElementById("rank-bands");
const positions = ["QB", "RB", "WR", "TE", "FLEX", "K", "DST"];

function node(tag, text, attrs = {}) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  for (const [key, val] of Object.entries(attrs)) element.setAttribute(key, val);
  return element;
}

function table(headers, records) {
  const frame = node("div", undefined, {class:"table",tabindex:"0"});
  const element = node("table");
  const top = element.createTHead().insertRow();
  for (const header of headers) top.append(node("th", header, {scope:"col"}));
  const body = element.createTBody();
  for (const row of records) {
    const tr = body.insertRow();
    for (const val of row) tr.insertCell().textContent = val;
  }
  frame.append(element);
  return frame;
}

const format = value => Number(value).toFixed(2);
const sample = p => p.history.map(g => g.week).join(", ");
const rankOf = p => position === "FLEX" ? p.flex_rank : p.rank;
function eligible() {
  return players.filter(p => position === "FLEX" ? p.flex_rank !== undefined : p.position === position)
    .sort((a,b) => rankOf(a)-rankOf(b) || a.name.localeCompare(b.name));
}

function history(p) {
  return table(["Week","Team","Opponent","Actual points","Carries","Targets","Team target share"],
    p.history.map(g => [g.week,g.team,g.opp,format(g.points),g.carries,g.targets,
      g.team_targets ? (100*g.targets/g.team_targets).toFixed(1)+"%" : "Unavailable"]));
}

function chart(p) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 560 214");
  svg.setAttribute("class", "chart");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Actual fantasy scoring by appearance for "+p.name);
  const make = (tag, attrs, text) => {
    const element = document.createElementNS(ns,tag);
    for (const [key,value] of Object.entries(attrs)) element.setAttribute(key,value);
    if (text) element.textContent = text;
    svg.append(element);
  };
  const values = p.history.map(g => g.points);
  const ceiling = Math.max(5, Math.ceil(Math.max(...values)/5)*5);
  const floor = Math.min(0, Math.floor(Math.min(...values)/5)*5);
  const y = value => 164 - (value-floor)/(ceiling-floor)*128;
  const points = p.history.map((g,i) => [p.history.length === 1 ? 290 : 62+450*i/(p.history.length-1),y(g.points)]);
  for (const value of [floor, (floor+ceiling)/2, ceiling]) {
    make("line",{x1:48,x2:530,y1:y(value),y2:y(value),class:"gridline"});
    make("text",{x:38,y:y(value)+4,"text-anchor":"end"},String(value));
  }
  make("polyline",{class:"line",points:points.map(pair=>pair.join(",")).join(" ")});
  points.forEach(([x,py],i) => {
    make("circle",{cx:x,cy:py,r:4});
    make("text",{x,y:py-12,"text-anchor":"middle"},format(values[i]));
    make("text",{x,y:190,"text-anchor":"middle"},"Week "+p.history[i].week);
  });
  return svg;
}

function context(p) {
  const sameGames = p.history.map(g => g.game).join(",");
  const teammates = players.filter(q => q.id !== p.id && q.team === p.team && q.position !== "K" &&
    q.history.map(g => g.game).join(",") === sameGames &&
    q.history.every((g,i) => g.team === p.history[i].team))
    .sort((a,b) => b.baseline-a.baseline).slice(0,5);
  const match = data.next[p.team];
  const defense = match && data.defense[match.opp]?.[p.position];
  const details = node("section",undefined,{class:"panel","aria-label":"Selected player"});
  details.append(node("h2",p.name),node("p",p.team+" · "+p.position+" · "+
    (p.position === "K" ? "Kicking points" : "Historical PPR")+" / game "+format(p.baseline)+" · "+p.history.length+" appearance(s)",
    {class:"badge"}));
  if (mode === "charts") details.append(chart(p));
  details.append(node("h3","Completed appearance log"),history(p));
  if (mode === "rankings") {
    details.append(node("h3","Teammates · same recorded games"));
    if (teammates.length) details.append(table(["Player","Position","Weeks","Historical PPR/G"],
      teammates.map(q => [q.name,q.position,sample(q),format(q.baseline)])));
    else details.append(node("p","No other eligible teammate has this exact observed game sample."));
    details.append(node("h3","Scheduled opponent · Weeks 5–8 allowed scoring"));
    details.append(node("p", defense ? match.opp+" allowed "+format(defense.points)+" PPR/game to "+p.position+
      " across "+defense.games+" completed games ("+format(defense.targets)+" targets and "+format(defense.carries)+
      " carries/game). This context does not change the ranking." : match ? "Comparable defense-versus-position scoring is unavailable for this position." : "No Week 9 matchup for this roster team."));
    details.append(node("p",p.history.length<4 ? "Limited sample. Missing appearances and byes contribute no denominator." :
      "Four qualifying appearances. Historical workload and scoring describe this sample.",{class:"note"}));
  }
  return details;
}

function show() {
  const scoped = eligible();
  if (!scoped.some(p => p.id === selected)) selected = scoped[0]?.id;
  for (const button of buttons.children) button.setAttribute("aria-pressed",String(button.dataset.position===position));
  if (!selected) {
    picker?.replaceChildren();
    if (picker) picker.disabled=true;
    output.replaceChildren(node("p","DST is out of scope. The public input set does not qualify the full DEN Fantasy team-defense scoring ledger.",{class:"note"}));
    return;
  }
  const active = scoped.find(p => p.id === selected);
  if (picker) {
    picker.disabled=false;
    picker.replaceChildren(...scoped.map(p => node("option",p.name+" · "+p.team,{value:p.id})));
    picker.value=selected;
    output.replaceChildren(context(active));
    return;
  }
  const board = node("section",undefined,{class:"panel board","aria-label":"Position ranking"});
  board.append(node("h2", position+" board"));
  let priorBand;
  for (const player of scoped) {
    const rank = rankOf(player);
    const band = rank <= 10 ? "Ranks 1–10" : rank <= 25 ? "Ranks 11–25" : "Ranks 26 and below";
    if (bands?.checked && band !== priorBand) {
      board.append(node("h3",band,{class:"label"}));
      priorBand=band;
    }
    const button = node("button",undefined,{class:"player",type:"button","aria-pressed":String(player.id===selected),"data-player":player.id});
    const who = node("span","#"+rankOf(player)+" "+player.name);
    who.append(node("small",player.team+" · "+player.history.length+" GP"+(player.history.length<4?" · limited":"")));
    button.append(who,node("span",format(player.baseline),{class:"badge"}));
    button.addEventListener("click", () => {
      selected=player.id;
      for (const item of board.querySelectorAll("button")) item.setAttribute("aria-pressed",String(item===button));
      output.lastElementChild.replaceWith(context(player));
    });
    board.append(button);
  }
  output.replaceChildren(board,context(active));
}

if (buttons) {
  positions.filter(p => mode==="rankings" || p!=="DST").forEach(pos => {
    const button = node("button",pos,{type:"button","data-position":pos});
    button.addEventListener("click",()=>{position=pos;show();});
    buttons.append(button);
  });
  if (picker) picker.addEventListener("change",()=>{selected=picker.value;show();});
  if (bands) bands.addEventListener("change",show);
  show();
}

const phases = document.getElementById("phases");
if (phases) {
  for (const button of phases.querySelectorAll("button")) button.addEventListener("click",() => {
    for (const phase of phases.querySelectorAll("button")) {
      const current = phase===button;
      phase.setAttribute("aria-pressed",String(current));
      document.getElementById(phase.dataset.phase).hidden=!current;
    }
  });
}
