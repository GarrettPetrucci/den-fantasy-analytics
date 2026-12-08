"use strict";

// Portfolio evidence alongside the original Rankings tier detail.
(() => {
  const fixtureAnalysis = JSON.parse(document.getElementById("portfolio-analysis").textContent);
  const el = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const menu = el("nav");
  menu.className = "portfolio-links";
  menu.setAttribute("aria-label", "Portfolio navigation");
  if (historicalReplay) menu.append(el("strong", "NFL data · Historical Week 9"));
  else menu.append(el("strong", "Synthetic product walkthrough"));
  const historicalLinks = [
    ["Complete Rankings and Injuries Demo", "../index.html"],
    ["Weekly Performance Charts", "charts.html"],
    ["Historical injury archive", "injuries.html"],
    ["AFC West synthetic report gallery", "../afc-west.html"],
    ["Data attribution", "sources.html"],
    ["Player photo credits", "photo-credits.html"],
    ["Apache Airflow and PostgreSQL", "../engineering/index.html#airflow"],
    ["Complete Engineering Walkthrough", "../engineering/index.html"],
  ];
  const syntheticLinks = [
    ["Performance charts", "charts/index.html"],
    ["AFC West visuals", "afc-west.html"],
    ["Source comparison CSV", "data/consensus/source_comparison.csv"],
    ["Publication verification", "data/fixture-run.json"],
  ];
  for (const [label, target] of historicalReplay ? historicalLinks : syntheticLinks) {
    const link = el("a", label);
    link.href = target;
    menu.append(link);
  }
  document.querySelector("header").append(menu);
  const analysis = document.getElementById("tier-analysis");
  if (!analysis) return;
  let displayed = null;
  const panel = el("section");
  panel.className = "portfolio-evidence";
  panel.id = "fixture-player-analysis";
  function populate(id, title, rows, entity) {
    const target = document.getElementById(id);
    if (!target || target.firstElementChild?.dataset.fixtureEntity === entity) return;
    const table = comparison(title, rows);
    table.dataset.fixtureEntity = entity;
    table.className = "portfolio-evidence";
    target.replaceChildren(table);
  }
  function comparison(title, rows) {
    const section = el("section");
    section.append(el("h3", title));
    if (!rows.length) {
      section.append(el("p", "No eligible comparison matches this position and exact set of weeks."));
      return section;
    }
    const table = el("table");
    const head = table.createTHead().insertRow();
    for (const heading of ["Player", "Weeks", historicalReplay ? "Points/G" : "PPR/G", "Targets/G", "Carries/G"]) {
      const th = el("th", heading);
      th.scope = "col";
      head.append(th);
    }
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      for (const text of [row.name, row.weeks.join(", "), row.ppr, row.targets, row.carries]) {
        tr.insertCell().textContent = text;
      }
    }
    section.append(table);
    return section;
  }
  function paint() {
    const selected = window.denTier?.selectedPlayers?.()[0];
    const evidence = selected && fixtureAnalysis[selected.entity_id];
    if (!evidence) {
      panel.remove();
      displayed = null;
      return;
    }
    populate("team69-body", "Teammates · matched appearances", evidence.team, selected.entity_id);
    populate("nfl69-body", historicalReplay ? "NFL position · matching observed weeks" :
             "NFL position · fictional comparison cohort", evidence.peers, selected.entity_id);
    if (panel.isConnected && displayed === selected.entity_id) return;
    displayed = selected.entity_id;
    panel.replaceChildren(el("p", historicalReplay ? "OBSERVED HISTORICAL EVIDENCE · DESCRIPTIVE ONLY" :
                            "FICTIONAL EVIDENCE · DETERMINISTIC DEMO"));
    for (const [heading, value] of [["PROS", evidence.pros], ["CONS", evidence.cons],
                                  ["OVERALL OUTLOOK", evidence.outlook]]) {
      panel.append(el("h3", heading), el("p", value));
    }
    const m = evidence.matchup;
    panel.append(el("h3", "Defensive matchup"),
                 el("p", m ? m.opponent + " allowed " + m.ppr + " PPR/G, " + m.targets + " targets/G and " +
                     m.carries + " carries/G to this position across " + m.games +
                     (historicalReplay ? " completed games in Weeks 5–8." : " fictional games.")
                     : "No qualified defensive evidence for this player and opponent."));
    analysis.prepend(panel);
  }
  new MutationObserver(paint).observe(analysis, {childList: true, subtree: true});
  const adjacent = document.getElementById("tier-adjacent");
  if (adjacent) new MutationObserver(paint).observe(adjacent, {childList: true, subtree: true});
  paint();
})();
