"use strict";

const phases = document.getElementById("phases");
for (const button of phases.querySelectorAll("button")) {
  button.addEventListener("click", () => {
    for (const phase of phases.querySelectorAll("button")) {
      const current = phase === button;
      phase.setAttribute("aria-pressed", String(current));
      document.getElementById(phase.dataset.phase).hidden = !current;
    }
  });
}
