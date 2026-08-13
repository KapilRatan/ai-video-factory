"""
Shared data contracts for the AI Video Factory pipeline.

Every module communicates ONLY through these models (or models that extend
them in their own package). No module should reach into another module's
internals — if module B needs something from module A, A must expose it
here or via factory.storage.

These models are the literal implementation of the schemas described in
ARCHITECTURE.md section 2. Keep them in sync.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def content_hash(obj: BaseModel) -> str:
    """Deterministic hash of a contract's content, used for caching and
    for detecting whether a regeneration actually changed anything."""
    payload = obj.model_dump_json(exclude={"created_at", "id"}, exclude_none=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Project-level config
# ---------------------------------------------------------------------------

class VisualStyle(str, Enum):
    EXPLAINER_2D = "explainer_2d"          # rigged procedural characters, flat design
    WHITEBOARD = "whiteboard"
    DIAGRAM_MINIMAL = "diagram_minimal"    # no characters, pure diagram/data animation
    AI_ILLUSTRATED = "ai_illustrated"      # AI-generated character/environment art


class ProjectConfig(BaseModel):
    project_id: str = Field(default_factory=lambda: new_id("proj"))
    topic: str
    audience: str = "general"
    duration_target_s: int = 600
    language: str = "en"
    voice_id: str
    visual_style: VisualStyle = VisualStyle.EXPLAINER_2D
    created_at: float = Field(default_factory=time.time)


# ---------------------------------------------------------------------------
# content_intel outputs
# ---------------------------------------------------------------------------

class LessonPlan(BaseModel):
    project_id: str
    learning_objectives: list[str]
    outline: list[str]


class ScriptScene(BaseModel):
    scene_id: str = Field(default_factory=lambda: new_id("scene"))
    order: int
    narration_text: str
    learning_goal: str
    key_concepts: list[str] = Field(default_factory=list)
    suggested_duration_s: float
    locked: bool = False


class Script(BaseModel):
    project_id: str
    scenes: list[ScriptScene]
    version: int = 1


# ---------------------------------------------------------------------------
# visual_intel outputs
# ---------------------------------------------------------------------------

class AnimationStrategy(str, Enum):
    PROCEDURAL_DIAGRAM = "procedural_diagram"
    PROCEDURAL_EQUATION = "procedural_equation"
    PROCEDURAL_ALGORITHM = "procedural_algorithm"
    PROCEDURAL_DATAFLOW = "procedural_dataflow"
    AI_CHARACTER_SCENE = "ai_character_scene"
    AI_ENVIRONMENT_SCENE = "ai_environment_scene"
    HYBRID_COMPOSITE = "hybrid_composite"


class SceneVisualBrief(BaseModel):
    scene_id: str
    animation_strategy: AnimationStrategy
    subject_type: str
    required_characters: list[str] = Field(default_factory=list)
    required_diagrams: list[str] = Field(default_factory=list)
    environment: Optional[str] = None
    emphasis_points: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# asset_gen outputs
# ---------------------------------------------------------------------------

class StyleLocks(BaseModel):
    palette: list[str] = Field(default_factory=list)
    proportions: str = "default"
    clothing: str = "default"
    art_style_ref_ids: list[str] = Field(default_factory=list)


class CharacterIdentity(BaseModel):
    character_id: str = Field(default_factory=lambda: new_id("char"))
    name: str
    description: str
    style_locks: StyleLocks = Field(default_factory=StyleLocks)
    reference_image_refs: list[str] = Field(default_factory=list)
    rig_ref: Optional[str] = None  # populated once a 2D skeleton rig exists


class AssetType(str, Enum):
    CHARACTER_SHEET = "character_sheet"
    CHARACTER_RIG = "character_rig"
    ENVIRONMENT = "environment"
    DIAGRAM_TEMPLATE = "diagram_template"
    ICON = "icon"


class AssetBundle(BaseModel):
    asset_id: str = Field(default_factory=lambda: new_id("asset"))
    type: AssetType
    file_ref: str
    character_id: Optional[str] = None
    version: int = 1


# ---------------------------------------------------------------------------
# anim_planning output — THE central contract (your "Animation Spec")
# ---------------------------------------------------------------------------

class CharacterPlacement(BaseModel):
    character_id: str
    initial_pose: str
    final_pose: str


class ObjectState(BaseModel):
    object_id: str
    type: str
    initial_state: dict[str, Any] = Field(default_factory=dict)
    final_state: dict[str, Any] = Field(default_factory=dict)


class ObjectRelationship(BaseModel):
    a: str
    b: str
    relation: str


class ActionEvent(BaseModel):
    actor: str
    action: str
    target: Optional[str] = None
    start_t: float
    end_t: float


class ExpressionEvent(BaseModel):
    actor: str
    expression: str
    start_t: float
    end_t: float


class CameraMovement(BaseModel):
    type: str  # pan | zoom | dolly | static
    start_t: float
    end_t: float
    frm: dict[str, float] = Field(default_factory=dict, alias="from")
    to: dict[str, float] = Field(default_factory=dict)

    class Config:
        populate_by_name = True


class SequenceStep(BaseModel):
    step: int
    start_t: float


class NarrationSyncPoint(BaseModel):
    word_index: int
    t: float
    event: str


class VisualEmphasis(BaseModel):
    target: str
    t: float
    type: str  # highlight | zoom_in | glow | shake


class Label(BaseModel):
    text: str
    anchor: str
    t_in: float
    t_out: float


class Transitions(BaseModel):
    in_: str = Field("cut", alias="in")
    out: str = "cut"

    class Config:
        populate_by_name = True


class SafeAreas(BaseModel):
    aspect_16_9: dict[str, float] = Field(default_factory=dict)
    aspect_9_16: dict[str, float] = Field(default_factory=dict)


class ContinuityRequirements(BaseModel):
    character_state_carry_in: dict[str, str] = Field(default_factory=dict)
    must_match_prev_scene: bool = False


class AnimationSpec(BaseModel):
    """The deterministic, machine-readable spec anim_render consumes.
    Regenerating a scene with the same inputs + seed must reproduce the
    same AnimationSpec (barring explicit creator edits)."""

    scene_id: str
    spec_version: int = 1
    seed: int
    characters: list[CharacterPlacement] = Field(default_factory=list)
    objects: list[ObjectState] = Field(default_factory=list)
    environment_ref: Optional[str] = None
    object_relationships: list[ObjectRelationship] = Field(default_factory=list)
    actions: list[ActionEvent] = Field(default_factory=list)
    expressions: list[ExpressionEvent] = Field(default_factory=list)
    camera_movements: list[CameraMovement] = Field(default_factory=list)
    duration_s: float
    sequencing: list[SequenceStep] = Field(default_factory=list)
    narration_sync_points: list[NarrationSyncPoint] = Field(default_factory=list)
    transitions: Transitions = Field(default_factory=Transitions)
    visual_emphasis: list[VisualEmphasis] = Field(default_factory=list)
    labels: list[Label] = Field(default_factory=list)
    safe_areas: SafeAreas = Field(default_factory=SafeAreas)
    asset_dependencies: list[str] = Field(default_factory=list)
    continuity: ContinuityRequirements = Field(default_factory=ContinuityRequirements)

    def spec_hash(self) -> str:
        return content_hash(self)


# ---------------------------------------------------------------------------
# tts / audio_align outputs
# ---------------------------------------------------------------------------

class WordTimestamp(BaseModel):
    word: str
    start_s: float
    end_s: float


class NarrationAudio(BaseModel):
    scene_id: str
    file_ref: str
    duration_s_measured: float  # AUTHORITATIVE timing source, never estimated
    word_timestamps: list[WordTimestamp] = Field(default_factory=list)
    voice_id: str
    provider: str


# ---------------------------------------------------------------------------
# qa outputs
# ---------------------------------------------------------------------------

class QASeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    BLOCKING = "blocking"


class QAResult(BaseModel):
    scene_id: Optional[str] = None
    gate: str
    passed: bool
    severity: QASeverity
    detail: str = ""


# ---------------------------------------------------------------------------
# rendered scene / export
# ---------------------------------------------------------------------------

class RenderedScene(BaseModel):
    scene_id: str
    video_file_ref: str
    duration_s: float
    spec_hash: str
    qa_results: list[QAResult] = Field(default_factory=list)


class ExportPackage(BaseModel):
    project_id: str
    mp4_16x9_ref: Optional[str] = None
    mp4_9x16_ref: Optional[str] = None
    srt_ref: Optional[str] = None
    vtt_ref: Optional[str] = None
    thumbnail_ref: Optional[str] = None
    title_suggestions: list[str] = Field(default_factory=list)
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    chapters: list[dict[str, Any]] = Field(default_factory=list)
    shorts_refs: list[str] = Field(default_factory=list)
    manifest_ref: Optional[str] = None
