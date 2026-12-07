"""Merges Pirate-opoly's still scenery into a few big meshes.

The city is built from hundreds of simple shapes (boxes, cylinders, cones, spheres) and ~90
buildings that never move. Drawn one by one that is hundreds of separate draw calls a frame - on
a laptop's built-in graphics the cost of all those calls, not the shapes themselves, is what holds
the frame rate down. Here every still shape at the top level of the scene is baked into one mesh
per look (colour lives in the vertices), so they all go to the graphics card in a few calls.
"""

from __future__ import annotations

import math
import re

import numpy as np

# -- the shapes, sized like Qt's built-in ones ----------------------------------------------------

def _grid(rows: int, cols: int):
    idx = []
    for i in range(rows):
        for j in range(cols):
            a, b = i * (cols + 1) + j, (i + 1) * (cols + 1) + j
            idx += [a, b, a + 1, a + 1, b, b + 1]
    return idx


def _cube():
    pos, nrm, uv, idx = [], [], [], []
    # (normal, right, up) for each face; u runs along "right", v up the face
    faces = [((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (-1, 0, 0), (0, 1, 0)),
             ((1, 0, 0), (0, 0, -1), (0, 1, 0)), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
             ((0, 1, 0), (1, 0, 0), (0, 0, -1)), ((0, -1, 0), (1, 0, 0), (0, 0, 1))]
    for n, r, u in faces:
        n, r, u = np.array(n, float), np.array(r, float), np.array(u, float)
        base = len(pos)
        for su, sv in ((0, 0), (1, 0), (1, 1), (0, 1)):
            pos.append((n + (su * 2 - 1) * r + (sv * 2 - 1) * u) * 50)
            nrm.append(n)
            uv.append((su, sv))
        idx += [base, base + 1, base + 2, base, base + 2, base + 3]
    return np.array(pos), np.array(nrm), np.array(uv, float), np.array(idx)


def _rectangle():
    pos = np.array([(-50, -50, 0), (50, -50, 0), (50, 50, 0), (-50, 50, 0)], float)
    nrm = np.tile((0.0, 0.0, 1.0), (4, 1))
    uv = np.array([(0, 0), (1, 0), (1, 1), (0, 1)], float)
    return pos, nrm, uv, np.array([0, 1, 2, 0, 2, 3])


def _sphere(rings: int = 12, segs: int = 20):
    pos, nrm, uv = [], [], []
    for i in range(rings + 1):
        phi = math.pi * i / rings
        for j in range(segs + 1):
            th = 2 * math.pi * j / segs
            n = (math.sin(phi) * math.cos(th), math.cos(phi), -math.sin(phi) * math.sin(th))
            pos.append(tuple(c * 50 for c in n))
            nrm.append(n)
            uv.append((j / segs, 1 - i / rings))
    return np.array(pos), np.array(nrm), np.array(uv), np.array(_grid(rings, segs))


def _round_sides(segs: int, y0: float, y1: float, r0: float, r1: float, slope: float):
    pos, nrm, uv = [], [], []
    for k, (y, r) in enumerate(((y0, r0), (y1, r1))):
        for j in range(segs + 1):
            th = 2 * math.pi * j / segs
            c, s = math.cos(th), -math.sin(th)
            pos.append((c * r, y, s * r))
            n = np.array((c, slope, s))
            nrm.append(n / np.linalg.norm(n))
            uv.append((j / segs, k))
    return pos, nrm, uv, _grid(1, segs)


def _cap(segs: int, y: float, r: float, up: bool, start: int):
    pos, nrm, uv, idx = [(0.0, y, 0.0)], [(0.0, 1.0 if up else -1.0, 0.0)], [(0.5, 0.5)], []
    for j in range(segs + 1):
        th = 2 * math.pi * j / segs
        pos.append((math.cos(th) * r, y, -math.sin(th) * r))
        nrm.append(nrm[0])
        uv.append((0.5 + 0.5 * math.cos(th), 0.5 + 0.5 * math.sin(th)))
    for j in range(segs):
        a, b = start + 1 + j, start + 2 + j
        idx += [start, a, b] if up else [start, b, a]
    return pos, nrm, uv, idx


def _cylinder(segs: int = 20):
    pos, nrm, uv, idx = _round_sides(segs, -50, 50, 50, 50, 0.0)
    for y, up in ((50, True), (-50, False)):
        p, n, u, i = _cap(segs, y, 50, up, len(pos))
        pos += p
        nrm += n
        uv += u
        idx += i
    return np.array(pos, float), np.array(nrm, float), np.array(uv, float), np.array(idx)


def _cone(segs: int = 20):
    pos, nrm, uv, idx = _round_sides(segs, 0, 100, 50, 0.001, 0.5)
    p, n, u, i = _cap(segs, 0, 50, False, len(pos))
    return (np.array(pos + p, float), np.array(nrm + n, float), np.array(uv + u, float), np.array(idx + i))


SHAPES = {"#Cube": _cube(), "#Rectangle": _rectangle(), "#Sphere": _sphere(16, 28), "#Cylinder": _cylinder(28), "#Cone": _cone(28)}


def shape_arrays(shape: str) -> tuple[np.ndarray, np.ndarray]:
    """One shape on its own (white), ready for a BakedMesh."""
    p, n, uv, idx = SHAPES[shape]
    verts = np.hstack([p, n, uv, np.ones((len(p), 4))]).astype(np.float32)
    return verts, idx.astype(np.uint32)


def _rotation(euler_deg) -> np.ndarray:
    """Qt's eulerRotation (z, then x, then y)."""
    rx, ry, rz = (math.radians(a) for a in euler_deg)
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Ry @ Rx @ Rz


class MeshBatch:
    """Shapes collected for one look (material); `arrays()` gives the merged vertex and index data."""

    def __init__(self):
        self.parts: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
        self.count = 0

    def add(self, shape: str, pos_cm, scale, euler, rgba, uv_scale=(1.0, 1.0)) -> None:
        p, n, uv, idx = SHAPES[shape]
        R = _rotation(euler)
        S = np.array(scale, float)
        world = (p * S) @ R.T + np.array(pos_cm, float)
        safe = np.where(np.abs(S) < 1e-6, 1e-6, S)
        normals = (n / safe) @ R.T
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-9)
        uvs = uv * np.array(uv_scale, float)
        cols = np.tile(np.array(rgba, float), (len(p), 1))
        self.parts.append((world, normals, uvs, cols, idx))
        self.count += 1

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        verts, index, base = [], [], 0
        for world, normals, uvs, cols, idx in self.parts:
            verts.append(np.hstack([world, normals, uvs, cols]))
            index.append(idx + base)
            base += len(world)
        return np.vstack(verts).astype(np.float32), np.concatenate(index).astype(np.uint32)


# -- picking the still shapes out of the generated scene ------------------------------------------

_NUM = r"-?\d+(?:\.\d+)?"
_VEC = rf"Qt\.vector3d\(({_NUM}), ({_NUM}), ({_NUM})\)"
PRIM_RE = re.compile(rf'^Prim \{{ source: "(#\w+)"; position: {_VEC}; scale: {_VEC}; col: "(#[0-9a-fA-F]{{6}})"(.*)\}}$')
EXTRA_RE = re.compile(rf"^(castsShadows: false|glow: {_NUM}|rough: {_NUM}|eulerRotation\.[xyz]: {_NUM})$")
BUILDING_RE = re.compile(rf'^Building \{{ position: {_VEC}; w: ({_NUM}); d: ({_NUM}); h: ({_NUM}); col: "(#[0-9a-fA-F]{{6}})" \}}$')


def _parse_extra(rest: str):
    """The optional settings after a Prim's colour, or None if any of them isn't a plain number."""
    out = {"shadows": True, "glow": 0.0, "rough": 0.7, "euler": [0.0, 0.0, 0.0]}
    for item in (s.strip() for s in rest.split(";")):
        if not item:
            continue
        if not EXTRA_RE.match(item):
            return None
        key, value = (s.strip() for s in item.split(":"))
        if key == "castsShadows":
            out["shadows"] = False
        elif key == "glow":
            out["glow"] = float(value)
        elif key == "rough":
            out["rough"] = float(value)
        else:
            out["euler"]["xyz".index(key[-1])] = float(value)
    return out


def bake_scene(body: str, linear_rgba, darker) -> tuple[str, dict[tuple, MeshBatch]]:
    """Takes the still top-level shapes and buildings out of `body` (QML text) and returns the
    rest plus the batches, keyed by look: ("plain", rough, glow, shadows) or ("windows",) / ("roofs",)."""
    batches: dict[tuple, MeshBatch] = {}
    kept, depth = [], 0
    for line in body.split("\n"):
        baked = False
        if depth == 0:
            m = PRIM_RE.match(line)
            if m:
                extra = _parse_extra(m.group(9))
                if extra is not None:
                    key = ("plain", extra["rough"], extra["glow"], extra["shadows"])
                    batches.setdefault(key, MeshBatch()).add(
                        m.group(1), [float(m.group(k)) for k in (2, 3, 4)], [float(m.group(k)) for k in (5, 6, 7)],
                        extra["euler"], linear_rgba(m.group(8)))
                    baked = True
            else:
                b = BUILDING_RE.match(line)
                if b:
                    x, y, z = (float(b.group(k)) for k in (1, 2, 3))
                    w, d, h, col = float(b.group(4)), float(b.group(5)), float(b.group(6)), b.group(7)
                    tiles = (max(1, math.floor(w / 2.4 + 0.5)), max(1, math.floor(h / 3 + 0.5)))
                    batches.setdefault(("windows",), MeshBatch()).add("#Cube", (x, y + h * 50, z), (w, h, d), (0, 0, 0),
                                                                      linear_rgba(col), tiles)
                    batches.setdefault(("roofs",), MeshBatch()).add("#Cube", (x, y + h * 100 + 15, z), (w * 1.05, 0.3, d * 1.05),
                                                                    (0, 0, 0), linear_rgba(darker(col)))
                    baked = True
        if not baked:
            kept.append(line)
            depth += line.count("{") - line.count("}")
    return "\n".join(kept), batches
