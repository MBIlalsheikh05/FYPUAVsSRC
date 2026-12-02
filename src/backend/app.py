"""Operations console backend (FastAPI).

Run from the repository root with the project venv:
    venv\\Scripts\\python.exe -m src.backend.app
then open http://localhost:8000
"""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from src.orchestration.agents import default_agents
from src.orchestration.orchestrator import Orchestrator
from src.simulation.engine import SimulationEngine
from src.simulation.recordings import get_store
from src.simulation.scenario import AREA_KM, Scenario, slugify, validate_recordings

ROOT = Path(__file__).resolve().parents[2]
SCENARIO_DIR = ROOT / "scenarios"
FRONTEND_DIR = ROOT / "frontend"
SPEEDS = [1, 2, 5, 10, 25, 50]

STATE = {}


@asynccontextmanager
async def lifespan(app):
    print("Loading recordings and agents ...")
    STATE["store"] = await asyncio.to_thread(get_store)
    STATE["agents"] = await asyncio.to_thread(default_agents)
    detector = next(a for a in STATE["agents"] if a.id == "agent1").agent
    STATE["benign_level"] = detector.metadata["training"]["filter_noise_threshold_dbm"]
    STATE["decision_threshold"] = detector.threshold
    print("Ready: http://localhost:8000")
    yield


app = FastAPI(title="UAV Anti-Jamming Operations Console", lifespan=lifespan)


@app.middleware("http")
async def no_cache(request, call_next):
    # Always revalidate the console files so an updated UI is never served stale.
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


# --------------------------------------------------------------- scenarios ---
def _path(scenario_id):
    if slugify(scenario_id) != scenario_id:
        raise HTTPException(400, "Invalid scenario id.")
    return SCENARIO_DIR / f"{scenario_id}.json"


def _load(scenario_id):
    path = _path(scenario_id)
    if not path.exists():
        raise HTTPException(404, f"Scenario '{scenario_id}' not found.")
    return Scenario(**json.loads(path.read_text(encoding="utf-8")))


def _save(scenario):
    try:
        validate_recordings(scenario, STATE["store"])
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    _path(scenario.id).write_text(scenario.model_dump_json(indent=2), encoding="utf-8")
    return scenario


def _summary(s):
    return {
        "id": s.id, "name": s.name, "mode": s.mode, "preset": s.preset,
        "description": s.description, "jammers": len(s.jammers), "phases": len(s.phases),
        "waypoints": len(s.waypoints),
    }


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/config")
def config():
    return {
        "area_km": AREA_KM,
        "speeds": SPEEDS,
        "benign_level_dbm": STATE["benign_level"],
        "decision_threshold": STATE["decision_threshold"],
    }


@app.get("/api/recordings")
def recordings():
    return STATE["store"].catalogue()


@app.get("/api/agents")
def agents():
    return [a.info() for a in STATE["agents"]]


@app.get("/api/scenarios")
def list_scenarios():
    items = [_load(p.stem) for p in sorted(SCENARIO_DIR.glob("*.json"))]
    items.sort(key=lambda s: (not s.preset, s.name.lower()))
    return [_summary(s) for s in items]


@app.get("/api/scenarios/{scenario_id}")
def get_scenario(scenario_id: str):
    return _load(scenario_id)


@app.post("/api/scenarios/validate")
def validate_scenario(scenario: Scenario):
    try:
        validate_recordings(scenario, STATE["store"])
    except ValueError as error:
        return {"valid": False, "error": str(error)}
    engine = SimulationEngine(scenario, STATE["store"], Orchestrator(STATE["agents"]), STATE["benign_level"])
    return {"valid": True, "total_ticks": engine.total_ticks,
            "duration_s": engine.total_ticks * scenario.tick_seconds}


@app.post("/api/scenarios", status_code=201)
def create_scenario(scenario: Scenario):
    base = slugify(scenario.name)
    scenario_id, n = base, 2
    while (SCENARIO_DIR / f"{scenario_id}.json").exists():
        scenario_id, n = f"{base}-{n}", n + 1
    scenario.id, scenario.preset = scenario_id, False
    return _save(scenario)


@app.put("/api/scenarios/{scenario_id}")
def update_scenario(scenario_id: str, scenario: Scenario):
    if _load(scenario_id).preset:
        raise HTTPException(403, "Built-in presets are read-only. Use 'Save as' to make a copy.")
    scenario.id, scenario.preset = scenario_id, False
    return _save(scenario)


@app.delete("/api/scenarios/{scenario_id}")
def delete_scenario(scenario_id: str):
    if _load(scenario_id).preset:
        raise HTTPException(403, "Built-in presets cannot be deleted.")
    _path(scenario_id).unlink()
    return {"deleted": scenario_id}


# --------------------------------------------------------------- live run ---
@app.websocket("/ws/run")
async def run_socket(ws: WebSocket):
    await ws.accept()
    control = {"speed": 5, "stop": False}
    running = asyncio.Event()
    running.set()
    task = None

    async def send(payload):
        await ws.send_text(json.dumps(payload, default=float))

    async def run(scenario):
        orchestrator = Orchestrator(STATE["agents"])
        engine = SimulationEngine(scenario, STATE["store"], orchestrator, STATE["benign_level"])
        await send({"type": "init", "scenario": scenario.model_dump(), "agents": orchestrator.board(),
                    "total_ticks": engine.total_ticks, "start_rows": engine.start_rows})
        ticks = engine.ticks()
        while not control["stop"]:
            await running.wait()
            if control["stop"]:
                break
            started = time.perf_counter()
            tick = await asyncio.to_thread(next, ticks, None)
            if tick is None:
                break
            await send(tick)
            interval = scenario.tick_seconds / control["speed"]
            await asyncio.sleep(max(0.0, interval - (time.perf_counter() - started)))
        await send({"type": "report", **engine.final_report()})

    try:
        while True:
            message = await ws.receive_json()
            action = message.get("action")

            if action == "start":
                if task and not task.done():
                    control["stop"] = True
                    running.set()
                    await task
                try:
                    scenario = _load(message["scenario_id"])
                    validate_recordings(scenario, STATE["store"])
                except (HTTPException, ValidationError, ValueError, KeyError) as error:
                    detail = getattr(error, "detail", str(error))
                    await send({"type": "error", "message": f"Cannot start: {detail}"})
                    continue
                control.update(stop=False, speed=float(message.get("speed", control["speed"])))
                running.set()
                task = asyncio.create_task(run(scenario))
            elif action == "pause":
                running.clear()
                await send({"type": "state", "state": "PAUSED"})
            elif action == "resume":
                running.set()
                await send({"type": "state", "state": "RUNNING"})
            elif action == "speed":
                control["speed"] = max(0.1, float(message.get("speed", 1)))
            elif action == "stop":
                control["stop"] = True
                running.set()
    except WebSocketDisconnect:
        pass
    finally:
        control["stop"] = True
        running.set()
        if task:
            task.cancel()


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
 