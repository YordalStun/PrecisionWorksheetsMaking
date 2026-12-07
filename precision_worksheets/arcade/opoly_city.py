"""The 3D city for Pirate-opoly, drawn on the graphics card with Qt Quick 3D.

`CityView` is a QQuickWidget showing a busy seaside city with the game board laid out in its town
square: buildings, parks, a ring road with cars and a bus, people on the pavements, a cheering crowd,
a harbour with pirate ships, a lighthouse, the Kraken, a volcano island, seagulls and balloons.
Everything that just "lives" (traffic, people, waves, birds) is animated inside QML; the game
(pirate_opoly.PirateOpoly) only moves the camera, pawns, dice and buildings.

Units: the game works in metres; QML works in centimetres (the built-in cube is 100 units), so every
position written into the QML is multiplied by 100.
"""

from __future__ import annotations

import hashlib
import math
import os
import random
import tempfile

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QImage, QMatrix3x3, QPainter, QPen, QQuaternion, QVector3D

try:  # Qt Quick is optional - without it Pirate-opoly says so and the rest of the arcade still works
    from PySide6.QtQuickWidgets import QQuickWidget

    from .opoly_bake import bake_scene, shape_arrays
    from .opoly_shapes import instance_table, linear_rgba

    HAVE_QUICK = True
except Exception:  # pragma: no cover
    QQuickWidget = None
    HAVE_QUICK = False

# City layout in metres. The board is laid out as streets: every square is a 6 m wide street tile, with
# its building plot behind it on the inside of the ring (like Monopoly Streets) - so the pawns are tiny
# next to the buildings, but from the sky you can see the whole board.
M = 6.0  # metres per Geo world unit (a square is 1 unit wide)
BOARD_HALF = 4.9 * M  # 29.4
TILE_DEPTH = 1.4 * M  # 8.4
PLOT_DEPTH = 6.0  # deep enough for a building, shallow enough that the rows on two sides never cross
PLAZA_HALF = BOARD_HALF - TILE_DEPTH - PLOT_DEPTH  # 11.0
BOARD_TOP = 0.22  # the board sits on a plinth, clear of the pavement (0.14) so the two never flicker
ROAD_IN, ROAD_OUT = BOARD_HALF + 2.0, BOARD_HALF + 10.0
WALK_OUT = ROAD_OUT + 3.0
QUAY_Z = -(WALK_OUT + 2.0)
DIE_HALF_M = 0.54
POT_POS = (-8.0, -8.0)
# where the shortcut squares lie (metres): down the middle of the city north-south and east-west
SHORTCUT_XZ = {32: (0.0, 18.0), 33: (0.0, 9.0), 34: (0.0, 0.0), 35: (0.0, -9.0), 36: (0.0, -18.0),
               37: (-18.0, 0.0), 38: (-9.0, 0.0), 39: (9.0, 0.0), 40: (18.0, 0.0)}
FOUNTAIN_POS = (8.5, 8.5)

PALETTE = ["#f4a261", "#e9c46a", "#90be6d", "#8ecae6", "#cdb4db", "#ffafcc", "#f6bd60", "#84a59d", "#f28482",
           "#b8c0ff", "#ffd6a5", "#a0c4ff", "#fdffb6", "#bdb2ff", "#ffc6ff", "#9bf6ff"]
SHIRTS = ["#e63946", "#457b9d", "#2a9d8f", "#e9c46a", "#f4a261", "#8338ec", "#ff006e", "#3a86ff", "#06d6a0",
          "#ffbe0b", "#fb5607", "#118ab2"]
SKINS = ["#f1c27d", "#e0ac69", "#c68642", "#8d5524", "#ffdbac", "#f6d7b0"]
CAR_COLORS = ["#e63946", "#3a86ff", "#ffbe0b", "#06d6a0", "#ffffff", "#8338ec", "#fb5607", "#2b2d42", "#ff006e",
              "#90be6d"]


def v3(x: float, y: float, z: float) -> str:
    return f"Qt.vector3d({x * 100:.1f}, {y * 100:.1f}, {z * 100:.1f})"


def sc(x: float, y: float, z: float) -> str:
    return f"Qt.vector3d({x:.3f}, {y:.3f}, {z:.3f})"


def rrect_route(half: float, rc: float, n: int, clockwise: bool = False, y: float = 0.0) -> list[list[float]]:
    """Evenly spaced points (cm) round a rounded square of half-size `half` and corner radius `rc`."""
    pts = []
    straight = 2 * (half - rc)
    arc = math.pi * rc / 2
    seg = straight + arc
    total = 4 * seg
    for k in range(n):
        s = total * k / n
        side, u = divmod(s, seg)
        side = int(side)
        # walk anticlockwise seen from above (+x -> -z -> -x -> +z), starting on the south edge
        if u < straight:
            a = -(half - rc) + u
            local = (a, half)
        else:
            ang = (u - straight) / rc
            local = ((half - rc) + rc * math.sin(ang), (half - rc) + rc * math.cos(ang))
        x, z = local
        for _ in range(side):
            x, z = z, -x  # rotate 90 degrees
        pts.append([round(x * 100, 1), round(z * 100, 1)])
    if clockwise:
        pts.reverse()
    return pts



def square_xz(geo, i: int) -> tuple[float, float]:
    r = geo.square_rect(i)
    x, z = geo.tex_to_world(r.center().x(), r.center().y())
    return x * M, z * M


def outward(side: int) -> tuple[float, float]:
    return ((0, 1), (-1, 0), (0, -1), (1, 0))[side]


def path_dir(side: int) -> tuple[float, float]:
    return ((-1, 0), (0, -1), (1, 0), (0, 1))[side]


def lot_xz(geo, i: int) -> tuple[float, float]:
    """Where a square's building stands: its inner end, towards the middle of the board."""
    x, z = square_xz(geo, i)
    side, pos = divmod(i, geo.side - 1)
    ox, oz = outward(side)
    back = TILE_DEPTH / 2 + PLOT_DEPTH / 2
    if pos == 0:  # corner plots sit diagonally inside the corner square
        dx, dz = path_dir(side)
        return x - ox * back + dx * back, z - oz * back + dz * back
    return x - ox * back, z - oz * back


# ---------------------------------------------------------------------------
# Textures (painted once with QPainter, saved to a temp folder for QML to load)
# ---------------------------------------------------------------------------

def _texture_dir() -> str:
    folder = os.path.join(tempfile.gettempdir(), "precision_worksheets_opoly")
    os.makedirs(folder, exist_ok=True)
    return folder


def _tidy_old_games(max_age_s: float = 30 * 86400.0) -> None:
    """Remove scene files (and pictures from older versions) that haven't been used for a month."""
    import time

    folder = _texture_dir()
    now = time.time()
    for name in os.listdir(folder):
        if name.startswith(("board_", "signs_", "city_", "scene_", "dice.")):
            path = os.path.join(folder, name)
            try:
                if now - os.path.getmtime(path) > max_age_s:
                    os.remove(path)
            except OSError:
                pass  # in use, or already gone


TEXTURE_VERSION = 2  # bump when a fixed texture's look changes, so old cached copies are redrawn


def _cached(make, name: str) -> str:
    """A texture that's the same every game: drawn once, then reused from the temp folder."""
    stem, ext = os.path.splitext(name)
    versioned = f"{stem}_v{TEXTURE_VERSION}{ext}"
    path = os.path.join(_texture_dir(), versioned)
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return QUrl.fromLocalFile(path).toString()
    return _save(make(), versioned)


def _cached_ktx(night: bool) -> str:
    path = os.path.join(_texture_dir(), f"sky_{'night' if night else 'day'}_v{TEXTURE_VERSION}.ktx")
    if not (os.path.exists(path) and os.path.getsize(path) > 0):
        cubemap_ktx(sky_texture(night), path)
    return QUrl.fromLocalFile(path).toString()


def _save(img: QImage, name: str) -> str:
    path = os.path.join(_texture_dir(), name)
    if name.endswith(".jpg"):
        img.convertToFormat(QImage.Format_RGB32).save(path, "JPG", 92)
    else:
        img.save(path, "PNG", 100)
    return QUrl.fromLocalFile(path).toString()


def windows_texture() -> QImage:
    img = QImage(128, 128, QImage.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    for col in range(2):
        x = 14 + col * 64
        p.setPen(QPen(QColor("#d9d2c5"), 4))
        p.setBrush(QColor("#5b7fa6"))
        p.drawRoundedRect(QRectF(x, 30, 36, 52), 4, 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 110))
        p.drawRect(QRectF(x + 4, 34, 10, 44))
        p.setBrush(QColor("#d9d2c5"))
        p.drawRect(QRectF(x - 4, 82, 44, 6))
    p.end()
    return img


def lit_windows_texture() -> QImage:
    """The same window grid as windows_texture, as light: most windows lit up warm at night."""
    img = QImage(128, 128, QImage.Format_RGB32)
    img.fill(QColor("#000000"))
    p = QPainter(img)
    for col, lit in ((0, "#ffd27a"), (1, "#ffe7a8")):
        x = 14 + col * 64
        p.fillRect(QRectF(x + 2, 32, 32, 48), QColor(lit))
    p.end()
    return img


def sky_texture(night: bool) -> QImage:
    """A wide panorama for the sky box: deep blue overhead fading to a pale horizon, with soft
    clouds and the sun - or at night, stars and the moon."""
    w, h = 2048, 1024
    img = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    from PySide6.QtGui import QLinearGradient, QRadialGradient

    g = QLinearGradient(0, 0, 0, h)
    if night:
        stops = ((0.0, "#050a24"), (0.35, "#0f1a45"), (0.49, "#2c3d70"), (0.5, "#1d2747"), (1.0, "#10152b"))
    else:
        stops = ((0.0, "#2f7fd6"), (0.3, "#5fa8ec"), (0.47, "#b8e0ff"), (0.5, "#d6efff"), (1.0, "#9fb7c7"))
    for at, col in stops:
        g.setColorAt(at, QColor(col))
    p.fillRect(QRectF(0, 0, w, h), g)
    rng = random.Random(4)
    if night:
        p.setPen(Qt.NoPen)
        for _ in range(900):
            x, y = rng.uniform(0, w), rng.uniform(0, h * 0.46) ** 1.0
            r = rng.choice((0.8, 1.0, 1.2, 1.6, 2.2))
            p.setBrush(QColor(255, 255, rng.randint(200, 255), rng.randint(140, 255)))
            p.drawEllipse(QPointF(x, y), r, r)
        glow = QRadialGradient(QPointF(w * 0.3, h * 0.2), 120)
        glow.setColorAt(0, QColor(255, 255, 230, 120))
        glow.setColorAt(1, QColor(255, 255, 230, 0))
        p.setBrush(glow)
        p.drawEllipse(QPointF(w * 0.3, h * 0.2), 120, 120)
        p.setBrush(QColor("#fff7d6"))
        p.drawEllipse(QPointF(w * 0.3, h * 0.2), 34, 34)
        p.setBrush(QColor("#e8dfbd"))
        for dx, dy, r in ((-10, -6, 7), (9, 8, 5), (6, -12, 4)):
            p.drawEllipse(QPointF(w * 0.3 + dx, h * 0.2 + dy), r, r)
    else:
        sun = QRadialGradient(QPointF(w * 0.65, h * 0.22), 160)
        sun.setColorAt(0, QColor(255, 250, 225, 255))
        sun.setColorAt(0.25, QColor(255, 245, 210, 200))
        sun.setColorAt(1, QColor(255, 245, 210, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(sun)
        p.drawEllipse(QPointF(w * 0.65, h * 0.22), 160, 160)
        for _ in range(26):
            cx, cy = rng.uniform(0, w), rng.uniform(h * 0.22, h * 0.46)
            for _k in range(7):
                rx, ry = rng.uniform(40, 110), rng.uniform(14, 34)
                ox, oy = rng.uniform(-90, 90), rng.uniform(-14, 10)
                cl = QRadialGradient(QPointF(cx + ox, cy + oy), rx)
                cl.setColorAt(0, QColor(255, 255, 255, 200))
                cl.setColorAt(1, QColor(255, 255, 255, 0))
                p.setBrush(cl)
                p.drawEllipse(QPointF(cx + ox, cy + oy), rx, ry)
    p.end()
    return img


def cubemap_ktx(panorama: QImage, path: str, n: int = 320) -> None:
    """Turns a sky panorama into a cube map file (KTX, six faces) for a plain sky-box background -
    much cheaper to draw than lighting the whole city from the sky picture."""
    import struct

    src = panorama.convertToFormat(QImage.Format_RGB32)
    w, h = src.width(), src.height()
    bpl = src.bytesPerLine()
    data = bytes(src.constBits())
    faces = []
    for face in range(6):
        out = bytearray(n * n * 4)
        k = 0
        for y in range(n):
            t = 2 * (y + 0.5) / n - 1
            for x in range(n):
                s_ = 2 * (x + 0.5) / n - 1
                dx, dy, dz = ((1, -t, -s_), (-1, -t, s_), (s_, 1, t), (s_, -1, -t), (s_, -t, 1), (-s_, -t, -1))[face]
                ln = math.sqrt(dx * dx + dy * dy + dz * dz)
                lon = math.atan2(dx, -dz)
                lat = math.asin(dy / ln)
                u = int((lon / (2 * math.pi) + 0.5) * (w - 1))
                v = int((0.5 - lat / math.pi) * (h - 1))
                i = v * bpl + u * 4
                out[k] = data[i + 2]
                out[k + 1] = data[i + 1]
                out[k + 2] = data[i]
                out[k + 3] = 255
                k += 4
        faces.append(bytes(out))
    header = (b"\xabKTX 11\xbb\r\n\x1a\n" + struct.pack("<13I", 0x04030201, 0x1401, 1, 0x1908, 0x8058, 0x1908, n, n, 0, 0, 6, 1, 0))
    with open(path, "wb") as f:
        f.write(header)
        f.write(struct.pack("<I", n * n * 4))
        for face in faces:
            f.write(face)


def dice_texture(kinds: list[tuple[str, str]]) -> QImage:
    """Atlas: one row per die kind (colour), one column per number 1-6."""
    from .pirate_island import PIPS

    cell = 128
    img = QImage(cell * 6, cell * len(kinds), QImage.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    for r, (_key, color) in enumerate(kinds):
        for c in range(6):
            x0, y0 = c * cell, r * cell
            p.fillRect(QRectF(x0, y0, cell, cell), QColor(color))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 90))
            p.drawRoundedRect(QRectF(x0 + 10, y0 + 10, cell - 20, cell - 20), 24, 24)
            p.setBrush(QColor("#2d2840"))
            for px, py in PIPS[c + 1]:
                p.drawEllipse(QPointF(x0 + px / 100 * cell, y0 + py / 100 * cell), 12, 12)
    p.end()
    return img


def signs_texture(words: list[tuple[str, str]]) -> QImage:
    """Atlas of 4 x 5 street signs: (word, colour) each; the last row starts with FOR SALE."""
    from .engine import fit_size, font

    w, h = 512, 256
    words = list(words[:16]) + [("", "#ffffff")] * (16 - len(words[:16])) + [("FOR SALE", "#e63946"), ("SHORTCUT", "#ff7a1a")]
    img = QImage(w * 4, h * 5, QImage.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    for k, (word, color) in enumerate(words):
        x0, y0 = (k % 4) * w, (k // 4) * h
        p.fillRect(QRectF(x0, y0, w, h), QColor("#2d2840"))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#fffaf0"))
        p.drawRoundedRect(QRectF(x0 + 14, y0 + 14, w - 28, h - 28), 26, 26)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(x0 + 14, y0 + 14, w - 28, 44), 20, 20)
        p.drawRect(QRectF(x0 + 14, y0 + 40, w - 28, 18))
        size = fit_size(word, w - 70, 120, min_size=20)
        f = font(size)
        p.setFont(f)
        p.setPen(QColor("#2d2840"))
        p.drawText(QRectF(x0, y0 + 60, w, h - 70), Qt.AlignCenter, word)
    p.end()
    return img


def mat_to_quat(m) -> QQuaternion:
    return QQuaternion.fromRotationMatrix(QMatrix3x3([m[0][0], m[0][1], m[0][2], m[1][0], m[1][1], m[1][2],
                                                       m[2][0], m[2][1], m[2][2]]))


def look_quat(eye, target) -> QQuaternion:
    dx, dy, dz = target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]
    n = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, dy / n))))
    yaw = math.degrees(math.atan2(-dx, -dz))
    return QQuaternion.fromAxisAndAngle(0, 1, 0, yaw) * QQuaternion.fromAxisAndAngle(1, 0, 0, pitch)


# ---------------------------------------------------------------------------
# The QML scene
# ---------------------------------------------------------------------------

QML_HEAD = r"""
import QtQuick
import QtQuick3D
import Opoly 1.0

Item {
    id: root
    property real time: 0
    NumberAnimation on time { objectName: "clock"; from: 0; to: 100000; duration: 100000000; loops: Animation.Infinite }
    property bool lowQuality: false
    property bool night: false
    property bool beacons: false
    property real kraken: 0
    property real cheer: 0
    property real erupt: 0
    property real sunYaw: -38
    property vector3d focusPos: Qt.vector3d(0, 0, 0)
    property var dieFaces: @@DIEFACES@@
    // The crowds and the traffic are PackedInstances that Python refills each frame (CrowdAnimator).

    component Prim: Model {
        property color col: "white"
        property real rough: 0.7
        property real glow: 0
        castsShadows: !root.lowQuality
        materials: PrincipledMaterial { baseColor: col; roughness: rough; emissiveFactor: Qt.vector3d(glow, glow, glow * 0.6) }
    }

    component Building: Node {
        id: bld
        property real w: 5
        property real d: 5
        property real h: 10
        property color col: "#f4a261"
        Model {
            source: "#Cube"; y: bld.h * 50; scale: Qt.vector3d(bld.w, bld.h, bld.d)
            materials: PrincipledMaterial {
                baseColor: bld.col; roughness: 0.85
                baseColorMap: Texture { source: "@@WINDOWS@@"; tilingModeHorizontal: Texture.Repeat; tilingModeVertical: Texture.Repeat
                                        scaleU: Math.max(1, Math.round(bld.w / 2.4)); scaleV: Math.max(1, Math.round(bld.h / 3)) }
                emissiveMap: Texture { source: "@@LITWINDOWS@@"; tilingModeHorizontal: Texture.Repeat; tilingModeVertical: Texture.Repeat
                                       scaleU: Math.max(1, Math.round(bld.w / 2.4)); scaleV: Math.max(1, Math.round(bld.h / 3)) }
                emissiveFactor: root.night ? Qt.vector3d(1.0, 0.85, 0.55) : Qt.vector3d(0, 0, 0)
            }
        }
        Model { source: "#Cube"; y: bld.h * 100 + 15; scale: Qt.vector3d(bld.w * 1.05, 0.3, bld.d * 1.05); castsShadows: false
                materials: PrincipledMaterial { baseColor: Qt.darker(bld.col, 1.35); roughness: 0.9 } }
    }

    component Ship: Node {
        id: ship
        property real phase: 0
        property color sail: "white"
        scale: Qt.vector3d(2.2, 2.2, 2.2)
        Node {
        y: -40 + Math.sin(root.time * 1.1 + ship.phase) * 12
        eulerRotation.z: Math.sin(root.time * 0.9 + ship.phase) * 3
        Prim { source: "#Cube"; y: 40; scale: Qt.vector3d(2.6, 1.3, 8); col: "#8a5a35" }
        Prim { source: "#Cube"; y: 108; scale: Qt.vector3d(2.7, 0.12, 8.2); col: "#c08a4a"; castsShadows: false }
        Prim { source: "#Cube"; y: 140; z: -330; scale: Qt.vector3d(2.4, 0.9, 1.6); col: "#8a5a35" }
        Repeater3D {
            model: 2
            Node {
                z: index ? 180 : -120
                Prim { source: "#Cylinder"; y: 420; scale: Qt.vector3d(0.18, 6.4, 0.18); col: "#5a3d2a" }
                Prim { source: "#Cube"; y: 450; scale: Qt.vector3d(3.4, 2.6, 0.08); col: ship.sail; castsShadows: false }
                Prim { source: "#Cube"; y: 720; x: 30; scale: Qt.vector3d(0.6, 0.35, 0.03); col: "#2d2840"; castsShadows: false
                       eulerRotation.y: Math.sin(root.time * 4 + index) * 15 }
            }
        }
        }
    }

    component Lot: Node {
        id: lot
        property int level: 0
        property color col: "white"
        property real grow: 1
        onLevelChanged: { lot.grow = 0.05; growAnim.restart() }
        NumberAnimation { id: growAnim; target: lot; property: "grow"; from: 0.05; to: 1; duration: 900; easing.type: Easing.OutBack }
        // (for sale, a little garden with a sign: drawn for all the plots together, see FOR_SALE)
        // a house
        Node {
            visible: lot.level === 1; scale: Qt.vector3d(lot.grow, lot.grow, lot.grow)
            Prim { source: "#Cube"; y: 220; scale: Qt.vector3d(4.8, 4.4, 4.6); col: "#fff1d6" }
            Prim { source: "#Cube"; y: 440; eulerRotation.z: 45; scale: Qt.vector3d(3.7, 3.7, 5.2); col: lot.col }
            Prim { source: "#Cube"; x: 130; y: 620; z: -100; scale: Qt.vector3d(0.6, 2.0, 0.6); col: "#b5523b" }
            Prim { source: "#Cube"; y: 115; z: 231; scale: Qt.vector3d(1.1, 2.3, 0.06); col: "#8a5a35"; castsShadows: false }
            Repeater3D { model: 2
                Prim { source: "#Cube"; x: index ? 155 : -155; y: 270; z: 231; scale: Qt.vector3d(1.0, 1.0, 0.06); col: "#8ecae6"; castsShadows: false } }
            Prim { source: "#Sphere"; x: 130; y: 760 + (root.time * 90) % 220; z: -100; scale: Qt.vector3d(0.8, 0.8, 0.8)
                   col: "#eeeeee"; castsShadows: false; opacity: 1 - ((root.time * 90) % 220) / 220 }
        }
        // a hotel
        Node {
            visible: lot.level === 2; scale: Qt.vector3d(lot.grow, lot.grow, lot.grow)
            Model { source: "#Cube"; y: 650; scale: Qt.vector3d(5.2, 13, 5.2)
                materials: PrincipledMaterial { baseColor: "#fdf0dc"; roughness: 0.85
                    baseColorMap: Texture { source: "@@WINDOWS@@"; tilingModeHorizontal: Texture.Repeat; tilingModeVertical: Texture.Repeat; scaleU: 2; scaleV: 4 } } }
            Prim { source: "#Cube"; y: 1320; scale: Qt.vector3d(5.5, 0.5, 5.5); col: lot.col }
            Repeater3D { model: 3
                Prim { source: "#Cube"; y: 380 + index * 330; z: 268; scale: Qt.vector3d(5.3, 0.3, 0.5); col: lot.col; castsShadows: false } }
            Prim { source: "#Cylinder"; x: -110; y: 1500; z: -110; scale: Qt.vector3d(1.4, 2.4, 1.4); col: "#a0612d" }
            Prim { source: "#Cone"; x: -110; y: 1620; z: -110; scale: Qt.vector3d(1.6, 0.9, 1.6); col: lot.col }
            Prim { source: "#Cube"; y: 140; z: 262; scale: Qt.vector3d(1.6, 2.8, 0.06); col: "#8a5a35"; castsShadows: false }
            Prim { source: "#Cube"; y: 330; z: 275; scale: Qt.vector3d(3.0, 0.7, 0.2); col: lot.col; glow: 0.4; castsShadows: false }
        }
        // a castle with a golden crown
        Node {
            visible: lot.level >= 3; scale: Qt.vector3d(lot.grow, lot.grow, lot.grow)
            Model { source: "#Cube"; y: 650; scale: Qt.vector3d(4.2, 13, 4.2)
                materials: PrincipledMaterial { baseColor: "#f0dcb4"; roughness: 0.9
                    baseColorMap: Texture { source: "@@WINDOWS@@"; tilingModeHorizontal: Texture.Repeat; tilingModeVertical: Texture.Repeat; scaleU: 2; scaleV: 4 } } }
            Repeater3D { model: 4
                Node {
                    x: (index % 2 ? 1 : -1) * 200; z: (index < 2 ? 1 : -1) * 200
                    Prim { source: "#Cylinder"; y: 850; scale: Qt.vector3d(1.6, 17, 1.6); col: "#f7e6c4" }
                    Prim { source: "#Cylinder"; y: 1720; scale: Qt.vector3d(1.8, 0.5, 1.8); col: "#e8d1a3" }
                    Prim { source: "#Cone"; y: 1745; scale: Qt.vector3d(2.0, 3.0, 2.0); col: lot.col }
                }
            }
            Repeater3D { model: 5
                Prim { source: "#Cube"; x: -160 + index * 80; y: 1340; z: 212; scale: Qt.vector3d(0.45, 0.8, 0.4); col: "#f0dcb4"; castsShadows: false } }
            Prim { source: "#Cylinder"; y: 1250; scale: Qt.vector3d(2.6, 25, 2.6); col: "#f7e6c4" }
            Prim { source: "#Cone"; y: 2500; scale: Qt.vector3d(3.2, 3.2, 3.2); col: lot.col }
            Prim { source: "#Cube"; y: 120; z: 212; scale: Qt.vector3d(1.8, 2.8, 0.1); col: "#8a5a35"; castsShadows: false }
            Node {
                y: 2930; eulerRotation.y: root.time * 25
                Prim { source: "#Cylinder"; scale: Qt.vector3d(2.8, 0.8, 2.8); col: "#ffcc33"; rough: 0.2; glow: 0.35 }
                Repeater3D { model: 6
                    Node { eulerRotation.y: index * 60
                        Prim { source: "#Cone"; x: 125; y: 35; scale: Qt.vector3d(0.75, 1.2, 0.75); col: "#ffcc33"; rough: 0.2; glow: 0.35 }
                        Prim { source: "#Sphere"; x: 142; y: 0; scale: Qt.vector3d(0.4, 0.4, 0.4); col: index % 2 ? "#e63946" : "#3a86ff"; glow: 0.3; castsShadows: false } } }
            }
            Prim { source: "#Cylinder"; x: 200; y: 2200; z: 200; scale: Qt.vector3d(0.12, 4, 0.12); col: "#5a3d2a" }
            Prim { source: "#Cube"; x: 270; y: 2520; z: 200; scale: Qt.vector3d(1.4, 0.8, 0.05); col: lot.col; castsShadows: false
                   eulerRotation.y: Math.sin(root.time * 5) * 18 }
        }
    }

    component Pawn: Node {
        id: pawn
        property string character: "captain"
        property color col: "red"
        property real flap: 0      // Polly flying
        property real spin: 0      // Cheeky's flip (degrees)
        property real scuttle: 0   // walking/scuttling
        property real step: 0      // 0..1 through the current square
        property real cheer: 0     // 0..1 celebrating
        property real sad: 0       // 0..1 a bit glum (paying rent, the Kraken)
        property real seed: 0
        property bool active: false
        property bool onBase: true
        scale: Qt.vector3d(1.3, 1.3, 1.3)
        property real t: root.time + seed
        property real swing: pawn.scuttle > 0 ? Math.sin(pawn.step * Math.PI * 4) : 0
        property real hop: pawn.cheer * Math.abs(Math.sin(pawn.t * 9)) * 26
        property real blink: (pawn.t % 3.7) < 0.12 ? 0.15 : 1
        Node {
            visible: pawn.onBase
            Prim { source: "#Cylinder"; y: 7; scale: Qt.vector3d(0.85, 0.14, 0.85); col: Qt.darker(pawn.col, 1.3) }
            Prim { source: "#Cylinder"; y: 15; scale: Qt.vector3d(0.8, 0.03, 0.8); col: pawn.col; castsShadows: false }
            Prim { source: "#Cylinder"; y: 14.5; scale: Qt.vector3d(0.88, 0.02, 0.88); col: "#ffcc33"; castsShadows: false }
        }
        Prim { source: "#Cylinder"; visible: pawn.active; y: 3; castsShadows: false
               scale: Qt.vector3d(1.25 + 0.12 * Math.sin(root.time * 6), 0.02, 1.25 + 0.12 * Math.sin(root.time * 6)); col: "#ffd60a"; glow: 0.8 }
        Prim { source: "#Cone"; visible: pawn.active; y: 250 + Math.sin(root.time * 5) * 12; eulerRotation.x: 180; castsShadows: false
               scale: Qt.vector3d(0.35, 0.45, 0.35); col: pawn.col; glow: 0.3 }
        Node {  // on the map, a tall glowing marker so every pawn can be found from the sky
            visible: root.beacons
            Prim { source: "#Cylinder"; y: 300; scale: Qt.vector3d(0.25, 6, 0.25); col: pawn.col; glow: 0.6; castsShadows: false }
            Prim { source: "#Sphere"; y: 620 + Math.sin(root.time * 3) * 20; scale: Qt.vector3d(2.2, 2.2, 2.2); col: pawn.col; glow: 0.7; castsShadows: false }
        }

        // ---- the Captain: tricorn hat, eye patch, beard, coat, belt, cutlass; marches, looks about, waves his hat
        Node {
            visible: pawn.character === "captain"
            y: 16 + pawn.hop - pawn.sad * 3
            eulerRotation.x: pawn.sad * 10
            Repeater3D { model: 2
                Node { x: index ? 9 : -9; y: 38; eulerRotation.x: (index ? 1 : -1) * pawn.swing * 38
                    Prim { source: "#Cylinder"; y: -17; scale: Qt.vector3d(0.13, 0.34, 0.13); col: "#3a3550" }
                    Prim { source: "#Cube"; y: -33; z: 4; scale: Qt.vector3d(0.17, 0.1, 0.27); col: "#3b2a1a" } } }
            Prim { source: "#Cone"; y: 28; scale: Qt.vector3d(0.52, 0.34, 0.46); col: Qt.darker(pawn.col, 1.1) }
            Prim { source: "#Cylinder"; y: 58; scale: Qt.vector3d(0.42, 0.4, 0.36); col: pawn.col }
            Prim { source: "#Cylinder"; y: 45; scale: Qt.vector3d(0.44, 0.07, 0.38); col: "#2d2840"; castsShadows: false }
            Prim { source: "#Cube"; y: 45; z: 19; scale: Qt.vector3d(0.09, 0.08, 0.03); col: "#ffcc33"; glow: 0.3; castsShadows: false }
            Repeater3D { model: 2
                Prim { source: "#Sphere"; y: 56 + index * 10; z: 18; scale: Qt.vector3d(0.05, 0.05, 0.03); col: "#ffcc33"; castsShadows: false } }
            Prim { source: "#Cube"; x: -23; y: 30; z: 4; eulerRotation.z: -12; scale: Qt.vector3d(0.035, 0.46, 0.08); col: "#cfd8e3"; rough: 0.2; castsShadows: false }
            Prim { source: "#Cube"; x: -21; y: 52; z: 4; scale: Qt.vector3d(0.14, 0.04, 0.12); col: "#ffcc33"; castsShadows: false }
            Repeater3D { model: 2
                Node { x: index ? 24 : -24; y: 74
                       eulerRotation.x: (1 - pawn.cheer) * ((index ? -1 : 1) * pawn.swing * 42 + (index ? 0 : -8 * Math.sin(pawn.t * 1.1)))
                       eulerRotation.z: (index ? 1 : -1) * (8 + pawn.cheer * (140 + 20 * Math.sin(pawn.t * 12 + index * 3)))
                    Prim { source: "#Cylinder"; y: -15; scale: Qt.vector3d(0.12, 0.3, 0.12); col: pawn.col }
                    Prim { source: "#Cylinder"; y: -30; scale: Qt.vector3d(0.13, 0.05, 0.13); col: "#ffffff"; castsShadows: false }
                    Prim { source: "#Sphere"; y: -36; scale: Qt.vector3d(0.11, 0.11, 0.11); col: "#ffdcb8" } } }
            Node {
                y: 94
                eulerRotation.y: Math.sin(pawn.t * 0.7) * 28 * (1 - pawn.scuttle)
                eulerRotation.x: pawn.sad * 18 - pawn.cheer * 10
                Prim { source: "#Sphere"; scale: Qt.vector3d(0.37, 0.37, 0.37); col: "#ffdcb8" }
                Prim { source: "#Sphere"; y: -1; z: 18; scale: Qt.vector3d(0.08, 0.08, 0.08); col: "#f4b78e"; castsShadows: false }
                Prim { source: "#Sphere"; x: 7; y: 5; z: 16; scale: Qt.vector3d(0.06, 0.07 * pawn.blink, 0.04); col: "#2d2840"; castsShadows: false }
                Prim { source: "#Cylinder"; x: -7; y: 5; z: 17; eulerRotation.x: 90; scale: Qt.vector3d(0.11, 0.02, 0.11); col: "#2d2840"; castsShadows: false }
                Prim { source: "#Cylinder"; y: 9; eulerRotation.z: -18; scale: Qt.vector3d(0.38, 0.015, 0.38); col: "#2d2840"; castsShadows: false }
                Prim { source: "#Sphere"; y: -11; z: 7; scale: Qt.vector3d(0.3, 0.2 + pawn.cheer * 0.03, 0.22); col: "#6b3e1e" }
                Prim { source: "#Cube"; y: -5; z: 18; scale: Qt.vector3d(0.12 + pawn.cheer * 0.06, 0.02, 0.02); col: "#7a2e1e"; castsShadows: false }
                Node {
                    y: 17 + pawn.cheer * 22 * Math.abs(Math.sin(pawn.t * 9))
                    x: pawn.cheer * 16
                    eulerRotation.z: -pawn.cheer * 25
                    Prim { source: "#Cylinder"; scale: Qt.vector3d(0.6, 0.04, 0.6); col: "#2b2540" }
                    Prim { source: "#Cylinder"; y: 1.5; scale: Qt.vector3d(0.62, 0.02, 0.62); col: "#ffcc33"; castsShadows: false }
                    Prim { source: "#Cylinder"; y: 9; scale: Qt.vector3d(0.36, 0.17, 0.36); col: "#2b2540" }
                    Repeater3D { model: 3
                        Node { eulerRotation.y: index * 120
                            Prim { source: "#Cube"; y: 6; z: 25; eulerRotation.x: -55; scale: Qt.vector3d(0.38, 0.13, 0.03); col: "#2b2540"; castsShadows: false } } }
                    Prim { source: "#Sphere"; y: 9; z: 18; scale: Qt.vector3d(0.08, 0.08, 0.04); col: "white"; castsShadows: false }
                }
            }
        }

        // ---- Polly the parrot: crest, cheeks, hooked beak, long tail; bobs and tilts her head, flaps to fly
        Node {
            visible: pawn.character === "parrot"
            y: 16 + pawn.hop + (pawn.flap > 0 ? 0 : Math.abs(Math.sin(pawn.t * 2.2)) * 3)
            eulerRotation.x: pawn.flap * 28 - pawn.sad * 6
            property real wing: pawn.flap > 0 ? 45 + 55 * Math.sin(pawn.t * 26)
                              : pawn.cheer > 0.05 ? 70 + 40 * Math.sin(pawn.t * 22) : 6 + 5 * Math.sin(pawn.t * 1.8)
            Repeater3D { model: 2
                Node { x: index ? 8 : -8; y: 14; visible: pawn.flap < 0.5
                    Prim { source: "#Cylinder"; y: -6; scale: Qt.vector3d(0.04, 0.16, 0.04); col: "#f59e0b"; castsShadows: false }
                    Prim { source: "#Cube"; y: -13; z: 4; scale: Qt.vector3d(0.1, 0.03, 0.14); col: "#f59e0b"; castsShadows: false } } }
            Node { y: 32; z: -16; eulerRotation.x: -38 + Math.sin(pawn.t * 3) * 6
                Repeater3D { model: 3
                    Prim { source: "#Cube"; y: -22; x: (index - 1) * 5; eulerRotation.z: (index - 1) * 14; scale: Qt.vector3d(0.08, 0.5, 0.025)
                           col: index === 1 ? Qt.darker(pawn.col, 1.3) : (index ? "#ffd43b" : "#3a86ff"); castsShadows: false } } }
            Prim { source: "#Sphere"; y: 52; scale: Qt.vector3d(0.5, 0.64, 0.46); col: pawn.col }
            Prim { source: "#Sphere"; y: 47; z: 13; scale: Qt.vector3d(0.32, 0.44, 0.2); col: "#ffe066"; castsShadows: false }
            Repeater3D { model: 2
                Node { x: index ? 22 : -22; y: 70; eulerRotation.z: (index ? 1 : -1) * parent.wing
                    Prim { source: "#Sphere"; y: -16; scale: Qt.vector3d(0.12, 0.44, 0.32); col: Qt.darker(pawn.col, 1.2) }
                    Prim { source: "#Sphere"; y: -34; z: -4; scale: Qt.vector3d(0.08, 0.2, 0.22); col: index ? "#3a86ff" : "#ffd43b"; castsShadows: false } } }
            Node { y: 96; z: 4
                   eulerRotation.z: Math.sin(pawn.t * 1.7) * 14
                   eulerRotation.y: Math.sin(pawn.t * 0.9) * 30 * (1 - pawn.flap)
                   eulerRotation.x: pawn.sad * 15
                Prim { source: "#Sphere"; scale: Qt.vector3d(0.38, 0.38, 0.38); col: Qt.lighter(pawn.col, 1.15) }
                Repeater3D { model: 2
                    Node { x: index ? 11 : -11; y: 3; z: 13
                        Prim { source: "#Sphere"; y: -6; scale: Qt.vector3d(0.13, 0.12, 0.06); col: "white"; castsShadows: false }
                        Prim { source: "#Sphere"; y: 3; scale: Qt.vector3d(0.12, 0.12 * pawn.blink, 0.1); col: "white"; castsShadows: false }
                        Prim { source: "#Sphere"; y: 3; z: 4; scale: Qt.vector3d(0.06, 0.06 * pawn.blink, 0.05); col: "#2d2840"; castsShadows: false } } }
                Prim { source: "#Cone"; y: -2; z: 19; eulerRotation.x: 105; scale: Qt.vector3d(0.15, 0.24, 0.15); col: "#ffb703"; castsShadows: false }
                Prim { source: "#Cone"; y: -8; z: 16; eulerRotation.x: 80 + pawn.cheer * 25 * Math.abs(Math.sin(pawn.t * 14)); scale: Qt.vector3d(0.1, 0.14, 0.1); col: "#e09400"; castsShadows: false }
                Repeater3D { model: 3
                    Prim { source: "#Cone"; y: 16; z: -2 - index * 4; eulerRotation.x: -25 - index * 12; eulerRotation.z: (index - 1) * 10
                           scale: Qt.vector3d(0.08, 0.22, 0.08); col: index === 1 ? "#ff5d5d" : "#ffcc33"; castsShadows: false } }
            }
        }

        // ---- Crabby: shell with spots, snapping pincers, wobbly eye stalks, six scuttling legs
        Node {
            visible: pawn.character === "crab"
            y: 16 + pawn.hop - pawn.sad * 2
            x: Math.sin(pawn.t * (pawn.scuttle > 0 ? 18 : 1.5)) * (pawn.scuttle > 0 ? 3 : 1.2)
            property real snap: Math.abs(Math.sin(pawn.t * (pawn.cheer > 0.05 ? 14 : 2.4)))
            Repeater3D { model: 6
                Node { x: (index % 2 ? 1 : -1) * 32; y: 24; z: -20 + Math.floor(index / 2) * 18
                       eulerRotation.z: (index % 2 ? -1 : 1) * (25 + 20 * Math.sin(pawn.t * (pawn.scuttle > 0 ? 22 : 3) + index * 1.3))
                    Prim { source: "#Cube"; x: (index % 2 ? 1 : -1) * 15; scale: Qt.vector3d(0.32, 0.06, 0.06); col: Qt.darker(pawn.col, 1.25); castsShadows: false }
                    Node { x: (index % 2 ? 1 : -1) * 30; eulerRotation.z: (index % 2 ? -1 : 1) * -70
                        Prim { source: "#Cube"; x: (index % 2 ? 1 : -1) * 10; scale: Qt.vector3d(0.24, 0.05, 0.05); col: Qt.darker(pawn.col, 1.4); castsShadows: false } } } }
            Prim { source: "#Sphere"; y: 30; scale: Qt.vector3d(0.95, 0.44, 0.72); col: pawn.col }
            Prim { source: "#Sphere"; y: 37; z: -4; scale: Qt.vector3d(0.76, 0.3, 0.56); col: Qt.lighter(pawn.col, 1.12); castsShadows: false }
            Repeater3D { model: 4
                Prim { source: "#Sphere"; x: [-22, 18, -4, 28][index]; y: 44; z: [-8, -14, 2, 4][index]; scale: Qt.vector3d(0.09, 0.05, 0.09)
                       col: Qt.lighter(pawn.col, 1.4); castsShadows: false } }
            Prim { source: "#Cube"; y: 22 + pawn.cheer * 2; z: 34; scale: Qt.vector3d(0.2 + pawn.cheer * 0.1, 0.03, 0.02); col: "#2d2840"; castsShadows: false }
            Repeater3D { model: 2
                Node { x: index ? 40 : -40; y: 34; z: 16
                       eulerRotation.z: (index ? 1 : -1) * (pawn.cheer * 65 - 12)
                       eulerRotation.x: -8 + Math.sin(pawn.t * 2 + index) * 8
                    Prim { source: "#Cylinder"; x: (index ? 1 : -1) * 10; y: 7; eulerRotation.z: (index ? -1 : 1) * 55; scale: Qt.vector3d(0.09, 0.28, 0.09); col: Qt.darker(pawn.col, 1.1) }
                    Node { x: (index ? 1 : -1) * 24; y: 18; z: 6
                        Prim { source: "#Sphere"; scale: Qt.vector3d(0.32, 0.25, 0.26); col: Qt.lighter(pawn.col, 1.08) }
                        Node { y: 6; z: 10; eulerRotation.x: -(10 + parent.parent.parent.snap * 30)
                            Prim { source: "#Cube"; z: 9; scale: Qt.vector3d(0.12, 0.07, 0.24); col: Qt.lighter(pawn.col, 1.08); castsShadows: false } }
                        Prim { source: "#Cube"; y: -5; z: 17; scale: Qt.vector3d(0.11, 0.06, 0.2); col: Qt.lighter(pawn.col, 1.08); castsShadows: false } } } }
            Repeater3D { model: 2
                Node { x: index ? 13 : -13; y: 44; z: 18
                       eulerRotation.z: Math.sin(pawn.t * 2.6 + index * 2) * 16
                       eulerRotation.x: Math.sin(pawn.t * 1.9 + index) * 10
                    Prim { source: "#Cylinder"; y: 14; scale: Qt.vector3d(0.05, 0.28, 0.05); col: Qt.darker(pawn.col, 1.2); castsShadows: false }
                    Prim { source: "#Sphere"; y: 31; scale: Qt.vector3d(0.15, 0.15 * pawn.blink, 0.15); col: "white"; castsShadows: false }
                    Prim { source: "#Sphere"; y: 32; z: 6; scale: Qt.vector3d(0.08, 0.08 * pawn.blink, 0.06); col: "#2d2840"; castsShadows: false } } }
        }

        // ---- Cheeky Monkey: bandana, big ears, muzzle, curly tail; scratches his head, flips between squares
        Node {
            visible: pawn.character === "monkey"
            y: 16 + pawn.hop - pawn.sad * 3
            Node {
                y: 55; eulerRotation.x: pawn.spin
                Node { y: -55
                    Repeater3D { model: 2
                        Node { x: index ? 9 : -9; y: 30; eulerRotation.x: (index ? 1 : -1) * pawn.swing * 40
                            Prim { source: "#Cylinder"; y: -12; scale: Qt.vector3d(0.12, 0.26, 0.12); col: "#8b5a2b" }
                            Prim { source: "#Sphere"; y: -26; z: 5; scale: Qt.vector3d(0.14, 0.08, 0.22); col: "#ecc9a0"; castsShadows: false } } }
                    Prim { source: "#Sphere"; y: 46; scale: Qt.vector3d(0.5, 0.6, 0.46); col: "#8b5a2b" }
                    Prim { source: "#Sphere"; y: 44; z: 13; scale: Qt.vector3d(0.32, 0.42, 0.22); col: "#ecc9a0"; castsShadows: false }
                    Repeater3D { model: 6
                        Prim { source: "#Sphere"; castsShadows: false; col: "#8b5a2b"
                               x: Math.sin(pawn.t * 2.2 + index * 0.6) * index * 2.5
                               y: 30 + index * 9 - (index > 3 ? (index - 3) * 9 : 0)
                               z: -22 - index * 6 + (index > 3 ? (index - 3) * 12 : 0)
                               scale: Qt.vector3d(0.09, 0.09, 0.09) } }
                    Repeater3D { model: 2
                        Node { x: index ? 22 : -22; y: 62
                               property bool scratching: index === 1 && pawn.scuttle === 0 && pawn.cheer < 0.05 && Math.sin(pawn.t * 0.45) > 0.7
                               eulerRotation.x: pawn.cheer > 0.05 ? 0 : scratching ? -150 : (index ? -1 : 1) * pawn.swing * 50
                               eulerRotation.z: scratching ? -(25 + 12 * Math.sin(pawn.t * 18))
                                               : (index ? 1 : -1) * (18 + pawn.cheer * (135 + 25 * Math.sin(pawn.t * 14 + index * 3)))
                            Prim { source: "#Cylinder"; y: -16; scale: Qt.vector3d(0.1, 0.32, 0.1); col: "#8b5a2b" }
                            Prim { source: "#Sphere"; y: -34; scale: Qt.vector3d(0.11, 0.11, 0.11); col: "#ecc9a0"; castsShadows: false } } }
                    Node { y: 90; eulerRotation.z: Math.sin(pawn.t * 2.3) * 9; eulerRotation.x: pawn.sad * 16
                        Prim { source: "#Sphere"; scale: Qt.vector3d(0.48, 0.46, 0.46); col: "#8b5a2b" }
                        Prim { source: "#Sphere"; y: -3; z: 13; scale: Qt.vector3d(0.38, 0.3, 0.24); col: "#ecc9a0"; castsShadows: false }
                        Prim { source: "#Sphere"; y: -9; z: 19; scale: Qt.vector3d(0.26, 0.17, 0.18); col: "#ecc9a0"; castsShadows: false }
                        Repeater3D { model: 2
                            Node { x: index ? 26 : -26; y: 3
                                Prim { source: "#Sphere"; scale: Qt.vector3d(0.19, 0.19, 0.08); col: "#8b5a2b" }
                                Prim { source: "#Sphere"; z: 2; scale: Qt.vector3d(0.11, 0.11, 0.06); col: "#ecc9a0"; castsShadows: false } } }
                        Repeater3D { model: 2
                            Node { x: index ? 8 : -8; y: 5; z: 20
                                Prim { source: "#Sphere"; scale: Qt.vector3d(0.1, 0.1 * pawn.blink, 0.06); col: "white"; castsShadows: false }
                                Prim { source: "#Sphere"; z: 3; scale: Qt.vector3d(0.05, 0.05 * pawn.blink, 0.04); col: "#2d2840"; castsShadows: false } } }
                        Prim { source: "#Cube"; y: -13 + pawn.sad * 2; z: 27; scale: Qt.vector3d(0.12 + pawn.cheer * 0.08, 0.02 + pawn.cheer * 0.03, 0.02); col: "#5a2d1a"; castsShadows: false }
                        Prim { source: "#Cylinder"; y: 13; scale: Qt.vector3d(0.5, 0.08, 0.5); col: pawn.col; castsShadows: false }
                        Repeater3D { model: 2
                            Prim { source: "#Cube"; y: 12 - index * 4; z: -25; eulerRotation.x: 30 + index * 25 + Math.sin(pawn.t * 4) * 8
                                   scale: Qt.vector3d(0.08, 0.04, 0.2); col: pawn.col; castsShadows: false } }
                    }
                }
            }
        }
    }

    component Die: Node {
        id: die
        property int kind: 0
        scale: Qt.vector3d(1.5, 1.5, 1.5)
        Prim { source: "#Cube"; scale: Qt.vector3d(0.72, 0.72, 0.72); col: "#fffdf6"; rough: 0.3 }
        Repeater3D {
            // top 1, bottom 6, right 2, left 5, front 3, back 4 (physical faces)
            model: [[0, 37, 0, -90, 0, 1], [0, -37, 0, 90, 0, 6], [37, 0, 0, 0, 90, 2], [-37, 0, 0, 0, -90, 5],
                    [0, 0, 37, 0, 0, 3], [0, 0, -37, 0, 180, 4]]
            Model {
                source: "#Rectangle"; castsShadows: false
                position: Qt.vector3d(modelData[0], modelData[1], modelData[2])
                eulerRotation: Qt.vector3d(modelData[3], modelData[4], 0)
                scale: Qt.vector3d(0.68, 0.68, 1)
                materials: PrincipledMaterial {
                    roughness: 0.3
                    baseColorMap: Texture {
                        source: "@@DICE@@"
                        scaleU: 1 / 6; scaleV: 1 / 5
                        positionU: (root.dieFaces[die.kind][modelData[5] - 1] - 1) / 6
                        positionV: 1 - (die.kind + 1) / 5
                    }
                }
            }
        }
    }

    View3D {
        id: view
        objectName: "view"
        anchors.fill: parent
        camera: cam
        environment: SceneEnvironment {
            clearColor: root.night ? "#1d2747" : "#a9dcff"
            backgroundMode: SceneEnvironment.SkyBoxCubeMap
            skyBoxCubeMap: CubeMapTexture { source: root.night ? "@@SKYNIGHT@@" : "@@SKYDAY@@" }
            antialiasingMode: root.lowQuality ? SceneEnvironment.NoAA : SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.Medium
            fog: Fog { enabled: true; color: root.night ? "#1d2747" : "#cbe9ff"; depthEnabled: true; depthNear: 16000; depthFar: 52000 }
        }
        PerspectiveCamera { id: cam; objectName: "cam"; fieldOfView: 52; clipFar: 90000;
                            // the higher the camera, the further away its near plane: keeps depth precise
                            // enough that nothing flickers, even on laptop graphics
                            clipNear: Math.max(20, Math.min(1500, position.y * 0.08)); frustumCullingEnabled: true
                            position: Qt.vector3d(0, 9500, 7000); eulerRotation.x: -50 }
        // The sun swings round with the camera, so whatever you're looking at is lit from the front,
        // and a soft light follows the player whose turn it is - nobody is ever left in the dark.
        DirectionalLight {
            eulerRotation: Qt.vector3d(root.night ? -62 : -52, root.sunYaw, 0)
            brightness: root.night ? 0.22 : 0.8
            color: root.night ? "#9fb4ff" : "#fff4e2"
            castsShadow: !root.lowQuality; shadowMapQuality: Light.ShadowMapQualityHigh; shadowFactor: root.night ? 25 : 40
            shadowMapFar: 26000; shadowBias: 12
        }
        DirectionalLight { eulerRotation: Qt.vector3d(-30, root.sunYaw + 165, 0); brightness: root.night ? 0.1 : 0.25 }
        PointLight {
            position: root.focusPos.plus(Qt.vector3d(0, root.night ? 700 : 900, 0))
            color: root.night ? "#ffd9a0" : "#fff6e8"
            brightness: root.night ? 6 : 1.4
            quadraticFade: 0.4
            castsShadow: false
        }
"""

QML_TAIL = r"""
    }
}
"""


def _box(pos, size, col, extra: str = "") -> str:
    x, y, z = pos
    return (f'Prim {{ source: "#Cube"; position: {v3(x, y, z)}; scale: {sc(*size)}; col: "{col}"{"; " + extra if extra else ""} }}\n')


def _model(src: str, pos, size, col, extra: str = "") -> str:
    x, y, z = pos
    return (f'Prim {{ source: "{src}"; position: {v3(x, y, z)}; scale: {sc(*size)}; col: "{col}"{"; " + extra if extra else ""} }}\n')


RAW_TEXTURES = ("texBoard", "texSigns", "texDice")
MID_SHAPES = {"midSphere": "#Sphere", "midCylinder": "#Cylinder", "midCone": "#Cone"}


class _Packs:
    """The instance tables of the scene being built: each Model drawn with PackedInstances gets a
    name here, and CityView hands it its table once the scene has loaded."""
    tables: dict[str, np.ndarray] = {}

    @classmethod
    def add(cls, table: np.ndarray | None) -> str:
        name = f"pack{len(cls.tables)}"
        cls.tables[name] = table
        return name


def _shape(src: str) -> str:
    if src in ("#Sphere", "#Cylinder"):  # many copies of a small thing: the low-detail shapes are plenty
        return f"geometry: {'LowSphere' if src == '#Sphere' else 'LowCylinder'} {{}}"
    return f'source: "{src}"'


def _instances(src: str, entries, extra: str = "", rough: float = 0.8) -> str:
    """One draw call for many copies (position (m), scale, colour, optional rotation)."""
    if not entries:
        return ""
    pos = np.array([p for p, _s, _c, _r in entries], dtype=np.float64) * 100
    scale = np.array([s for _p, s, _c, _r in entries], dtype=np.float64)
    rot = np.array([r or (0, 0, 0) for _p, _s, _c, r in entries], dtype=np.float64)
    rgba = np.array([linear_rgba(c) for _p, _s, c, _r in entries], dtype=np.float64)
    name = _Packs.add(instance_table(pos, scale, rot, rgba))
    return (f'Model {{ {_shape(src)}\n {extra}\n instancing: PackedInstances {{ objectName: "{name}" }}\n'
            f' materials: PrincipledMaterial {{ baseColor: "white"; roughness: {rough} }} }}\n')


def _moving_instances(src: str, name: str, rough: str, extra: str, material: str) -> str:
    """A Model whose copies move every frame (the crowds and the traffic): CityView refills it."""
    _Packs.tables[name] = None
    return (f'Model {{ {_shape(src)}\n {extra}\n instancing: PackedInstances {{ objectName: "{name}" }}\n'
            f' materials: PrincipledMaterial {{ baseColor: "white"; roughness: {rough}; {material} }} }}\n')


def _instanced_parts(entries: list[str], source: str, rough: str, extra: str, material: str) -> str:
    """One model drawn many times (one draw call): entries are InstanceListEntry texts."""
    if not entries:
        return ""
    shape = _shape(source.strip('"'))
    return (f'Model {{ {shape}\n {extra}\n instancing: InstanceList {{ instances: [\n' + ",\n".join(entries)
            + f'\n] }}\n materials: PrincipledMaterial {{ baseColor: "white"; roughness: {rough}; {material} }} }}\n')


class CityBuilder:
    """Writes the QML for the whole city (static scenery generated once from a fixed seed)."""

    def __init__(self, geo, squares, board_url: str, sign_url: str, windows_url: str, dice_url: str,
                 die_faces: list[list[int]]):
        self.geo = geo
        self.squares = squares
        self.board_url = board_url
        self.sign_url = sign_url
        self.windows_url = windows_url
        self.dice_url = dice_url
        self.die_faces = die_faces
        self.rng = random.Random(20)
        self.routes: list[list[list[float]]] = []
        self.urls: dict[str, str] = {}
        self.walkers: list = []
        self.fans: list = []
        self.cars: list = []
        self.spec: dict[str, list] = {"w": [], "f": [], "c": []}  # per instance entry: [pose, kind, x, y, z, side]
        self.spec_look: dict[str, list] = {"w": [], "f": [], "c": []}  # per instance entry: (scale, colour, model name)
        self.tables: dict[str, np.ndarray | None] = {}
        self.lot_poses: dict[int, tuple[float, float, float, float]] = {}
        self.buildings: list[tuple[float, float, float, float, float]] = []

    def route(self, pts) -> int:
        self.routes.append(pts)
        return len(self.routes) - 1

    def build(self) -> str:
        _Packs.tables = {}
        parts = [self._ground(), self._board(), self._plots(), self._roads(), self._city(), self._harbour(),
                 self._plaza(), self._traffic(), self._people(), self._sky(), self._details(), self._game_objects()]
        qml_head = QML_HEAD
        head = (qml_head.replace("@@WINDOWS@@", self.windows_url).replace("@@DICE@@", self.dice_url)
                .replace("@@SIGNS@@", self.sign_url)
                .replace("@@DIEFACES@@", repr(self.die_faces)))
        for key, url in self.urls.items():
            head = head.replace(key, url)
        self.tables = _Packs.tables
        body, self.bakes = bake_scene("".join(parts).replace("@@SIGNS@@", self.sign_url), linear_rgba,
                                      lambda c: QColor(c).darker(135).name())
        qml = (head + body + "".join(self._baked_model(k, key) for k, key in enumerate(self.bakes))
               + "".join(f'BakedMesh {{ id: {name}; objectName: "{name}" }}\n' for name in MID_SHAPES)
               + "".join(f'RawTexture {{ id: {name}; objectName: "{name}" }}\n' for name in RAW_TEXTURES) + QML_TAIL)
        # pictures that CityView hands over directly (see RawTexture) instead of from a file
        for name in RAW_TEXTURES:
            qml = qml.replace(f'source: "@@TEX:{name}@@"', f"textureData: {name}")
        # Qt's own sphere, cylinder and cone are very finely made; these look the same at this size
        for name, shape in MID_SHAPES.items():
            qml = qml.replace(f'source: "{shape}"', f"geometry: {name}")
        return qml

    def _baked_model(self, k: int, key: tuple) -> str:
        """The QML for one merged mesh of still scenery (see opoly_bake)."""
        if key == ("windows",):  # the buildings: window texture, lit windows at night
            shadows, mat = "true", (
                'roughness: 0.85\n'
                ' baseColorMap: Texture { source: "@@WINDOWS@@"; tilingModeHorizontal: Texture.Repeat; tilingModeVertical: Texture.Repeat }\n'
                ' emissiveMap: Texture { source: "@@LITWINDOWS@@"; tilingModeHorizontal: Texture.Repeat; tilingModeVertical: Texture.Repeat }\n'
                ' emissiveFactor: root.night ? Qt.vector3d(1.0, 0.85, 0.55) : Qt.vector3d(0, 0, 0)')
        elif key == ("roofs",):
            shadows, mat = "false", "roughness: 0.9"
        else:
            _plain, rough, glow, casts = key
            shadows = "!root.lowQuality" if casts else "false"
            mat = f"roughness: {rough}; emissiveFactor: Qt.vector3d({glow}, {glow}, {glow * 0.6:.3f})"
        mat = (mat.replace("@@WINDOWS@@", self.windows_url)
               .replace("@@LITWINDOWS@@", self.urls.get("@@LITWINDOWS@@", "")))
        return (f'Model {{ geometry: BakedMesh {{ objectName: "bake{k}" }}\n castsShadows: {shadows}\n'
                f' materials: PrincipledMaterial {{ baseColor: "white"; vertexColorsEnabled: true; cullMode: Material.NoCulling\n'
                f' {mat} }} }}\n')

    # -- pieces ---------------------------------------------------------------
    def _ground(self) -> str:
        top = QUAY_Z + 1.5
        return "".join([
            _model("#Rectangle", (0, -0.01, (top + 170) / 2), (340, 170 - top, 1), "#d9cfbf", "eulerRotation.x: -90; castsShadows: false"),
            _model("#Rectangle", (0, -0.03, (top + 500) / 2), (1000, 500 - top, 1), "#8fd18a", "eulerRotation.x: -90; castsShadows: false"),
        ])

    def _board(self) -> str:
        h = BOARD_HALF
        out = [
            # the brown rim: its top a clear 6 cm above the pavement and 2 cm below the board picture
            _box((0, (BOARD_TOP - 0.03) / 2, 0), (2 * h + 0.4, BOARD_TOP - 0.01, 2 * h + 0.4), "#8a5a35", "castsShadows: false"),
            f'Model {{ source: "#Rectangle"; position: {v3(0, BOARD_TOP, 0)}; eulerRotation.x: -90; '
            f'scale: {sc(2 * h, 2 * h, 1)}; castsShadows: false\n'
            f' materials: PrincipledMaterial {{ roughness: 0.75; baseColorMap: Texture {{ source: "{self.board_url}"; '
            f'generateMipmaps: true; mipFilter: Texture.Linear }} }} }}\n',
        ]
        # street-name signs: one per word square, at its outer front corner, facing pawns as they arrive
        k = 0
        for sq in self.squares:
            if sq.kind != "word":
                continue
            side = sq.index // (self.geo.side - 1)
            x, z = self.square_xz(sq.index)
            ox, oz = self.outward(side)
            dx, dz = self.path_dir(side)
            sx = x - ox * (TILE_DEPTH / 2 - 0.5) + dx * 2.2
            sz = z - oz * (TILE_DEPTH / 2 - 0.5) + dz * 2.2
            yaw = math.degrees(math.atan2(-dx, -dz))
            out.append(_model("#Cylinder", (sx, BOARD_TOP + 1.6, sz), (0.14, 3.2, 0.14), "#3a3550"))
            col, row = k % 4, k // 4
            for back in (0, 1):  # two one-sided panels back to back, so the word never reads mirrored
                bx, bz = (sx - dx * 0.03, sz - dz * 0.03) if back else (sx, sz)
                out.append(
                    f'Model {{ source: "#Rectangle"; position: {v3(bx, BOARD_TOP + 3.5, bz)}; eulerRotation.y: {yaw + 180 * back:.1f}; '
                    f'scale: {sc(2.6, 1.3, 1)}; castsShadows: false\n'
                    f' materials: PrincipledMaterial {{ roughness: 0.6; baseColorMap: Texture {{ source: "{self.sign_url}"; '
                    f'scaleU: 0.25; scaleV: 0.2; positionU: {col * 0.25}; positionV: {1 - (row + 1) * 0.2:.2f} }} }} }}\n')
            k += 1
        return "".join(out)

    def _plots(self) -> str:
        """The buildings behind every square that isn't for sale: shops, an arcade, a bank, a jail..."""
        out = []
        looks = {"map": ("#8ecae6", 9.0, "#1f6fb8")}
        rng = random.Random(9)
        for sq in self.squares[:4 * (self.geo.side - 1)]:
            if sq.kind not in looks:
                continue
            x, z = self.lot_xz(sq.index)
            side = sq.index // (self.geo.side - 1)
            ox, oz = self.outward(side)
            col, hgt, glow = looks[sq.kind]
            out.append(f'Building {{ position: {v3(x, BOARD_TOP, z)}; w: 5.4; d: 5.4; h: {hgt}; col: "{col}" }}\n')
            sw = (4.4, 1.0, 0.25) if side in (0, 2) else (0.25, 1.0, 4.4)
            out.append(_box((x + ox * 2.85, BOARD_TOP + 4.4, z + oz * 2.85), sw, glow, "glow: 0.7; castsShadows: false"))
            aw = (5.0, 0.2, 1.2) if side in (0, 2) else (1.2, 0.2, 5.0)
            out.append(_box((x + ox * 3.2, BOARD_TOP + 3.0, z + oz * 3.2), aw, rng.choice(SHIRTS), "castsShadows: false"))
        return "".join(out)

    def _roads(self) -> str:
        out = []
        mid = (ROAD_IN + ROAD_OUT) / 2
        w = ROAD_OUT - ROAD_IN
        span = 2 * ROAD_OUT
        for dx, dz, sx, sz in ((0, mid, span, w), (0, -mid, span, w), (mid, 0, w, span), (-mid, 0, w, span)):
            out.append(_box((dx, 0.0, dz), (sx, 0.04, sz), "#4a4e5a", "castsShadows: false"))
        # the pavement round the board starts where the board's rim ends, so they never overlap
        for half, width in ((BOARD_HALF + 1.1, 1.8), (ROAD_OUT + 1.5, 3.0)):
            span = 2 * (half + width / 2)
            for dx, dz, sx, sz in ((0, half, span, width), (0, -half, span, width), (half, 0, width, span), (-half, 0, width, span)):
                out.append(_box((dx, 0.07, dz), (sx, 0.14, sz), "#e8e2d6", "castsShadows: false"))
        far = 170.0
        streets = ((0, (WALK_OUT + far) / 2, 9, far - WALK_OUT), ((WALK_OUT + far) / 2, 0, far - WALK_OUT, 9),
                   (-(WALK_OUT + far) / 2, 0, far - WALK_OUT, 9))
        for x, z, sx, sz in streets:
            out.append(_box((x, 0.0, z), (sx, 0.04, sz), "#4a4e5a", "castsShadows: false"))
        marks = []
        n = 26
        for k in range(n):
            u = -mid + (k + 0.5) * (2 * mid) / n
            marks += [((u, 0.03, mid), (2.0, 0.02, 0.25), "#ffffff", None), ((u, 0.03, -mid), (2.0, 0.02, 0.25), "#ffffff", None),
                      ((mid, 0.03, u), (0.25, 0.02, 2.0), "#ffffff", None), ((-mid, 0.03, u), (0.25, 0.02, 2.0), "#ffffff", None)]
        for k in range(8):
            off = -3.5 + k
            marks += [((off, 0.03, mid), (0.6, 0.02, w - 1.0), "#ffffff", None),
                      ((mid, 0.03, off), (w - 1.0, 0.02, 0.6), "#ffffff", None),
                      ((-mid, 0.03, off), (w - 1.0, 0.02, 0.6), "#ffffff", None)]
        out.append(_instances("#Cube", marks, "castsShadows: false", 0.9))
        poles, lamps = [], []
        for k in range(12):
            u = -ROAD_OUT + 3 + k * (2 * ROAD_OUT - 6) / 11
            for x, z in ((u, ROAD_OUT + 0.6), (u, -ROAD_OUT - 0.6), (ROAD_OUT + 0.6, u), (-ROAD_OUT - 0.6, u)):
                poles.append(((x, 2.6, z), (0.18, 5.2, 0.18), "#3a3550", None))
                lamps.append(((x, 5.3, z), (0.6, 0.6, 0.6), "#fff3b0", None))
        out.append(_instances("#Cylinder", poles, "castsShadows: false"))
        out.append(_instances("#Sphere", lamps, "castsShadows: false", 0.2).replace(
            "roughness: 0.2 }", "roughness: 0.2; emissiveFactor: root.night ? Qt.vector3d(1.6, 1.4, 0.8) : Qt.vector3d(0.15, 0.15, 0.1) }"))
        return "".join(out)

    def _city(self) -> str:
        out = []
        rng = self.rng
        trunks, crowns = [], []
        greens = ["#3fbf5f", "#2fa64f", "#57cc72"]
        # a continuous row of big buildings facing the ring road (south, east and west)
        front = WALK_OUT + 0.5
        for side in ("s", "e", "w"):
            u = -front - 12.0
            while u < front + 12.0:
                width = rng.uniform(8.0, 13.0)
                c = u + width / 2
                u += width + rng.uniform(0.6, 1.6)
                if c + width / 2 > front + 12.5:
                    break  # leave room for the city blocks beyond
                if abs(c) < 6.0 + width / 2:
                    continue  # the side street
                depth = rng.uniform(10.0, 14.0)
                hgt = rng.uniform(12.0, 24.0)
                col = rng.choice(PALETTE)
                if side == "s":
                    x, z, w, d = c, front + depth / 2, width, depth
                elif side == "e":
                    x, z, w, d = front + depth / 2, c, depth, width
                else:
                    x, z, w, d = -front - depth / 2, c, depth, width
                if side != "s" and (z - width / 2 < QUAY_Z + 1 or z + width / 2 > front - 0.5):
                    continue  # the harbour, or the corner the south row already fills
                out.append(f'Building {{ position: {v3(x, 0, z)}; w: {w:.2f}; d: {d:.2f}; h: {hgt:.2f}; col: "{col}" }}\n')
                self.buildings.append((x, z, w, d, hgt))
                if rng.random() < 0.5:  # a shop awning on the pavement side
                    if side == "s":
                        out.append(_box((x, 3.4, z - d / 2 - 0.9), (w * 0.8, 0.25, 1.8), rng.choice(SHIRTS), "castsShadows: false"))
                    else:
                        sgn = -1 if side == "e" else 1
                        out.append(_box((x + sgn * (w / 2 + 0.9), 3.4, z), (1.8, 0.25, d * 0.8), rng.choice(SHIRTS), "castsShadows: false"))
        # the rest of the city: a grid of blocks, taller further out, with little parks
        step = 18.0
        for gx in range(-7, 8):
            for gz in range(-7, 8):
                cx, cz = gx * step, gz * step
                dist = max(abs(cx), abs(cz))
                if dist < front + 22 or cz < QUAY_Z - 2:
                    continue
                if abs(cx) < 8 and cz > 0 or abs(cz) < 8 and abs(cx) > front:
                    continue
                if rng.random() < 0.18:
                    for _ in range(4):
                        tx, tz = cx + rng.uniform(-6, 6), cz + rng.uniform(-6, 6)
                        hgt = rng.uniform(5.0, 8.0)
                        trunks.append(((tx, hgt * 0.35, tz), (0.5, hgt * 0.7, 0.5), "#7a4a22", None))
                        crowns.append(((tx, hgt * 0.85, tz), (4.5, 4.5, 4.5), rng.choice(greens), None))
                    out.append(_box((cx, 0.03, cz), (15.5, 0.06, 15.5), "#8fd18a", "castsShadows: false"))
                    continue
                w, d = rng.uniform(10.0, 15.0), rng.uniform(10.0, 15.0)
                hgt = rng.uniform(16.0, 30.0) + max(0.0, dist - 75) * rng.uniform(0.2, 0.7)
                out.append(f'Building {{ position: {v3(cx, 0, cz)}; w: {w:.2f}; d: {d:.2f}; h: {hgt:.2f}; col: "{rng.choice(PALETTE)}" }}\n')
                self.buildings.append((cx, cz, w, d, hgt))
        # trees along the outer pavement
        for k in range(18):
            u = -ROAD_OUT + 2 + k * (2 * ROAD_OUT - 4) / 17
            for x, z in ((u, ROAD_OUT + 2.4), (ROAD_OUT + 2.4, u), (-ROAD_OUT - 2.4, u)):
                if abs(u) < 6.0 or (x != u and u < QUAY_Z + 2):
                    continue
                trunks.append(((x, 1.6, z), (0.4, 3.2, 0.4), "#7a4a22", None))
                crowns.append(((x, 4.2, z), (3.0, 3.2, 3.0), rng.choice(greens), None))
        out.append(_instances("#Cylinder", trunks))
        out.append(_instances("#Sphere", crowns, rough=0.9))
        return "".join(out)

    def _harbour(self) -> str:
        out = [
            _box((0, -0.35, QUAY_Z - 160), (700, 0.4, 320), "#2f8fd0", "castsShadows: false"),
            _box((0, -0.2, QUAY_Z + 0.8), (300, 0.5, 2.0), "#b9a98f", "castsShadows: false"),
        ]
        for x in (-50, -14, 52):
            out.append(_box((x, -0.05, QUAY_Z - 10), (4.0, 0.4, 20), "#a07850", "castsShadows: false"))
        rng = random.Random(3)
        rip = [((rng.uniform(-200, 200), -0.12, rng.uniform(QUAY_Z - 220, QUAY_Z - 4)), (rng.uniform(2.0, 6.0), 0.02, 0.35), "#ffffff", None)
               for _ in range(160)]
        out.append(_instances("#Cube", rip, "castsShadows: false", 0.3))
        for x, z, yaw, sail, ph in ((-32, QUAY_Z - 22, 80, "#ffffff", 0), (20, QUAY_Z - 38, -70, "#2d2840", 1.5),
                                    (70, QUAY_Z - 18, 95, "#ffe7a3", 3.0), (-90, QUAY_Z - 55, 20, "#ff9ecf", 4.0)):
            out.append(f'Ship {{ position: {v3(x, 0, z)}; eulerRotation.y: {yaw}; sail: "{sail}"; phase: {ph} }}\n')
        # lighthouse on its rock
        lx, lz = -80.0, QUAY_Z - 60
        out.append(_model("#Cylinder", (lx, 0.4, lz), (16, 2.4, 16), "#8d8d99"))
        for j, col in enumerate(("#e63946", "#ffffff", "#e63946", "#ffffff")):
            out.append(_model("#Cylinder", (lx, 4.0 + j * 6.0, lz), (6.0 - j * 0.7, 6.0, 6.0 - j * 0.7), col))
        out.append(_model("#Sphere", (lx, 27.5, lz), (3.8, 3.8, 3.8), "#fff3b0", "glow: 1.0; castsShadows: false"))
        out.append(_model("#Cone", (lx, 29.0, lz), (4.6, 3.2, 4.6), "#e63946"))
        out.append(f'Node {{ position: {v3(lx, 27.5, lz)}; eulerRotation.y: root.time * 50\n'
                   f'  Model {{ source: "#Cube"; z: 4500; scale: {sc(1.4, 1.0, 90)}; castsShadows: false\n'
                   f'    materials: PrincipledMaterial {{ baseColor: "#fff3b0"; opacity: 0.22; emissiveFactor: Qt.vector3d(1,1,0.6) }} }} }}\n')
        # the volcano island far out to sea
        vx, vz = 120.0, -300.0
        out.append(_model("#Cylinder", (vx, -0.2, vz), (170, 1.0, 130), "#f2d49a", "castsShadows: false"))
        out.append(_model("#Cone", (vx, 0, vz), (100, 62, 86), "#7d5a3e", "castsShadows: false"))
        out.append(_model("#Cylinder", (vx, 61.0, vz), (18, 1.6, 16), "#ff7b29", "glow: 0.9; castsShadows: false"))
        for j in range(8):
            out.append(
                f'Prim {{ source: "#Sphere"; castsShadows: false; property real u: ((root.time * (0.12 + root.erupt * 0.25)) + {j / 8:.3f}) % 1\n'
                f'  position: Qt.vector3d({vx * 100:.0f} + Math.sin(u * 5 + {j}) * 900 + u * 2600, 6400 + u * (7000 + root.erupt * 8000), {vz * 100:.0f})\n'
                f'  scale: Qt.vector3d(12 + u * 26, 12 + u * 26, 12 + u * 26); col: root.erupt > 0.2 ? "#7a7a85" : "#eeeeee"; opacity: 1 - u }}\n')
        for j in range(6):
            out.append(
                f'Prim {{ source: "#Sphere"; castsShadows: false; visible: root.erupt > 0.1; property real u: (root.time * 0.6 + {j * 0.17:.2f}) % 1\n'
                f'  position: Qt.vector3d({vx * 100:.0f} + Math.cos({j}) * u * 4500, 6200 + 10000 * u - 12000 * u * u, {vz * 100:.0f} + Math.sin({j}) * u * 2700)\n'
                f'  scale: Qt.vector3d(6, 6, 6); col: "#ff7b29"; glow: 1.0 }}\n')
        # the Kraken lurks in the harbour by the Kraken corner
        kx, kz = BOARD_HALF + 6.0, QUAY_Z - 9.0
        for j, (ox, oz) in enumerate(((-7, 2.4), (-2, -3.6), (3.5, 1.2), (7.5, -2.0))):
            segs = []
            for s in range(15):
                u = s / 14
                r = 2.5 - 1.8 * u
                segs.append(
                    f'Prim {{ source: "#Sphere"; castsShadows: false; col: "{"#9b5de5" if s % 2 else "#8b4fd8"}"\n'
                    f'  position: Qt.vector3d(Math.sin(root.time * (1.6 + root.kraken * 2.5) + {j * 1.7 + u * 3:.2f}) * {u * u:.3f} * (180 + root.kraken * 260), '
                    f'(-180 + {u:.3f} * (330 + root.kraken * 1500)), {u * u * 120:.1f})\n'
                    f'  scale: Qt.vector3d({r:.2f}, {r:.2f}, {r:.2f}) }}\n')
            out.append(f'Node {{ position: {v3(kx + ox, 0, kz + oz)}\n' + "".join(segs) + "}\n")
        out.append(f'Node {{ position: Qt.vector3d({kx * 100:.0f}, -420 + root.kraken * 420, {kz * 100:.0f}); visible: root.kraken > 0.05\n'
                   + _model("#Sphere", (0, 0, 0), (9.6, 6.6, 7.8), "#8b4fd8")
                   + _model("#Sphere", (-2.1, 1.8, 3.3), (1.8, 1.8, 1.5), "#fff59d", "castsShadows: false")
                   + _model("#Sphere", (2.1, 1.8, 3.3), (1.8, 1.8, 1.5), "#fff59d", "castsShadows: false")
                   + _model("#Sphere", (-2.1, 1.8, 4.05), (0.75, 0.75, 0.6), "#2d2840", "castsShadows: false")
                   + _model("#Sphere", (2.1, 1.8, 4.05), (0.75, 0.75, 0.6), "#2d2840", "castsShadows: false")
                   + "}\n")
        return "".join(out)

    def _plaza(self) -> str:
        out = []
        t = BOARD_TOP
        fx, fz = FOUNTAIN_POS
        out.append(_model("#Cylinder", (fx, t + 0.4, fz), (8.0, 0.8, 8.0), "#cfd8e3"))
        out.append(_model("#Cylinder", (fx, t + 0.78, fz), (7.2, 0.12, 7.2), "#58c4f0", "castsShadows: false; rough: 0.1"))
        out.append(_model("#Cylinder", (fx, t + 2.0, fz), (1.2, 3.2, 1.2), "#cfd8e3"))
        out.append(_model("#Cylinder", (fx, t + 3.6, fz), (3.6, 0.3, 3.6), "#cfd8e3"))
        drops = []
        for j in range(12):
            a = j * 2 * math.pi / 12
            drops.append(f'InstanceListEntry {{ property real u: (root.time * 0.8 + {j % 3 / 3:.2f}) % 1; '
                         f'position: Qt.vector3d({fx * 100:.0f} + {math.cos(a) * 280:.0f} * u, {(t + 3.8) * 100:.0f} + 220 * u - 380 * u * u, '
                         f'{fz * 100:.0f} + {math.sin(a) * 280:.0f} * u); scale: Qt.vector3d(0.4, 0.4, 0.4); color: "#bfeaff" }}')
        out.append('Model { source: "#Sphere"; castsShadows: false\n instancing: InstanceList { instances: [\n'
                   + ",\n".join(drops) + '\n] }\n materials: PrincipledMaterial { baseColor: "white"; roughness: 0.1 } }\n')
        trunks, crowns = [], []
        for x, z in ((-12.5, -4.5), (-4.5, -12.5), (12.5, -4.5), (4.5, -12.5), (-12.5, 4.5), (-4.5, 12.5),
                     (-9.0, 9.0), (12.8, 12.8), (4.8, 13.0), (13.0, 4.8)):
            trunks.append(((x, t + 1.4, z), (0.45, 2.8, 0.45), "#7a4a22", None))
            crowns.append(((x, t + 3.8, z), (3.2, 3.4, 3.2), self.rng.choice(["#3fbf5f", "#2fa64f", "#57cc72"]), None))
        out.append(_instances("#Cylinder", trunks))
        out.append(_instances("#Sphere", crowns, rough=0.9))
        # Treasure Bay's pot: a chest on a plinth
        px, pz = POT_POS
        out.append(_box((px, t + 0.5, pz), (3.2, 1.0, 2.4), "#cfd8e3"))
        out.append(_box((px, t + 1.6, pz), (2.4, 1.2, 1.6), "#a0612d"))
        out.append(_box((px, t + 2.35, pz), (2.5, 0.4, 1.7), "#c07a3a"))
        for dx in (-0.7, 0.7):
            out.append(_box((px + dx, t + 1.7, pz), (0.24, 1.6, 1.7), "#ffcc33", "castsShadows: false"))
        out.append(f'Prim {{ source: "#Cylinder"; castsShadows: false; position: {v3(px, t + 2.6, pz)}; col: "#ffcc33"; rough: 0.2; glow: 0.25\n'
                   f'  objectName: "potpile"; property real amount: 5; scale: Qt.vector3d(1.8, Math.min(2.4, 0.15 + amount * 0.08), 1.2) }}\n')
        # a pirate statue
        sx, sz = 8.0, -8.0
        out.append(_box((sx, t + 0.8, sz), (2.4, 1.6, 2.4), "#cfd8e3"))
        out.append(_model("#Cone", (sx, t + 1.6, sz), (1.8, 2.8, 1.8), "#b8c2cc"))
        out.append(_model("#Sphere", (sx, t + 4.7, sz), (1.2, 1.2, 1.2), "#b8c2cc"))
        out.append(_model("#Cylinder", (sx, t + 5.3, sz), (1.8, 0.16, 1.4), "#9aa5b1"))
        for x, z, rot in ((-6.0, 5.5, 0), (5.5, -5.0, 90), (-5.5, -5.5, 90), (6.0, 5.0, 0)):
            out.append(_box((x, t + 0.45, z), (2.6, 0.24, 0.9), "#a0612d", f"eulerRotation.y: {rot}"))
        # gates over the four ends of the shortcut streets
        for sq in (32, 36, 37, 40):
            x, z = SHORTCUT_XZ[sq]
            along_x = sq in (32, 36)  # north-south street: the gate spans east-west
            for side in (-1, 1):
                gx, gz = (x + side * 3.0, z) if along_x else (x, z + side * 3.0)
                out.append(_model("#Cylinder", (gx, t + 2.6, gz), (0.5, 5.2, 0.5), "#e8d1a3"))
                out.append(_model("#Cone", (gx, t + 5.2, gz), (0.8, 1.0, 0.8), "#ff7a1a"))
            beam = (6.4, 0.5, 0.5) if along_x else (0.5, 0.5, 6.4)
            out.append(_box((x, t + 4.9, z), beam, "#a0612d"))
            yaw = 0 if along_x else 90
            for back in (0, 1):
                off = (0.27 if back else -0.27)
                bx, bz = (x, z + off) if along_x else (x + off, z)
                out.append(
                    f'Model {{ source: "#Rectangle"; position: {v3(bx, t + 4.0, bz)}; eulerRotation.y: {yaw + 180 * back}; '
                    f'scale: {sc(2.6, 1.3, 1)}; castsShadows: false\n'
                    f' materials: PrincipledMaterial {{ roughness: 0.6; baseColorMap: Texture {{ source: "{self.sign_url}"; '
                    f'scaleU: 0.25; scaleV: 0.2; positionU: 0.25; positionV: 0 }} }} }}\n')
        return "".join(out)

    def _traffic(self) -> str:
        inner = self.route(rrect_route(ROAD_IN + 2.0, 6.0, 360, clockwise=True))
        outer = self.route(rrect_route(ROAD_OUT - 2.0, 8.0, 400))
        rng = random.Random(5)
        parts = {k: [] for k in ("body", "glass", "roof", "wheel", "head", "tail")}
        for lane, n, lap in ((inner, 13, 42.0), (outer, 14, 48.0)):
            for k in range(n):
                bus = k % 6 == 3
                col = "#ffbe0b" if k % 6 == 1 else ("#e63946" if bus else rng.choice(CAR_COLORS))
                c = len(self.cars)
                self.cars.append([lane, round(k / n + rng.uniform(-0.01, 0.01), 3), lap])
                S = 1.7

                def add(part, lx, ly, lz, size, colour, kind=0):
                    self.spec["c"].append([c, kind, lx, ly, lz, 0])
                    self.spec_look["c"].append((tuple(v * S for v in size), colour, f"traffic_{part}"))
                    parts[part].append(1)

                if bus:
                    add("body", 0, 95, 0, (1.5, 1.5, 4.6), col)
                    add("glass", 0, 140, 0, (1.52, 0.45, 4.3), "#bfe6ff")
                    add("roof", 0, 172, 0, (1.5, 0.12, 4.6), col)
                    wx, wz, hz, hy = 72, 160, 231, 80
                else:
                    add("body", 0, 48, 0, (1.3, 0.55, 2.5), col)
                    add("glass", 0, 95, -15, (1.15, 0.45, 1.3), "#bfe6ff")
                    add("roof", 0, 120, -15, (1.18, 0.1, 1.35), col)
                    wx, wz, hz, hy = 62, 80, 126, 52
                for sx in (-1, 1):
                    for sz in (-1, 1):
                        add("wheel", sx * wx, 28, sz * wz, (0.56, 0.24, 0.56), "#2d2840", 3)
                    add("head", sx * (wx - 22), hy, hz, (0.3, 0.14, 0.04), "#fff6b0")
                    add("tail", sx * (wx - 22), hy, -hz, (0.3, 0.14, 0.04), "#ff3b3b")
        looks = {"body": ('"#Cube"', "0.35", "castsShadows: !root.lowQuality", ""),
                 "glass": ('"#Cube"', "0.1", "castsShadows: false", ""),
                 "roof": ('"#Cube"', "0.4", "castsShadows: false", ""),
                 "wheel": ('"#Cylinder"', "0.8", "castsShadows: false", ""),
                 "head": ('"#Cube"', "0.3", "castsShadows: false",
                          "emissiveFactor: root.night ? Qt.vector3d(1.4, 1.3, 0.9) : Qt.vector3d(0.3, 0.3, 0.2)"),
                 "tail": ('"#Cube"', "0.3", "castsShadows: false",
                          "emissiveFactor: root.night ? Qt.vector3d(1.2, 0.1, 0.1) : Qt.vector3d(0.2, 0, 0)")}
        return "".join(_moving_instances(looks[k][0].strip('"'), f"traffic_{k}", *looks[k][1:]) for k in parts if parts[k])

    def _people(self) -> str:
        inner_walk = self.route(rrect_route(BOARD_HALF + 1.4, 1.5, 360))
        outer_walk = self.route(rrect_route(ROAD_OUT + 1.0, 1.5, 420, clockwise=True))
        outer_walk2 = self.route(rrect_route(ROAD_OUT + 2.0, 1.5, 420))
        rng = random.Random(6)
        parts = {k: [] for k in ("legs", "body", "arms", "head", "hair", "cap", "pack")}

        def person(group: str, k: int, S: float) -> None:
            shirt, skin = rng.choice(SHIRTS), rng.choice(SKINS)
            trousers = rng.choice(("#3a3550", "#2b4c7e", "#5c4033", "#4a4e5a", "#6b7280", "#1d3557"))
            hair = rng.choice(("#2d1b0e", "#5a3825", "#d4a017", "#1a1a1a", "#8b4513", "#c0c0c0"))
            def add(part, kind, lx, ly, lz, side, size, colour):
                self.spec[group].append([k, kind, lx, ly, lz, side])
                self.spec_look[group].append((tuple(v * S for v in size), colour, f"crowd_{part}"))
                parts[part].append(1)

            for side in (-1, 1):
                add("legs", 1, side * 8, 46, 0, side, (0.15, 0.44, 0.15), trousers)
                add("arms", 2, side * 22, 90, 0, side, (0.11, 0.4, 0.11), shirt)
            add("body", 0, 0, 70, 0, 0, (0.42, 0.46, 0.3), shirt)
            add("head", 0, 0, 110, 0, 0, (0.32, 0.33, 0.32), skin)
            add("hair", 0, 0, 119, -3, 0, (0.34, 0.2, 0.34), hair)
            extra = rng.random()
            if extra < 0.3:
                add("cap", 0, 0, 124, 3, 0, (0.37, 0.08, 0.42), rng.choice(SHIRTS))
            elif extra < 0.55:
                add("pack", 0, 0, 74, -19, 0, (0.3, 0.36, 0.14), rng.choice(SHIRTS))

        for lane, n in ((inner_walk, 16), (outer_walk, 22), (outer_walk2, 18)):
            for k in range(n):
                S = rng.uniform(1.25, 1.6) if rng.random() > 0.2 else rng.uniform(0.95, 1.1)  # some children too
                self.walkers.append([lane, round((k + rng.uniform(0, 0.6)) / n, 3), round(rng.uniform(150, 240), 1),
                                     round(S, 2), round(rng.uniform(5.5, 7.5), 2)])
                person("w", len(self.walkers) - 1, S)
        # a cheering crowd on the pavement right next to the board
        r = BOARD_HALF + 0.6
        for k in range(32):
            u = rng.uniform(-r + 4, r - 4)
            x, z = ((u, r), (r, u), (-r, u), (u, -r))[k % 4]
            yaw = math.atan2(-x if abs(x) >= abs(z) else 0, -z if abs(z) > abs(x) else 0)
            S = rng.uniform(1.3, 1.6)
            self.fans.append([round(x * 100, 1), round(z * 100, 1), round(yaw, 3), round(S, 2), round(rng.uniform(0, 6), 2)])
            person("f", len(self.fans) - 1, S)
        looks = {"legs": '"#Cylinder"', "body": '"#Cylinder"', "arms": '"#Cylinder"', "head": '"#Sphere"',
                 "hair": '"#Sphere"', "cap": '"#Cylinder"', "pack": '"#Cube"'}
        return "".join(_moving_instances(looks[k].strip('"'), f"crowd_{k}", "0.75", "castsShadows: false", "")
                       for k in parts if parts[k])

    def _sky(self) -> str:
        out = []
        for j in range(8):
            r = 25 + j * 9
            y = 26 + (j % 3) * 8
            out.append(
                f'Node {{ eulerRotation.y: root.time * {6 + j * 1.5} + {j * 45}\n'
                f'  Node {{ position: Qt.vector3d({r * 100}, {y * 100} + Math.sin(root.time + {j}) * 150, 0); scale: Qt.vector3d(2.2, 2.2, 2.2)\n'
                f'    Prim {{ source: "#Cube"; castsShadows: false; col: "white"; x: -45; eulerRotation.z: 20 + Math.sin(root.time * 9 + {j}) * 25; scale: Qt.vector3d(0.9, 0.06, 0.32) }}\n'
                f'    Prim {{ source: "#Cube"; castsShadows: false; col: "white"; x: 45; eulerRotation.z: -20 - Math.sin(root.time * 9 + {j}) * 25; scale: Qt.vector3d(0.9, 0.06, 0.32) }}\n'
                f'  }}\n}}\n')
        for j, (col, r, y) in enumerate((("#ff5d5d", 60, 55), ("#ffd43b", 85, 68), ("#3a86ff", 110, 60))):
            out.append(
                f'Node {{ eulerRotation.y: root.time * {1.5 + j * 0.7} + {j * 120}\n'
                f'  Node {{ position: Qt.vector3d({r * 100}, {y * 100} + Math.sin(root.time * 0.5 + {j}) * 300, 0)\n'
                f'    Prim {{ source: "#Sphere"; scale: Qt.vector3d(12, 13.5, 12); col: "{col}" }}\n'
                f'    Prim {{ source: "#Sphere"; y: 30; scale: Qt.vector3d(12.1, 3, 12.1); col: "white"; castsShadows: false }}\n'
                f'    Prim {{ source: "#Cube"; y: -1000; scale: Qt.vector3d(2.6, 2.0, 2.6); col: "#a0612d" }}\n'
                f'  }}\n}}\n')
        return "".join(out)

    def _details(self) -> str:
        """The little things that make it a busy city: a big wheel by the harbour, clouds, boats,
        traffic lights, bus stops, flower boxes and things on the roofs."""
        out = []
        rng = random.Random(12)
        # a Ferris wheel on the west quay
        wx, wz, r = -62.0, QUAY_Z - 6.0, 13.0
        out.append(_box((wx, 0.3, wz), (14, 0.6, 8), "#b9a98f", "castsShadows: false"))
        for side in (-1, 1):
            for lean in (-1, 1):
                out.append(_box((wx + lean * 3.2, r / 2 + 1, wz + side * 1.4), (0.5, r + 4, 0.5), "#e8e2d6",
                                f"eulerRotation.z: {lean * 14}"))
        spokes, rim = [], []
        for k in range(16):
            a = k * 360 / 16
            spokes.append(((0, 0, 0), (0.18, r * 2, 0.18), "#ffffff", (0, 0, a)))
            rad = math.radians(a + 11.25)
            rim.append(((math.cos(rad) * r * 100 / 100, math.sin(rad) * r * 100 / 100, 0), (0.3, 5.2, 0.3), "#ff5d73", (0, 0, a + 11.25)))
        out.append(f'Node {{ position: {v3(wx, r + 2, wz)}; eulerRotation.z: root.time * 6\n'
                   + _instances("#Cube", spokes, "castsShadows: false")
                   + _instances("#Cube", rim, "castsShadows: false") + "}\n")
        cabins = []
        for k in range(12):
            a0 = k * 2 * math.pi / 12
            cabins.append(f'InstanceListEntry {{ position: Qt.vector3d({wx * 100:.0f} + Math.cos({a0:.3f} + root.time * 0.10472) * {r * 100:.0f}, '
                          f'{(r + 2) * 100:.0f} + Math.sin({a0:.3f} + root.time * 0.10472) * {r * 100:.0f} - 150, {wz * 100:.0f}); '
                          f'scale: Qt.vector3d(2.0, 2.2, 1.8); color: "{PALETTE[k % len(PALETTE)]}" }}')
        out.append(_instanced_parts(cabins, '"#Cube"', "0.5", "castsShadows: false", ""))
        out.append(_box((wx, r + 2, wz), (1.4, 1.4, 3.2), "#3a3550", "castsShadows: false"))
        # puffy clouds drifting round the sky
        puffs = []
        for k in range(12):
            a = k * 2 * math.pi / 12 + rng.uniform(-0.2, 0.2)
            d = rng.uniform(140, 230)
            cx, cy, cz = math.cos(a) * d, rng.uniform(70, 110), math.sin(a) * d
            for _ in range(4):
                puffs.append(((cx + rng.uniform(-14, 14), cy + rng.uniform(-3, 4), cz + rng.uniform(-8, 8)),
                              (rng.uniform(18, 32), rng.uniform(8, 13), rng.uniform(14, 22)), "#ffffff", None))
        clouds = _instances("#Sphere", puffs, "castsShadows: false", 1.0).replace(
            "roughness: 1.0 }", "roughness: 1.0; emissiveFactor: Qt.vector3d(0.72, 0.74, 0.78) }")  # bright from below too
        out.append('Node { eulerRotation.y: root.time * 0.6; visible: !root.night\n' + clouds + "}\n")
        # little boats sailing across the harbour
        for k, (z, lap, col) in enumerate(((QUAY_Z - 30, 70.0, "#ff5d5d"), (QUAY_Z - 48, 95.0, "#3a86ff"), (QUAY_Z - 20, 55.0, "#ffbe0b"))):
            out.append(
                f'Node {{ property real u: ((root.time / {lap}) + {k * 0.37:.2f}) % 1\n'
                f'  position: Qt.vector3d(-14000 + 28000 * (u < 0.5 ? u * 2 : 2 - u * 2), -30 + Math.sin(root.time * 1.4 + {k}) * 10, {z * 100:.0f})\n'
                f'  eulerRotation.y: u < 0.5 ? 90 : -90\n'
                f'  Prim {{ source: "#Cube"; y: 40; scale: Qt.vector3d(1.6, 0.8, 4.2); col: "{col}" }}\n'
                f'  Prim {{ source: "#Cube"; y: 95; z: -40; scale: Qt.vector3d(1.3, 0.8, 1.4); col: "#ffffff"; castsShadows: false }}\n'
                f'  Prim {{ source: "#Cube"; y: -20; z: -250 ; scale: Qt.vector3d(1.4, 0.05, 2.5); col: "#e6f7ff"; castsShadows: false }}\n'
                f'}}\n')
        # traffic lights where the side streets meet the ring road
        poles, boxes = [], []
        mid = ROAD_OUT + 0.8
        for x, z in ((-5.5, mid), (5.5, mid), (mid, -5.5), (mid, 5.5), (-mid, -5.5), (-mid, 5.5)):
            poles.append(((x, 2.0, z), (0.16, 4.0, 0.16), "#3a3550", None))
            boxes.append(((x, 4.3, z), (0.45, 1.2, 0.45), "#2d2840", None))
        out.append(_instances("#Cylinder", poles, "castsShadows: false"))
        out.append(_instances("#Cube", boxes, "castsShadows: false"))
        for k, (x, z) in enumerate(((-5.5, mid), (5.5, mid), (mid, -5.5), (mid, 5.5), (-mid, -5.5), (-mid, 5.5))):
            lit = "(root.time % 12) < 6" if k % 2 else "(root.time % 12) >= 6"
            for j, (col, cond) in enumerate((("#ff3b3b", f"!({lit})"), ("#2ee66b", lit))):
                out.append(f'Prim {{ source: "#Sphere"; castsShadows: false; position: {v3(x, 4.65 - j * 0.6, z)}; scale: Qt.vector3d(0.3, 0.3, 0.3)\n'
                           f'  col: {cond} ? "{col}" : "#3a3550"; glow: {cond} ? 1.2 : 0 }}\n')
        # bus stops on the outer pavement
        for x, z, yaw in ((-22.0, ROAD_OUT + 2.2, 0), (22.0, ROAD_OUT + 2.2, 0), (ROAD_OUT + 2.2, -22.0, 90), (-ROAD_OUT - 2.2, 22.0, 90)):
            out.append(f'Node {{ position: {v3(x, 0.14, z)}; eulerRotation.y: {yaw}\n'
                       + _box((0, 2.6, 0), (4.0, 0.15, 1.6), "#3a86ff") + _box((0, 1.3, 0.7), (4.0, 2.4, 0.08), "#bfe6ff", "castsShadows: false")
                       + _box((0, 0.5, 0.2), (3.4, 0.12, 0.6), "#a0612d", "castsShadows: false")
                       + _box((-2.2, 1.6, 0), (0.12, 3.2, 0.12), "#3a3550") + _box((2.2, 1.6, 0), (0.12, 3.2, 0.12), "#3a3550")
                       + "}\n")
        # flower boxes lining the shortcut streets through the town square
        pots, flowers = [], []
        for a in (-8.0, -5.0, 5.0, 8.0):
            for b in (-4.3, 4.3):
                for x, z, size in ((b, a, (0.7, 0.6, 1.6)), (a, b, (1.6, 0.6, 0.7))):
                    pots.append(((x, BOARD_TOP + 0.3, z), size, "#a0612d", None))
                    flowers.append(((x, BOARD_TOP + 0.75, z), (size[0] * 0.85, 0.5, size[2] * 0.85),
                                    rng.choice(("#ff6b6b", "#ffd43b", "#ff8cc6", "#b388ff")), None))
        out.append(_instances("#Cube", pots, "castsShadows: false"))
        out.append(_instances("#Sphere", flowers, "castsShadows: false", 0.9))
        # things on the roofs: water towers, air conditioners, aerials
        tanks, tank_tops, acs, aerials = [], [], [], []
        for x, z, w, d, h in self.buildings:
            roll = rng.random()
            if roll < 0.3:
                tx, tz = x + rng.uniform(-w / 4, w / 4), z + rng.uniform(-d / 4, d / 4)
                tanks.append(((tx, h + 1.4, tz), (1.8, 2.2, 1.8), "#a0612d", None))
                tank_tops.append(((tx, h + 2.5, tz), (2.1, 1.1, 2.1), "#6b4226", None))
            elif roll < 0.65:
                for _ in range(2):
                    acs.append(((x + rng.uniform(-w / 3, w / 3), h + 0.6, z + rng.uniform(-d / 3, d / 3)), (1.4, 0.9, 1.0), "#cfd8e3", None))
            elif roll < 0.85:
                aerials.append(((x + rng.uniform(-w / 4, w / 4), h + 2.5, z + rng.uniform(-d / 4, d / 4)), (0.1, 5.0, 0.1), "#6b7280", None))
        out.append(_instances("#Cylinder", tanks, "castsShadows: false"))
        out.append(_instances("#Cone", tank_tops, "castsShadows: false"))
        out.append(_instances("#Cube", acs, "castsShadows: false"))
        out.append(_instances("#Cylinder", aerials, "castsShadows: false"))
        return "".join(out)

    def _game_objects(self) -> str:
        out = []
        for i, sq in enumerate(self.squares):
            if sq.kind != "word":
                continue
            x, z = self.lot_xz(i)
            ox, oz = self.outward(i // (self.geo.side - 1))
            yaw = math.degrees(math.atan2(ox, oz))
            out.append(f'Lot {{ objectName: "lot{i}"; position: {v3(x, BOARD_TOP, z)}; eulerRotation.y: {yaw:.0f} }}\n')
            self.lot_poses[i] = (x * 100, BOARD_TOP * 100, z * 100, float(f"{yaw:.0f}"))
        looks = {"forsale_grass": ("castsShadows: false", ""), "forsale_posts": ("castsShadows: !root.lowQuality", ""),
                 "forsale_trunks": ("castsShadows: !root.lowQuality", ""), "forsale_crowns": ("castsShadows: !root.lowQuality", ""),
                 "forsale_sign": ("castsShadows: false", 'baseColorMap: Texture { source: "@@SIGNS@@"; scaleU: 0.25; scaleV: 0.2; '
                                                          'positionU: 0; positionV: 0 }')}
        for part, shape, *_rest in dict((p[0], p) for p in FOR_SALE).values():
            extra, mat = looks[part]
            out.append(_moving_instances(shape, part, "0.6" if part == "forsale_sign" else "0.7", extra, mat))
        # corner squares: bars round the brig, a flag at SET SAIL, a chest at Treasure Bay
        bx, bz = self.square_xz(8)
        e = TILE_DEPTH / 2 - 0.3
        for k in range(9):
            u = -e + k * 2 * e / 8
            out.append(_model("#Cylinder", (bx + u, BOARD_TOP + 1.6, bz + e), (0.16, 3.2, 0.16), "#6b7280"))
            out.append(_model("#Cylinder", (bx - e, BOARD_TOP + 1.6, bz + u), (0.16, 3.2, 0.16), "#6b7280"))
        out.append(_box((bx, BOARD_TOP + 3.2, bz + e), (2 * e, 0.25, 0.25), "#6b7280"))
        out.append(_box((bx - e, BOARD_TOP + 3.2, bz), (0.25, 0.25, 2 * e), "#6b7280"))
        sx, sz = self.square_xz(0)
        out.append(_model("#Cylinder", (sx + 3.2, BOARD_TOP + 3.5, sz + 3.2), (0.2, 7.0, 0.2), "#5a3d2a"))
        out.append(_box((sx + 4.3, BOARD_TOP + 6.3, sz + 3.2), (2.2, 1.3, 0.05), "#ff5d5d", "eulerRotation.y: Math.sin(root.time * 4) * 15"))
        tx, tz = self.square_xz(16)
        out.append(_box((tx - 2.6, BOARD_TOP + 0.7, tz - 2.6), (2.4, 1.4, 1.7), "#a0612d"))
        out.append(_box((tx - 2.6, BOARD_TOP + 1.8, tz - 3.2), (2.4, 1.4, 0.25), "#c07a3a", "eulerRotation.x: -25"))
        out.append(_model("#Cylinder", (tx - 2.6, BOARD_TOP + 1.45, tz - 2.6), (2.0, 0.2, 1.3), "#ffcc33", "glow: 0.3; castsShadows: false"))
        out.append('Model { objectName: "highlight"; source: "#Cube"; visible: false; castsShadows: false\n'
                   ' property real pulse: 0.5 + 0.5 * Math.sin(root.time * 7)\n'
                   ' materials: PrincipledMaterial { baseColor: "#ffd60a"; opacity: 0.25 + 0.25 * parent.pulse; '
                   'emissiveFactor: Qt.vector3d(0.8, 0.7, 0) } }\n')
        for k in range(4):
            out.append(f'Pawn {{ objectName: "pawn{k}"; visible: false }}\n')
        for k in range(2):  # the "which way?" arrows at a fork
            out.append(f'Node {{ objectName: "arrow{k}"; visible: false; property color col: "white"\n'
                       f'  Node {{ y: 150 + Math.sin(root.time * 5) * 30\n'
                       f'    Prim {{ source: "#Cube"; z: -80; scale: Qt.vector3d(0.9, 0.3, 2.0); col: parent.parent.col; glow: 0.6; castsShadows: false }}\n'
                       f'    Prim {{ source: "#Cone"; z: 60; eulerRotation.x: 90; scale: Qt.vector3d(2.0, 1.4, 0.6); col: parent.parent.col; glow: 0.6; castsShadows: false }}\n'
                       f'  }}\n}}\n')
        for k in range(2):
            out.append(f'Die {{ objectName: "die{k}"; visible: {"true" if k == 0 else "false"}; '
                       f'position: {v3(BOARD_HALF - 3, BOARD_TOP + DIE_HALF_M, BOARD_HALF - 3)} }}\n')
        return "".join(out)

    # -- geometry helpers (metres) ------------------------------------------
    def square_xz(self, i: int) -> tuple[float, float]:
        return square_xz(self.geo, i)

    @staticmethod
    def outward(side: int) -> tuple[float, float]:
        return outward(side)

    @staticmethod
    def path_dir(side: int) -> tuple[float, float]:
        return path_dir(side)

    def lot_xz(self, i: int) -> tuple[float, float]:
        return lot_xz(self.geo, i)


# The garden on every plot that's still for sale (in the plot's own space, cm): one batch per part
# for all the plots together, refilled when one is bought. (part, shape, local position, scale, yaw, colour)
FOR_SALE = (
    [("forsale_grass", "#Cube", (0, 8, 0), (5.6, 0.16, 5.6), 0, "#8fd18a")]
    + [("forsale_posts", "#Cylinder", (sx, 160, 200), (0.12, 3.2, 0.12), 0, "#5a3d2a") for sx in (-140, 140)]
    + [("forsale_sign", "#Rectangle", (0, 260, 204), (3.4, 1.7, 1), 0, "#ffffff"),
       ("forsale_sign", "#Rectangle", (0, 260, 196), (3.4, 1.7, 1), 180, "#ffffff")]
    + [("forsale_trunks", "#Cylinder", (sx, 120, -150), (0.35, 2.4, 0.35), 0, "#7a4a22") for sx in (-150, 150)]
    + [("forsale_crowns", "#Sphere", (sx, 320, -150), (2.4, 2.6, 2.4), 0, c) for sx, c in ((-150, "#2fa64f"), (150, "#3fbf5f"))]
)


def for_sale_tables(lots: dict[int, tuple[float, float, float, float]], unsold: set[int]) -> dict[str, np.ndarray]:
    """Instance tables for the for-sale gardens of the plots in `unsold` (plot -> (x, y, z cm, yaw deg))."""
    rows: dict[str, list] = {}
    for i in sorted(unsold):
        if i not in lots:
            continue
        x, y, z, yaw = lots[i]
        c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        for part, _shape, (lx, ly, lz), scale, ryaw, col in FOR_SALE:
            rows.setdefault(part, []).append(((x + c * lx + s * lz, y + ly, z - s * lx + c * lz), scale, (0, yaw + ryaw, 0), col))
    out = {}
    for part in dict.fromkeys(p for p, *_ in FOR_SALE):
        entries = rows.get(part, [])
        if not entries:
            out[part] = np.zeros((0, 20), np.float32)
            continue
        out[part] = instance_table(np.array([e[0] for e in entries], float), np.array([e[1] for e in entries], float),
                                   np.array([e[2] for e in entries], float), np.array([linear_rgba(e[3]) for e in entries], float))
    return out


class CrowdAnimator:
    """Walks the people round the pavements, drives the traffic and bounces the cheering crowd: once a
    frame it works out every arm, leg, head and wheel in one go (numpy) and refills the instance tables."""

    def __init__(self, builder: "CityBuilder"):
        self.routes = [np.array(r, dtype=np.float64) for r in builder.routes]
        self.groups = {}
        for key in ("w", "c", "f"):
            spec = np.array(builder.spec[key], dtype=np.float64).reshape(-1, 6)
            looks = builder.spec_look[key]
            self.groups[key] = {
                "owner": spec[:, 0].astype(int), "kind": spec[:, 1].astype(int), "local": spec[:, 2:5],
                "side": spec[:, 5],
                "scale": np.array([lk[0] for lk in looks], dtype=np.float64).reshape(-1, 3),
                "rgba": np.array([linear_rgba(lk[1]) for lk in looks], dtype=np.float64).reshape(-1, 4),
            }
        self.parts: dict[str, list[tuple[str, np.ndarray]]] = {}
        for key in ("w", "c", "f"):
            names = np.array([lk[2] for lk in builder.spec_look[key]])
            for name in dict.fromkeys(names.tolist()):
                self.parts.setdefault(name, []).append((key, np.nonzero(names == name)[0]))
        w = np.array(builder.walkers, dtype=np.float64).reshape(-1, 5)
        self.walkers = {"lane": w[:, 0].astype(int), "off": w[:, 1], "lap": w[:, 2], "S": w[:, 3], "step": w[:, 4]}
        c = np.array(builder.cars, dtype=np.float64).reshape(-1, 3)
        self.cars = {"lane": c[:, 0].astype(int), "off": c[:, 1], "lap": c[:, 2]}
        self.fans = np.array(builder.fans, dtype=np.float64).reshape(-1, 5)
        self.rows: dict[str, np.ndarray] = {}
        self.fans_at = -1.0

    def _along(self, lanes: np.ndarray, t: np.ndarray):
        """Where on its route each one is (cm) and which way it faces (radians)."""
        x, z, yaw = np.empty(len(t)), np.empty(len(t)), np.empty(len(t))
        for r in set(lanes.tolist()):  # (not np.unique: that drags in numpy.ma, a slow first import)
            m = lanes == r
            pts = self.routes[r]
            n = len(pts)
            f = (t[m] - np.floor(t[m])) * n
            i = np.floor(f).astype(int) % n
            k = f - np.floor(f)
            a, b = pts[i], pts[(i + 1) % n]
            x[m] = a[:, 0] + (b[:, 0] - a[:, 0]) * k
            z[m] = a[:, 1] + (b[:, 1] - a[:, 1]) * k
            a2, b2 = pts[(i - 1) % n], pts[(i + 2) % n]
            yaw[m] = np.arctan2(b2[:, 0] - a2[:, 0], b2[:, 1] - a2[:, 1])
        return x, z, yaw

    def _place(self, key: str, P: np.ndarray) -> np.ndarray:
        """Each body part / car part from its owner's pose: P columns are x, z, cos(yaw), sin(yaw),
        yaw (deg), stride swing, size, lift, base height, arms out."""
        g = self.groups[key]
        if not len(g["owner"]):
            return np.zeros((0, 20), np.float32)
        p = P[g["owner"]]
        kind, side = g["kind"], g["side"]
        vx, vy, vz = g["local"][:, 0].copy(), g["local"][:, 1].copy(), g["local"][:, 2].copy()
        legs, arms = kind == 1, kind == 2
        ax = np.where(legs, side * p[:, 5] * 0.5, np.where(arms, -side * p[:, 5] * 0.6, 0.0))
        az = np.where(arms, side * p[:, 9], 0.0)
        h = np.where(legs, 22.0, np.where(arms, 20.0, 0.0))
        ca = np.cos(az)
        vx += h * np.sin(az)
        vy -= h * ca * np.cos(ax)
        vz -= h * ca * np.sin(ax)
        S, c, s = p[:, 6], p[:, 2], p[:, 3]
        pos = np.stack([p[:, 0] + (vx * c + vz * s) * S, (vy + p[:, 7]) * S + p[:, 8], p[:, 1] + (-vx * s + vz * c) * S], axis=1)
        wheel = kind == 3
        euler = np.stack([np.where(wheel, 0.0, np.degrees(ax)), p[:, 4], np.where(wheel, 90.0, np.degrees(az))], axis=1)
        return instance_table(pos, g["scale"], euler, g["rgba"])

    def update(self, time: float, cheer: float, packs: dict) -> None:
        w = self.walkers
        if len(w["lane"]):
            x, z, yaw = self._along(w["lane"], w["off"] + time / w["lap"])
            st = time * w["step"] + w["off"] * 40
            one = np.ones_like(x)
            self.rows["w"] = self._place("w", np.stack([x, z, np.cos(yaw), np.sin(yaw), np.degrees(yaw), np.sin(st), w["S"],
                                                        np.abs(np.sin(st)) * 4, 2 * one, 0.14 * one], axis=1))
        c = self.cars
        if len(c["lane"]):
            x, z, yaw = self._along(c["lane"], c["off"] + time / c["lap"])
            zero = np.zeros_like(x)
            self.rows["c"] = self._place("c", np.stack([x, z, np.cos(yaw), np.sin(yaw), np.degrees(yaw), zero, zero + 1.7,
                                                        zero, zero + 2, zero], axis=1))
        moved_fans = False
        if len(self.fans) and ("f" not in self.rows or cheer > 0.001 or time - self.fans_at > 0.25):
            self.fans_at = time  # the crowd by the board only moves much while it cheers
            f = self.fans
            ph = f[:, 4]
            bounce = np.maximum(0, cheer * np.abs(np.sin(time * 9 + ph)) * 40 + np.sin(time * 2 + ph) * 2)
            zero = np.zeros(len(f))
            self.rows["f"] = self._place("f", np.stack([f[:, 0], f[:, 1], np.cos(f[:, 2]), np.sin(f[:, 2]), np.degrees(f[:, 2]),
                                                        zero, f[:, 3], bounce, zero + 14,
                                                        0.25 + cheer * (2.2 + 0.3 * np.sin(time * 12 + ph))], axis=1))
            moved_fans = True
        for name, pieces in self.parts.items():
            obj = packs.get(name)
            if obj is None or (all(key == "f" for key, _ in pieces) and not moved_fans):
                continue
            obj.set_table(np.concatenate([self.rows[key][idx] for key, idx in pieces if key in self.rows]))


class CityView(QQuickWidget if HAVE_QUICK else object):
    """The live 3D city. Check `.ok` after creating it."""

    def __init__(self, geo, squares, board_image: QImage, die_kinds: list[tuple[str, str]], die_faces: list[list[int]],
                 group_colors: list[str], parent=None):
        super().__init__(parent)
        self.ok = False
        from . import opoly_shapes

        opoly_shapes.register()
        self.setResizeMode(QQuickWidget.SizeRootObjectToView)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.setClearColor(QColor("#a9dcff"))
        signs = [(sq.word, group_colors[sq.group]) for sq in squares if sq.kind == "word"]
        _tidy_old_games()
        builder = CityBuilder(geo, squares, "@@TEX:texBoard@@", "@@TEX:texSigns@@",
                              _cached(windows_texture, "windows.png"), "@@TEX:texDice@@", die_faces)
        builder.urls = {"@@LITWINDOWS@@": _cached(lit_windows_texture, "windows_lit.png"),
                        "@@SKYDAY@@": _cached_ktx(False), "@@SKYNIGHT@@": _cached_ktx(True)}
        self.builder = builder
        # The scene is the same every game (the words are in the pictures, handed over below), so it's
        # saved under a name from its contents: Qt then reuses the compiled copy it cached last time.
        qml = builder.build()
        qml_path = os.path.join(_texture_dir(), f"scene_{hashlib.sha1(qml.encode('utf-8')).hexdigest()[:16]}.qml")
        if not os.path.exists(qml_path):
            with open(qml_path, "w", encoding="utf-8") as f:
                f.write(qml)
        self.setSource(QUrl.fromLocalFile(qml_path))
        self.errors_text = "\n".join(e.toString() for e in self.errors())
        root = self.rootObject()
        if self.status() != QQuickWidget.Ready or root is None:
            return
        self.root = root
        from PySide6.QtCore import QObject

        find = lambda name: root.findChild(QObject, name)  # noqa: E731
        self.view = find("view")
        self.cam = find("cam")
        self.pawns = [find(f"pawn{k}") for k in range(4)]
        self.dice = [find(f"die{k}") for k in range(2)]
        self.lots = {sq.index: find(f"lot{sq.index}") for sq in squares if sq.kind == "word"}
        self.highlight_obj = find("highlight")
        self.arrows = [find(f"arrow{k}") for k in range(2)]
        self.pot_obj = find("potpile")
        from .opoly_shapes import PackedInstances

        self.packs = {name: root.findChild(PackedInstances, name) for name in builder.tables}
        for name, table in builder.tables.items():
            if table is not None and self.packs[name] is not None:
                self.packs[name].set_table(table)
        from .opoly_shapes import BakedMesh

        for k, batch in enumerate(builder.bakes.values()):
            mesh = root.findChild(BakedMesh, f"bake{k}")
            if mesh is not None:
                mesh.set_mesh(*batch.arrays())
        from .opoly_shapes import RawTexture

        pictures = {"texBoard": board_image, "texSigns": signs_texture(signs), "texDice": dice_texture(die_kinds)}
        for name, img in pictures.items():
            tex = root.findChild(RawTexture, name)
            if tex is not None:
                tex.set_image(img)
        for name, shape in MID_SHAPES.items():
            mesh = root.findChild(BakedMesh, name)
            if mesh is not None:
                mesh.set_mesh(*shape_arrays(shape))
        self.lot_poses = builder.lot_poses
        self._unsold = set(self.lot_poses)
        self._fill_for_sale()
        self.crowd = CrowdAnimator(builder)
        self._animate()
        root.timeChanged.connect(self._animate)
        self.ok = all(o is not None for o in [self.view, self.cam, *self.pawns, *self.dice, self.highlight_obj, *self.packs.values()])
        self._frames = 0
        self._fps_clock = None
        self.quickWindow().afterFrameEnd.connect(self._count_frame)  # (a QQuickWidget never "swaps")
        self.fps = 0.0
        self._slow_seconds = 0
        self.quality = 0
        self.render_scale = 1.0

    def _animate(self) -> None:
        r = self.root
        self.crowd.update(float(r.property("time")), float(r.property("cheer")), self.packs)

    # -- per-frame updates from the game --------------------------------------
    def set_camera(self, eye, target) -> None:
        self.cam.setProperty("position", QVector3D(eye[0] * 100, eye[1] * 100, eye[2] * 100))
        self.cam.setProperty("rotation", look_quat(eye, target))

    def set_pawn(self, k: int, visible: bool, pos=(0, 0, 0), yaw: float = 0.0, character: str = "captain",
                 color: str = "red", flap: float = 0.0, spin: float = 0.0, scuttle: float = 0.0, active: bool = False,
                 on_base: bool = True, step: float = 0.0, cheer: float = 0.0, sad: float = 0.0) -> None:
        o = self.pawns[k]
        o.setProperty("visible", visible)
        if not visible:
            return
        o.setProperty("position", QVector3D(pos[0] * 100, pos[1] * 100, pos[2] * 100))
        o.setProperty("eulerRotation", QVector3D(0, yaw, 0))
        if o.property("character") != character:
            o.setProperty("character", character)
            o.setProperty("col", QColor(color))
            o.setProperty("seed", k * 1.7)
        for name, value in (("flap", flap), ("spin", spin), ("scuttle", scuttle), ("active", active), ("onBase", on_base),
                            ("step", step), ("cheer", cheer), ("sad", sad)):
            o.setProperty(name, value)

    def set_die(self, k: int, visible: bool, pos=(0, 0, 0), rot=None, kind: int = 0) -> None:
        o = self.dice[k]
        o.setProperty("visible", visible)
        if not visible:
            return
        o.setProperty("position", QVector3D(pos[0] * 100, pos[1] * 100, pos[2] * 100))
        if rot is not None:
            o.setProperty("rotation", mat_to_quat(rot))
        o.setProperty("kind", kind)

    def _fill_for_sale(self) -> None:
        for part, table in for_sale_tables(self.lot_poses, self._unsold).items():
            if self.packs.get(part) is not None:
                self.packs[part].set_table(table)

    def set_lot(self, i: int, level: int, color: str) -> None:
        o = self.lots.get(i)
        if o is None:
            return
        if (level == 0) != (i in self._unsold):
            (self._unsold.add if level == 0 else self._unsold.discard)(i)
            self._fill_for_sale()
        if o.property("col") != QColor(color):
            o.setProperty("col", QColor(color))
        if o.property("level") != level:
            o.setProperty("level", level)

    def set_highlight(self, rect_xz: tuple[float, float, float, float] | None) -> None:
        o = self.highlight_obj
        if rect_xz is None:
            o.setProperty("visible", False)
            return
        x, z, w, d = rect_xz
        o.setProperty("visible", True)
        o.setProperty("position", QVector3D(x * 100, (BOARD_TOP + 0.03) * 100, z * 100))
        o.setProperty("scale", QVector3D(w, 0.04, d))

    def set_fx(self, kraken: float, cheer: float, erupt: float, pot: int) -> None:
        r = self.root
        r.setProperty("kraken", kraken)
        r.setProperty("cheer", cheer)
        r.setProperty("erupt", erupt)
        if self.pot_obj is not None:
            self.pot_obj.setProperty("amount", float(pot))

    def set_night(self, on: bool) -> None:
        self.root.setProperty("night", on)

    def set_beacons(self, on: bool) -> None:
        if self.root.property("beacons") != on:
            self.root.setProperty("beacons", on)

    def set_arrows(self, arrows: list[tuple[float, float, float, str]]) -> None:
        for k, o in enumerate(self.arrows):
            if o is None:
                continue
            if k < len(arrows):
                x, z, yaw, col = arrows[k]
                o.setProperty("visible", True)
                o.setProperty("position", QVector3D(x * 100, BOARD_TOP * 100, z * 100))
                o.setProperty("eulerRotation", QVector3D(0, yaw, 0))
                o.setProperty("col", QColor(col))
            elif o.property("visible"):
                o.setProperty("visible", False)

    def set_focus(self, pos, eye, target) -> None:
        """The light that follows the play, and the sun turning to shine the way the camera looks."""
        self.root.setProperty("focusPos", QVector3D(pos[0] * 100, pos[1] * 100, pos[2] * 100))
        yaw = math.degrees(math.atan2(-(target[0] - eye[0]), -(target[2] - eye[2])))
        self.root.setProperty("sunYaw", yaw + 35.0)

    def project(self, x: float, y: float, z: float) -> tuple[float, float] | None:
        """World (m) -> this widget's pixel coordinates (None if behind the camera)."""
        try:
            p = self.view.mapFrom3DScene(QVector3D(x * 100, y * 100, z * 100))
        except Exception:
            return None
        if p.z() <= 0:
            return None
        return p.x(), p.y()

    # -- keep it smooth on slow school computers ------------------------------
    def _count_frame(self) -> None:
        from PySide6.QtCore import QElapsedTimer

        if self._fps_clock is None:
            self._fps_clock = QElapsedTimer()
            self._fps_clock.start()
        self._frames += 1
        ms = self._fps_clock.elapsed()
        if ms >= 1000:
            self.fps = self._frames * 1000.0 / ms
            self._frames = 0
            self._fps_clock.restart()
            if self.fps < 27 and self.isVisible():
                self._slow_seconds += 1
                if self._slow_seconds >= 3:
                    self._slow_seconds = 0
                    self.step_down()
            else:
                self._slow_seconds = 0

    # Each step makes the city cheaper to draw; the game steps down while it's under ~27 fps.
    QUALITY_STEPS = ((False, 1.0), (True, 1.0), (True, 0.8), (True, 0.65))

    def step_down(self) -> bool:
        if self.quality + 1 >= len(self.QUALITY_STEPS):
            return False
        self.set_quality(self.quality + 1)
        return True

    def set_quality(self, step: int) -> None:
        """0 = everything; 1 = no shadows or anti-aliasing; 2, 3 = the 3D drawn at 80% / 65% size and scaled up."""
        self.quality = max(0, min(len(self.QUALITY_STEPS) - 1, step))
        low, scale = self.QUALITY_STEPS[self.quality]
        self.root.setProperty("lowQuality", low)
        self.render_scale = scale
        self._apply_render_scale()

    def _apply_render_scale(self) -> None:
        view = getattr(self, "view", None)
        if view is None:
            return
        if self.render_scale >= 0.99:
            w = h = 0  # the full size of the widget
        else:
            k = self.render_scale * self.devicePixelRatioF()
            w, h = max(64, int(self.width() * k)), max(64, int(self.height() * k))
        view.setProperty("explicitTextureWidth", w)
        view.setProperty("explicitTextureHeight", h)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_render_scale()
