"""Scenario definitions for the operations console.

Coordinates are kilometres on a notional local grid (origin bottom-left),
not real geography.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

AREA_KM = (30.0, 20.0)  # width, height of the operating area


class Point(BaseModel):
    x: float = Field(ge=0, le=AREA_KM[0])
    y: float = Field(ge=0, le=AREA_KM[1])


class Jammer(BaseModel):
    id: str = Field(min_length=1, max_length=24)
    label: str = Field(default="", max_length=60)
    x: float = Field(ge=0, le=AREA_KM[0])
    y: float = Field(ge=0, le=AREA_KM[1])
    radius_km: float = Field(gt=0, le=15)
    recording: str
    # Row of the recording where replay starts. None = random point chosen
    # reproducibly from the scenario seed (meeting the jammer at an
    # arbitrary moment of its operation).
    start_row: int | None = Field(default=None, ge=0)
    # Effects: the comm link (replayed JamShield data) and/or GPS.
    jams_comm: bool = True
    jams_gps: bool = False
    gps_radius_km: float | None = Field(default=None, gt=0, le=25)  # None = radius_km
    # 915 MHz behaviour of the comm jammer. "auto" = by family:
    # constant -> partial-band, random -> random_hop, reactive -> follower.
    rf_mode: Literal["auto", "partial", "random_hop", "follower", "barrage"] = "auto"
    coverage: float | None = Field(default=None, gt=0, le=1)  # fraction of the 50 channels

    @model_validator(mode="after")
    def _check_effect(self):
        if not (self.jams_comm or self.jams_gps):
            raise ValueError(f"Jammer {self.id} must jam the comm link, GPS, or both.")
        return self

    @property
    def gps_radius(self):
        return self.gps_radius_km or self.radius_km


class Phase(BaseModel):
    duration_ticks: int = Field(gt=0, le=20000)
    condition: str  # "benign" or a jamming recording id (comm link)
    start_row: int | None = Field(default=None, ge=0)
    gps_jammed: bool = False
    rf_mode: Literal["auto", "partial", "random_hop", "follower", "barrage"] = "auto"


class DecisionSettings(BaseModel):
    """Agent 4 settings. 'active': its HOLD / RTB commands fly the UAV;
    'advisory': it decides and explains, but the UAV keeps flying the plan."""
    hold_timeout_s: float = Field(default=30.0, ge=5, le=600)
    control: Literal["active", "advisory"] = "active"


class Scenario(BaseModel):
    id: str = Field(default="", max_length=64)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=400)
    mode: Literal["map", "timeline"]
    preset: bool = False

    tick_seconds: float = Field(default=1.0, gt=0, le=60)
    seed: int = Field(default=42, ge=0, le=1_000_000)
    benign_recording: str = "data_benign_1.csv"
    max_ticks: int = Field(default=6000, gt=0, le=50000)

    gcs: Point = Point(x=3, y=10)
    uav_speed_kmh: float = Field(default=120, gt=0, le=600)
    waypoints: list[Point] = Field(default_factory=list)
    jammers: list[Jammer] = Field(default_factory=list)

    phases: list[Phase] = Field(default_factory=list)
    loiter: Point = Point(x=15, y=10)
    loiter_radius_km: float = Field(default=3.0, gt=0, le=10)

    decision: DecisionSettings = DecisionSettings()

    @model_validator(mode="after")
    def _check_mode(self):
        if self.mode == "map" and len(self.waypoints) < 2:
            raise ValueError("A map scenario needs at least 2 waypoints.")
        if self.mode == "timeline" and not self.phases:
            raise ValueError("A timeline scenario needs at least 1 phase.")
        ids = [j.id for j in self.jammers]
        if len(ids) != len(set(ids)):
            raise ValueError("Jammer ids must be unique.")
        return self


def slugify(text):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "scenario"


def validate_recordings(scenario, store):
    """Check every referenced recording exists and has the right type."""
    from src.simulation.recordings import BENIGN, scenario_family

    problems = []
    if scenario.benign_recording not in store or scenario_family(scenario.benign_recording) != BENIGN:
        problems.append(f"Benign recording '{scenario.benign_recording}' is not a benign recording.")

    for jammer in scenario.jammers:
        if jammer.recording not in store or scenario_family(jammer.recording) == BENIGN:
            problems.append(f"Jammer {jammer.id}: '{jammer.recording}' is not a jamming recording.")

    for i, phase in enumerate(scenario.phases, start=1):
        if phase.condition != BENIGN and (
            phase.condition not in store or scenario_family(phase.condition) == BENIGN
        ):
            problems.append(f"Phase {i}: unknown condition '{phase.condition}'.")

    if problems:
        raise ValueError(" ".join(problems))
