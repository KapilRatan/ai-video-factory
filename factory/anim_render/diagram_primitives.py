"""Procedural diagram primitives -- the deterministic-rendering half of the
visual system (ARCHITECTURE.md section 1). Used directly for
PROCEDURAL_DIAGRAM / PROCEDURAL_DATAFLOW strategies, and as an overlay
layer on top of AI-generated backgrounds for HYBRID_COMPOSITE scenes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from PIL import ImageDraw, ImageFont

from factory.anim_render.easing import clamp01, ease_out_back, interp_keyframes


@dataclass
class Node:
    node_id: str
    x: float
    y: float
    r: float = 22.0
    label: str = ""
    fill: tuple = (255, 255, 255, 255)
    outline: tuple = (66, 133, 244, 255)


@dataclass
class Edge:
    a: str
    b: str
    color: tuple = (180, 180, 180, 255)
    width: int = 2


class FlowDiagram:
    """A generic left-to-right sequence of labeled concept nodes connected
    by arrows -- fits most educational sequences (pipeline stages,
    algorithm steps, process flows) without being ML-specific. This is
    what anim_planning falls back to for any topic it doesn't have a more
    specific diagram template for."""

    def __init__(self, origin_x: float, origin_y: float, concepts: list[str],
                 gap: float = 220.0, node_r: float = 34.0):
        self.nodes: list[Node] = []
        for i, label in enumerate(concepts):
            self.nodes.append(Node(node_id=f"step_{i}", x=origin_x + i * gap, y=origin_y,
                                    r=node_r, label=label))
        self._by_id = {n.node_id: n for n in self.nodes}

    def node(self, node_id: str) -> Node:
        return self._by_id[node_id]

    def draw(self, draw: ImageDraw.ImageDraw, t: float,
              highlight: Optional[dict] = None,
              font_label: Optional[ImageFont.ImageFont] = None,
              font_title: Optional[ImageFont.ImageFont] = None) -> None:
        for a, b in zip(self.nodes, self.nodes[1:]):
            active = highlight and highlight["node_id"] in (a.node_id, b.node_id) and t >= highlight["t_in"]
            color = (66, 133, 244, 255) if active else (200, 204, 210, 255)
            width = 4 if active else 3
            self._arrow(draw, (a.x + a.r, a.y), (b.x - b.r, b.y), color, width)

        for n in self.nodes:
            is_hl = highlight and n.node_id == highlight["node_id"] and t >= highlight["t_in"]
            r = n.r
            fill, outline, ow = (255, 255, 255, 255), (66, 133, 244, 255), 3
            if is_hl:
                progress = clamp01((t - highlight["t_in"]) / max(0.01, highlight.get("pop_dur", 0.35)))
                glow_r = r * (1.5 + 0.15 * math.sin(t * 6))
                draw.ellipse([n.x - glow_r, n.y - glow_r, n.x + glow_r, n.y + glow_r], fill=(255, 214, 0, 55))
                r = r * (1.0 + 0.12 * min(1.0, progress))
                fill, outline, ow = (255, 214, 0, 255), (230, 160, 0, 255), 4
            draw.ellipse([n.x - r, n.y - r, n.x + r, n.y + r], fill=fill, outline=outline, width=ow)
            if font_label and n.label:
                bbox = draw.textbbox((0, 0), n.label, font=font_label)
                tw = bbox[2] - bbox[0]
                draw.text((n.x - tw / 2, n.y + r + 10), n.label, fill=(60, 64, 67, 255), font=font_label)

    @staticmethod
    def _arrow(draw: ImageDraw.ImageDraw, a: tuple, b: tuple, color: tuple, width: int) -> None:
        draw.line([a, b], fill=color, width=width)
        angle = math.atan2(b[1] - a[1], b[0] - a[0])
        head = 10
        for da in (math.pi / 7, -math.pi / 7):
            hx = b[0] - head * math.cos(angle - da)
            hy = b[1] - head * math.sin(angle - da)
            draw.line([b, (hx, hy)], fill=color, width=width)


class NeuralNetDiagram:
    """Generates a simple layered node-graph (used for the ML/DL demo scene)
    and knows how to highlight one node + draw a fade/pop-in label -- this
    is the kind of deterministic, semantically-correct visual your spec
    calls for on ML explanations, as distinct from the character path."""

    def __init__(self, origin_x: float, origin_y: float, layer_sizes: list[int],
                 layer_gap: float = 130.0, node_gap: float = 55.0, node_r: float = 18.0):
        self.nodes: list[Node] = []
        self.edges: list[Edge] = []
        layers: list[list[Node]] = []
        for li, size in enumerate(layer_sizes):
            col = []
            x = origin_x + li * layer_gap
            top_y = origin_y - (size - 1) * node_gap / 2
            for i in range(size):
                n = Node(node_id=f"L{li}N{i}", x=x, y=top_y + i * node_gap, r=node_r)
                col.append(n)
                self.nodes.append(n)
            layers.append(col)
        for l0, l1 in zip(layers, layers[1:]):
            for a in l0:
                for b in l1:
                    self.edges.append(Edge(a.node_id, b.node_id))
        self._by_id = {n.node_id: n for n in self.nodes}

    def node(self, node_id: str) -> Node:
        return self._by_id[node_id]

    def draw(self, draw: ImageDraw.ImageDraw, t: float,
              highlight: Optional[dict] = None, font: Optional[ImageFont.ImageFont] = None) -> None:
        """highlight: {'node_id': str, 't_in': float, 't_out': float,
        'label': str} or None."""
        for e in self.edges:
            a, b = self._by_id[e.a], self._by_id[e.b]
            active = highlight and (e.a == highlight["node_id"] or e.b == highlight["node_id"]) \
                and highlight["t_in"] <= t
            color = (66, 133, 244, 255) if active else e.color
            width = 3 if active else e.width
            draw.line([(a.x, a.y), (b.x, b.y)], fill=color, width=width)

        for n in self.nodes:
            is_hl = highlight and n.node_id == highlight["node_id"]
            r = n.r
            fill, outline, ow = n.fill, n.outline, 2
            if is_hl and t >= highlight["t_in"]:
                progress = clamp01((t - highlight["t_in"]) / max(0.01, highlight.get("pop_dur", 0.35)))
                pulse = 1.0 + 0.35 * max(0.0, ease_out_back(progress)) * (1.0 - progress) if progress < 1 else 1.0
                glow_r = r * (1.6 + 0.2 * math.sin(t * 6))
                draw.ellipse([n.x - glow_r, n.y - glow_r, n.x + glow_r, n.y + glow_r],
                             fill=(255, 214, 0, 60))
                r = r * (1.0 + 0.15 * min(1.0, progress))
                fill = (255, 214, 0, 255)
                outline = (230, 160, 0, 255)
                ow = 3
            draw.ellipse([n.x - r, n.y - r, n.x + r, n.y + r], fill=fill, outline=outline, width=ow)

        if highlight and t >= highlight["t_in"] and highlight.get("label"):
            n = self._by_id[highlight["node_id"]]
            progress = clamp01((t - highlight["t_in"]) / 0.4)
            if progress > 0:
                alpha = int(255 * progress)
                lx, ly = n.x + n.r + 14, n.y - 10
                fill = (33, 33, 33, alpha)
                if font:
                    draw.text((lx, ly), highlight["label"], fill=fill, font=font)
                else:
                    draw.text((lx, ly), highlight["label"], fill=fill)
