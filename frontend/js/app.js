// Console bootstrap: load reference data, create views, switch tabs, run clocks.
import { api, toast } from "./api.js";
import { ScenarioBuilder } from "./builder.js";
import { OperationsView } from "./ops.js";

const $ = (id) => document.getElementById(id);

function showView(name) {
  for (const tab of document.querySelectorAll(".tab")) tab.classList.toggle("active", tab.dataset.view === name);
  $("view-ops").classList.toggle("hidden", name !== "ops");
  $("view-builder").classList.toggle("hidden", name !== "builder");
  window.dispatchEvent(new Event("resize"));
}

function tickLocalClock() {
  $("local-clock").textContent = new Date().toLocaleTimeString("en-GB", { hour12: false });
}

async function main() {
  tickLocalClock();
  setInterval(tickLocalClock, 1000);

  let config, recordingList, agents;
  try {
    [config, recordingList, agents] = await Promise.all([api("/api/config"), api("/api/recordings"), api("/api/agents")]);
  } catch (err) {
    toast(`Cannot reach backend: ${err.message}`, true);
    return;
  }
  const recordings = Object.fromEntries(recordingList.map((r) => [r.id, r]));
  const ctx = { config, recordings, recordingList, agents };

  const ops = new OperationsView(ctx);
  await ops.loadScenarioList(new URLSearchParams(location.search).get("scenario"));

  const builder = new ScenarioBuilder(ctx, {
    onSaved: (id) => ops.loadScenarioList(id || ops.scenario?.id),
    onRun: async (id) => {
      showView("ops");
      await ops.loadScenarioList(id);
      ops.start();
    },
  });
  await builder.refreshList();

  for (const tab of document.querySelectorAll(".tab")) tab.addEventListener("click", () => showView(tab.dataset.view));
  if (location.hash === "#builder") showView("builder");

  window.consoleApp = { ops, builder, showView }; // handy for debugging / demos
}

main();
