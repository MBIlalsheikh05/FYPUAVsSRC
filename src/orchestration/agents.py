"""Agent adapters: one common interface for every agent in the orchestration.

Agents 1-3 are implemented. Agent 4 is an OFFLINE adapter: it reports
their status and return no output. When a real agent is built, it gets an
adapter with the same interface and the orchestrator does not change.
"""

import time

import numpy as np

ONLINE = "ONLINE"
OFFLINE = "OFFLINE"


class AgentAdapter:
    id = ""
    name = ""
    role = ""
    version = ""
    description = ""
    status = OFFLINE

    def step(self, context):
        """Return this agent's output dict for one tick, or None."""
        raise NotImplementedError

    def spawn(self):
        """Instance for a new run. Stateless agents share one instance."""
        return self

    def info(self):
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            "version": self.version,
            "description": self.description,
            "status": self.status,
        }


class JammerDetectionAdapter(AgentAdapter):
    id = "agent1"
    name = "Jammer Detection"
    role = "AGENT-1"
    version = "v1 · JamShield proxy"
    description = "Classifies each link poll as benign or jamming from per-antenna noise floor."
    status = ONLINE

    def __init__(self):
        from src.agents.jammer_detection_agent import JammerDetectionAgent

        self.agent = JammerDetectionAgent.load()
        self.feature_columns = self.agent.feature_columns
        model = self.agent.model
        # Real-time path: average the per-tree class probabilities directly,
        # exactly as RandomForestClassifier.predict_proba does, without its
        # per-call overhead (~70 ms -> a few ms per poll). Verified to give
        # identical probabilities to predict_proba on all 92,486 rows.
        self._trees = [estimator.tree_ for estimator in model.estimators_]
        self._n_classes = model.n_classes_
        self._attack_index = list(model.classes_).index(1)
        self.step({"link_row": {c: -90.0 for c in self.feature_columns}})  # warm-up

    def _attack_probability(self, x):
        total = 0.0
        for tree in self._trees:
            value = tree.predict(x)
            value = value.reshape(value.shape[0], -1)[:, : self._n_classes]
            total = total + value / value.sum(axis=1, keepdims=True)
        return float((total / len(self._trees))[0, self._attack_index])

    def step(self, context):
        row = context["link_row"]
        start = time.perf_counter()
        x = np.asarray([[row[c] for c in self.feature_columns]], dtype=np.float32)
        p_attack = self._attack_probability(x)
        detected = p_attack >= self.agent.threshold
        latency = 1000 * (time.perf_counter() - start)
        return {
            "attack_detected": bool(detected),
            "predicted_class": self.agent.class_names[1 if detected else 0],
            "attack_probability": round(p_attack, 4),
            "benign_probability": round(1 - p_attack, 4),
            "confidence": round(max(p_attack, 1 - p_attack), 4),
            "latency_ms": round(latency, 2),
        }


class NavigationRecoveryAdapter(AgentAdapter):
    id = "agent2"
    name = "Navigation Recovery"
    role = "AGENT-2"
    version = "v1 · GPS/INS EKF"
    description = "Fuses IMU and GPS; navigates on INS when GPS is jammed; reports uncertainty."
    status = ONLINE

    def __init__(self):
        self.agent = None

    def spawn(self):
        return NavigationRecoveryAdapter()  # filter state is per run

    def step(self, context):
        from src.agents.navigation_recovery import NavigationRecoveryAgent

        if self.agent is None:
            mission = context.get("mission", {})
            self.agent = NavigationRecoveryAgent(initial_position=mission.get("start_m"),
                                                 initial_heading=mission.get("heading_rad"))
        detection = context.get("agent_outputs", {}).get("agent1")
        threat_cue = bool(detection and detection["attack_detected"])
        start = time.perf_counter()
        report = self.agent.step(context.get("imu", []), context.get("gps"), threat_cue, context.get("dt", 1.0))
        report["latency_ms"] = round(1000 * (time.perf_counter() - start), 2)
        return report


class CommunicationRecoveryAdapter(AgentAdapter):
    id = "agent3"
    name = "Secure Communication"
    role = "AGENT-3"
    version = "v1 · 915 MHz link"
    description = "Monitors the 915 MHz telemetry link; adaptive hopping, power and robust modes; re-keying."
    status = ONLINE

    def __init__(self):
        from src.agents.communication_recovery import CommunicationRecoveryAgent

        self.agent = CommunicationRecoveryAgent()

    def spawn(self):
        return CommunicationRecoveryAdapter()  # link state machine is per run

    def step(self, context):
        detection = context.get("agent_outputs", {}).get("agent1")
        threat_cue = bool(detection and detection["attack_detected"])
        start = time.perf_counter()
        report = self.agent.step(context["link915"], threat_cue)
        report["latency_ms"] = round(1000 * (time.perf_counter() - start), 2)
        return report


class OfflineAgent(AgentAdapter):
    status = OFFLINE

    def __init__(self, agent_id, role, name, description):
        self.id = agent_id
        self.role = role
        self.name = name
        self.version = "not implemented"
        self.description = description

    def step(self, context):
        return None


def default_agents():
    return [
        JammerDetectionAdapter(),
        NavigationRecoveryAdapter(),
        CommunicationRecoveryAdapter(),
        OfflineAgent("agent4", "AGENT-4", "Decision & Coordination",
                     "Combines agent outputs and selects the mission response (planned)."),
    ]
