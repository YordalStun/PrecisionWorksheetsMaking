"""Low-detail sphere and cylinder shapes for Pirate-opoly's crowds, trees and street furniture.

Qt Quick 3D's built-in #Sphere is very finely made (thousands of points); drawn hundreds of times
for heads, hair, tree tops and lamps that are only a few pixels across, that detail costs a lot
on a school computer and can't be seen. These have the same size (100 units across) with about
a hundred points each. Use them in QML after `import Opoly 1.0` as `geometry: LowSphere {}`.
"""

from __future__ import annotations

import math
import struct

import numpy as np
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QImage, QVector3D, QVector4D
from PySide6.QtQuick3D import QQuick3DGeometry, QQuick3DInstancing, QQuick3DTextureData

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


class BakedMesh(QQuick3DGeometry):
    """A merged mesh (opoly_bake): position, normal, texture coordinate and colour per point."""

    def __init__(self, parent=None):
        super().__init__(parent)

    def set_mesh(self, verts: np.ndarray, index: np.ndarray) -> None:
        A = QQuick3DGeometry.Attribute
        self.clear()
        self.setVertexData(QByteArray(np.ascontiguousarray(verts, dtype=np.float32).tobytes()))
        self.setIndexData(QByteArray(np.ascontiguousarray(index, dtype=np.uint32).tobytes()))
        self.setStride(48)
        lo, hi = verts[:, :3].min(axis=0), verts[:, :3].max(axis=0)
        self.setBounds(QVector3D(*map(float, lo)), QVector3D(*map(float, hi)))
        self.setPrimitiveType(QQuick3DGeometry.PrimitiveType.Triangles)
        self.addAttribute(A.Semantic.PositionSemantic, 0, A.ComponentType.F32Type)
        self.addAttribute(A.Semantic.NormalSemantic, 12, A.ComponentType.F32Type)
        self.addAttribute(A.Semantic.TexCoord0Semantic, 24, A.ComponentType.F32Type)
        self.addAttribute(A.Semantic.ColorSemantic, 32, A.ComponentType.F32Type)
        self.addAttribute(A.Semantic.IndexSemantic, 0, A.ComponentType.U32Type)
        self.update()


class RawTexture(QQuick3DTextureData):
    """A picture handed straight to the graphics card - no saving it as a JPG and loading it back."""

    def __init__(self, parent=None):
        super().__init__(parent)

    def set_image(self, img: QImage) -> None:
        img = img.convertToFormat(QImage.Format_RGBA8888)
        # the graphics card wants the bottom row first
        img = img.flipped(Qt.Orientation.Vertical) if hasattr(img, "flipped") else img.mirrored(False, True)
        self.setSize(img.size())
        self.setFormat(QQuick3DTextureData.Format.RGBA8)
        self.setHasTransparency(img.hasAlphaChannel())
        self.setTextureData(QByteArray(bytes(img.constBits())))


class PackedInstances(QQuick3DInstancing):
    """Many copies of one model from a ready-made table (one row of 20 floats per copy: the
    3 x 4 transform, the colour and spare data). Python fills it - no QML object per copy, which
    keeps the scene quick to load and lets the crowds move without any per-copy JavaScript."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data = QByteArray()
        self._count = 0

    def set_table(self, table: np.ndarray) -> None:
        table = np.ascontiguousarray(table, dtype=np.float32)
        self._data = QByteArray(table.tobytes())
        self._count = len(table)
        self.markDirty()

    def getInstanceBuffer(self):
        return self._data, self._count


_LINEAR: dict[str, tuple[float, float, float, float]] = {}


def linear_rgba(colour: str) -> tuple[float, float, float, float]:
    """A colour as an instance table stores it (Qt's own sRGB -> linear conversion)."""
    got = _LINEAR.get(colour)
    if got is None:
        e = QQuick3DInstancing.calculateTableEntry(QVector3D(), QVector3D(1, 1, 1), QVector3D(), QColor(colour), QVector4D())
        c = e.color
        got = _LINEAR[colour] = (c.x(), c.y(), c.z(), c.w())
    return got


def instance_table(pos: np.ndarray, scale: np.ndarray, euler_deg: np.ndarray, rgba: np.ndarray) -> np.ndarray:
    """Rows for PackedInstances: position (n x 3), scale (n x 3), Euler rotation in degrees (n x 3,
    applied like Qt's eulerRotation: z, then x, then y) and linear colour (n x 4)."""
    n = len(pos)
    rx, ry, rz = np.radians(euler_deg[:, 0]), np.radians(euler_deg[:, 1]), np.radians(euler_deg[:, 2])
    cx, sx, cy, sy, cz, sz = np.cos(rx), np.sin(rx), np.cos(ry), np.sin(ry), np.cos(rz), np.sin(rz)
    # R = Ry * Rx * Rz
    r00 = cy * cz + sy * sx * sz
    r01 = -cy * sz + sy * sx * cz
    r02 = sy * cx
    r10 = cx * sz
    r11 = cx * cz
    r12 = -sx
    r20 = -sy * cz + cy * sx * sz
    r21 = sy * sz + cy * sx * cz
    r22 = cy * cx
    out = np.zeros((n, 20), dtype=np.float32)
    kx, ky, kz = scale[:, 0], scale[:, 1], scale[:, 2]
    out[:, 0], out[:, 1], out[:, 2], out[:, 3] = r00 * kx, r01 * ky, r02 * kz, pos[:, 0]
    out[:, 4], out[:, 5], out[:, 6], out[:, 7] = r10 * kx, r11 * ky, r12 * kz, pos[:, 1]
    out[:, 8], out[:, 9], out[:, 10], out[:, 11] = r20 * kx, r21 * ky, r22 * kz, pos[:, 2]
    out[:, 12:16] = rgba
    return out


def register() -> None:
    global _registered
    if _registered:
        return
    from PySide6.QtQml import qmlRegisterType

    qmlRegisterType(LowSphere, "Opoly", 1, 0, "LowSphere")
    qmlRegisterType(LowCylinder, "Opoly", 1, 0, "LowCylinder")
    qmlRegisterType(PackedInstances, "Opoly", 1, 0, "PackedInstances")
    qmlRegisterType(BakedMesh, "Opoly", 1, 0, "BakedMesh")
    qmlRegisterType(RawTexture, "Opoly", 1, 0, "RawTexture")
    _registered = True
