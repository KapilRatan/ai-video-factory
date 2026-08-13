"""Animation Planning Engine (ARCHITECTURE.md's `anim_planning` module).

Converts a SceneVisualBrief (what visual_intel decided the scene needs)
plus the measured narration duration into a full AnimationSpec -- the
deterministic, machine-readable contract anim_render consumes.

In the full system, visual_intel and the higher-level scene composition
decisions are LLM-driven. This module's job is specifically the
*deterministic* translation from "here's the brief and the timing" to
"here are exact node positions, camera keyframes, and sync points" --
that translation should NOT depend on an LLM, precisely so regeneration
is reproducible (ARCHITECTURE.md section 3).

Current template: character walks in, points across the sequence of key
concepts one at a time in sync with narration_sync_points spaced evenly
across the measured duration, camera pushes in on each. This covers the
PROCEDURAL_DIAGRAM / PROCEDURAL_DATAFLOW / PROCEDURAL_ALGORITHM
strategies generically. AI_CHARACTER_SCENE / HYBRID_COMPOSITE strategies
are out of scope for this module until factory.asset_gen + AI render
adapters exist (next milestone after this one).
"""

from __future__ import annotations

from factory.core.contracts import (
    ActionEvent,
    AnimationSpec,
    AnimationStrategy,
    CameraMovement,
    CharacterPlacement,
    ContinuityRequirements,
    Label,
    NarrationSyncPoint,
    ObjectState,
    ObjectRelationship,
    SafeAreas,
    SceneVisualBrief,
    SequenceStep,
    Transitions,
    VisualEmphasis,
)

SUPPORTED_STRATEGIES = {
    AnimationStrategy.PROCEDURAL_DIAGRAM,
    AnimationStrategy.PROCEDURAL_DATAFLOW,
    AnimationStrategy.PROCEDURAL_ALGORITHM,
}

# Layout constants (canvas coordinate space -- see RenderConfig in anim_render)
GROUND_Y = 640.0
CHAR_WALK_START_X = 220.0
CHAR_WALK_END_X = 560.0
DIAGRAM_ORIGIN_X = 760.0
DIAGRAM_ORIGIN_Y = 520.0
NODE_GAP = 220.0


def build_animation_spec(brief: SceneVisualBrief, character_id: str,
                          measured_duration_s: float, seed: int = 0) -> AnimationSpec:
    if brief.animation_strategy not in SUPPORTED_STRATEGIES:
        raise NotImplementedError(
            f"anim_planning template for {brief.animation_strategy} not yet implemented "
            f"(needs factory.asset_gen + AI render adapters, next milestone)."
        )

    concepts = brief.required_diagrams or brief.emphasis_points or ["Concept"]
    n = len(concepts)

    walk_dur = min(2.2, measured_duration_s * 0.2)
    remaining = max(0.5, measured_duration_s - walk_dur)
    per_concept = remaining / n

    actions = [
        ActionEvent(actor=character_id, action="walk_to", target="mark_1",
                    start_t=0.0, end_t=walk_dur),
    ]
    objects = []
    relationships = []
    camera_movements = []
    sequencing = []
    sync_points = []
    visual_emphasis = []
    labels = []

    # establishing camera, then push in on each concept in turn
    camera_movements.append(CameraMovement(type="static", start_t=0.0, end_t=walk_dur,
                                            **{"from": {"cx": 900, "cy": 520, "half_w": 850},
                                               "to": {"cx": 900, "cy": 520, "half_w": 850}}))

    for i, concept in enumerate(concepts):
        node_id = f"step_{i}"
        t_in = walk_dur + i * per_concept
        t_out = walk_dur + (i + 1) * per_concept
        x = DIAGRAM_ORIGIN_X + i * NODE_GAP

        objects.append(ObjectState(
            object_id=node_id, type="diagram_node",
            initial_state={"x": x, "y": DIAGRAM_ORIGIN_Y, "label": concept},
            final_state={"x": x, "y": DIAGRAM_ORIGIN_Y, "label": concept},
        ))
        if i > 0:
            relationships.append(ObjectRelationship(a=f"step_{i-1}", b=node_id, relation="flows_to"))

        actions.append(ActionEvent(actor=character_id, action="point_at", target=node_id,
                                    start_t=t_in, end_t=min(t_in + 0.9, t_out)))
        visual_emphasis.append(VisualEmphasis(target=node_id, t=t_in, type="highlight"))
        labels.append(Label(text=concept, anchor=f"{node_id}.right", t_in=t_in, t_out=measured_duration_s))
        camera_movements.append(CameraMovement(
            type="zoom", start_t=t_in, end_t=min(t_in + 0.7, t_out),
            **{"from": {"cx": 900, "cy": 520, "half_w": 850},
               "to": {"cx": x - 20, "cy": DIAGRAM_ORIGIN_Y, "half_w": 420}},
        ))
        sequencing.append(SequenceStep(step=i + 1, start_t=t_in))
        # evenly-spaced placeholder sync points; once real word_timestamps
        # (from tts) are available upstream, replace with actual word
        # indices matching each concept's first mention.
        sync_points.append(NarrationSyncPoint(word_index=i, t=t_in, event=f"point_at:{node_id}"))

    spec = AnimationSpec(
        scene_id=brief.scene_id,
        seed=seed,
        characters=[CharacterPlacement(character_id=character_id,
                                        initial_pose="offscreen_left", final_pose="pointing")],
        objects=objects,
        environment_ref=brief.environment,
        object_relationships=relationships,
        actions=actions,
        expressions=[],
        camera_movements=camera_movements,
        duration_s=measured_duration_s,
        sequencing=sequencing,
        narration_sync_points=sync_points,
        transitions=Transitions(),
        visual_emphasis=visual_emphasis,
        labels=labels,
        safe_areas=SafeAreas(aspect_16_9={"top": 0.05, "bottom": 0.05, "left": 0.05, "right": 0.05},
                              aspect_9_16={"top": 0.08, "bottom": 0.12, "left": 0.05, "right": 0.05}),
        asset_dependencies=[character_id] + [o.object_id for o in objects],
        continuity=ContinuityRequirements(),
    )
    return spec
