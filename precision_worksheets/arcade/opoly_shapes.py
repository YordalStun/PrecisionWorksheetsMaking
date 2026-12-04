"""Low-detail sphere and cylinder shapes for Pirate-opoly's crowds, trees and street furniture.

Qt Quick 3D's built-in #Sphere is very finely made (thousands of points); drawn hundreds of times
for heads, hair, tree tops and lamps that are only a few pixels across, that detail costs a lot
on a school computer and can't be seen. These have the same size (100 units across) with about
a hundred points each. Use them in QML after `import Opoly 1.0` as `geometry: LowSphere {}`.
"""

from __future__ import annotations

import math
import struct

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QVector3D
from PySide6.QtQuick3D import QQuick3DGeometry

_registered = False


def _finish(geom: QQuick3DGeometry, verts: list[float], index: list[int], lo: QVector3D, hi: QVector3D) -> None:
    geom.clear()
    geom.setVertexData(QByteArray(struct.pack(f"<{len(verts)}f", *verts)))
    geom.setIndexData(QByteArray(struct.pack(f"<{len(index)}H", *index)))
    geom.setStride(24)
    geom.setBounds(lo, hi)
    geom.setPrimitiveType(QQuick3DGeometry.PrimitiveType.Triangles)
    geom.addAttribute(QQuick3DGeometry.Attribute.Semantic.PositionSemantic, 0, QQuick3DGeometry.Attribute.ComponentType.F32Type)
    geom.addAttribute(QQuick3DGeometry.Attribute.Semantic.NormalSemantic, 12, QQuick3DGeometry.Attribute.ComponentType.F32Type)
    geom.addAttribute(QQuick3DGeometry.Attribute.Semantic.IndexSemantic, 0, QQuick3DGeometry.Attribute.ComponentType.U16Type)
    geom.update()


def sphere_mesh(rings: int = 7, segments: int = 12, r: float = 50.0) -> tuple[list[float], list[int]]:
    verts, index = [], []
    for i in range(rings + 1):
        phi = math.pi * i / rings
        for j in range(segments + 1):
            th = 2 * math.pi * j / segments
            nx, ny, nz = math.sin(phi) * math.cos(th), math.cos(phi), math.sin(phi) * math.sin(th)
            verts += [nx * r, ny * r, nz * r, nx, ny, nz]
    row = segments + 1
    for i in range(rings):
        for j in range(segments):
            a, b = i * row + j, (i + 1) * row + j
            index += [a, a + 1, b, a + 1, b + 1, b]
    return verts, index


def cylinder_mesh(segments: int = 10, r: float = 50.0, h: float = 100.0) -> tuple[list[float], list[int]]:
    verts, index = [], []
    for j in range(segments + 1):  # the sides, smooth
        th = 2 * math.pi * j / segments
        c, s = math.cos(th), math.sin(th)
        verts += [c * r, -h / 2, s * r, c, 0, s, c * r, h / 2, s * r, c, 0, s]
    for j in range(segments):
        a = 2 * j
        index += [a, a + 1, a + 2, a + 1, a + 3, a + 2]
    for y, ny in ((h / 2, 1.0), (-h / 2, -1.0)):  # the two flat ends
        centre = len(verts) // 6
        verts += [0, y, 0, 0, ny, 0]
        for j in range(segments + 1):
            th = 2 * math.pi * j / segments
            verts += [math.cos(th) * r, y, math.sin(th) * r, 0, ny, 0]
        for j in range(segments):
            a, b = centre + 1 + j, centre + 2 + j
            index += [centre, b, a] if ny > 0 else [centre, a, b]
    return verts, index


class LowSphere(QQuick3DGeometry):
    def __init__(self, parent=None):
        super().__init__(parent)
        v, i = sphere_mesh()
        _finish(self, v, i, QVector3D(-50, -50, -50), QVector3D(50, 50, 50))


class LowCylinder(QQuick3DGeometry):
    def __init__(self, parent=None):
        super().__init__(parent)
        v, i = cylinder_mesh()
        _finish(self, v, i, QVector3D(-50, -50, -50), QVector3D(50, 50, 50))


def register() -> None:
    global _registered
    if _registered:
        return
    from PySide6.QtQml import qmlRegisterType

    qmlRegisterType(LowSphere, "Opoly", 1, 0, "LowSphere")
    qmlRegisterType(LowCylinder, "Opoly", 1, 0, "LowCylinder")
    _registered = True
