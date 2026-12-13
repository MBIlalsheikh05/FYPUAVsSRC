"""Backend tests: REST round-trip and a live websocket run.

Run from the repository root:
    venv\\Scripts\\python.exe tests\\test_backend.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from src.backend.app import app  # noqa: E402

TEST_SCENARIO = {
    "name": "ZZ backend test",
    "mode": "timeline",
    "phases": [
        {"duration_ticks": 20, "condition": "benign"},
        {"duration_ticks": 20, "condition": "constant_jammer_gaussian_25db.csv"},
    ],
}


def main():
    with TestClient(app) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert len(client.get("/api/recordings").json()) == 20
        agents = client.get("/api/agents").json()
        assert [a["status"] for a in agents] == ["ONLINE"] * 4
        print("PASS health / recordings / agents")

        scenarios = client.get("/api/scenarios").json()
        assert sum(s["preset"] for s in scenarios) == 13
        assert client.put("/api/scenarios/clean-patrol",
                          json={**TEST_SCENARIO, "name": "x"}).status_code == 403
        print("PASS presets listed and read-only")

        bad = client.post("/api/scenarios", json={**TEST_SCENARIO, "phases": [
            {"duration_ticks": 5, "condition": "nope.csv"}]})
        assert bad.status_code == 400, bad.text
        created = client.post("/api/scenarios", json=TEST_SCENARIO)
        assert created.status_code == 201, created.text
        sid = created.json()["id"]
        updated = client.put(f"/api/scenarios/{sid}", json={**TEST_SCENARIO, "description": "edited"})
        assert updated.json()["description"] == "edited"
        assert client.post("/api/scenarios/validate", json=TEST_SCENARIO).json()["total_ticks"] == 40
        print(f"PASS create / update / validate ({sid})")

        with client.websocket_connect("/ws/run") as ws:
            ws.send_json({"action": "start", "scenario_id": sid, "speed": 1000})
            init = ws.receive_json()
            assert init["type"] == "init" and init["total_ticks"] == 40
            ticks = []
            while True:
                msg = ws.receive_json()
                if msg["type"] == "report":
                    report = msg
                    break
                ticks.append(msg)
        assert len(ticks) == 40
        assert ticks[25]["condition"]["kind"] == "jamming"
        assert ticks[25]["agents"]["agent4"]["status"] == "ONLINE"
        assert ticks[25]["decision"]["action"] and "flight" in ticks[25]
        assert report["decision"] is not None
        assert ticks[25]["agents"]["agent2"]["output"]["nav_mode"] == "GPS/INS"
        assert report["completed"] and len(report["episodes"]) == 1
        print(f"PASS websocket run: {len(ticks)} ticks, detection={report['jamming']['detection_rate']:.2f}, "
              f"false alarms={report['benign']['false_alarm_rate']:.2f}")

        assert client.delete(f"/api/scenarios/{sid}").status_code == 200
        assert client.get(f"/api/scenarios/{sid}").status_code == 404
        print("PASS delete")

    print("\nAll backend tests passed.")


if __name__ == "__main__":
    main()
