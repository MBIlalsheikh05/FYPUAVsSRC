"""Runs the agents in architecture order and turns their outputs into events.

Order: Agent 1 (detection) -> Agent 2 (navigation) and Agent 3 (communication)
-> Agent 4 (decision). Each later agent receives the earlier outputs in its
context. Offline agents return None and are reported as OFFLINE.
"""

from src.orchestration.agents import ONLINE, default_agents

THREAT_NOMINAL = "NOMINAL"
THREAT_JAMMING = "JAMMING DETECTED"


class Orchestrator:
    def __init__(self, agents=None):
        self.templates = agents if agents is not None else default_agents()
        self.reset()

    def reset(self):
        """Fresh per-run agent instances (stateful agents such as Agent 2 restart)."""
        self.agents = [a.spawn() for a in self.templates]
        self.by_id = {a.id: a for a in self.agents}
        self.alarm = False
        self._last_rec = None

    def board(self):
        return [a.info() for a in self.agents]

    def step(self, context):
        outputs = {}
        events = []

        for agent_id in ("agent1", "agent2", "agent3", "agent4"):
            agent = self.by_id[agent_id]
            output = agent.step({**context, "agent_outputs": outputs}) if agent.status == ONLINE else None
            outputs[agent_id] = output

        detection = outputs.get("agent1")
        alarm = bool(detection and detection["attack_detected"])

        if alarm and not self.alarm:
            events.append({
                "level": "critical", "source": "AGENT-1",
                "message": f"JAMMING ALARM raised · p={detection['attack_probability']:.2f}",
            })
        elif self.alarm and not alarm:
            events.append({
                "level": "good", "source": "AGENT-1",
                "message": "Alarm cleared · link nominal",
            })
        self.alarm = alarm

        navigation = outputs.get("agent2")
        if navigation:
            for e in navigation.pop("events", []):
                events.append({**e, "source": "AGENT-2"})
            rec = navigation.get("recommendation")
            if rec and rec["level"] != self._last_rec:
                if self._last_rec is not None:
                    events.append({"level": {"ok": "good", "caution": "warning"}.get(rec["level"], "critical"),
                                   "source": "AGENT-2", "message": f"Recommendation: {rec['text']}"})
                self._last_rec = rec["level"]

        communication = outputs.get("agent3")
        if communication:  # Agent 3 logs every state change and mitigation itself
            for e in communication.pop("events", []):
                events.append({**e, "source": "AGENT-3"})

        decision_agent = self.by_id["agent4"]
        if decision_agent.status == ONLINE and outputs.get("agent4"):
            decision = outputs["agent4"]
            for e in decision.pop("events", []):
                events.append({**e, "source": "AGENT-4"})
        else:
            decision = {
                "action": None,
                "status": "NO DECISION",
                "reason": "Agent 4 (Decision & Coordination) is offline",
            }

        return {
            "agents": {
                a.id: {"status": a.status, "output": outputs[a.id]} for a in self.agents
            },
            "threat_level": THREAT_JAMMING if alarm else THREAT_NOMINAL,
            "severity": decision.get("severity"),
            "decision": decision,
            "events": events,
        }
