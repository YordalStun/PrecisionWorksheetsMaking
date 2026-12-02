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

import math
import os
import random
import tempfile

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QImage, QMatrix3x3, QPainter, QPen, QQuaternion, QVector3D

try:  # Qt Quick is optional - without it Pirate-opoly says so and the rest of the arcade still works
    from PySide6.QtQuickWidgets import QQuickWidget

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
PLOT_DEPTH = 10.0
PLAZA_HALF = BOARD_HALF - TILE_DEPTH - PLOT_DEPTH  # 11.0
BOARD_TOP = 0.15
ROAD_IN, ROAD_OUT = BOARD_HALF + 2.0, BOARD_HALF + 10.0
WALK_OUT = ROAD_OUT + 3.0
QUAY_Z = -(WALK_OUT + 2.0)
DIE_HALF_M = 0.54
POT_POS = (-6.5, -6.0)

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
    words = list(words[:16]) + [("", "#ffffff")] * (16 - len(words[:16])) + [("FOR SALE", "#e63946")]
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

Item {
    id: root
    property real time: 0
    NumberAnimation on time { from: 0; to: 100000; duration: 100000000; loops: Animation.Infinite }
    property bool lowQuality: false
    property real kraken: 0
    property real cheer: 0
    property real erupt: 0
    property var routes: @@ROUTES@@
    property var dieFaces: @@DIEFACES@@

    function at(r, t) {
        var pts = routes[r]; var n = pts.length
        var f = (t - Math.floor(t)) * n; var i = Math.floor(f) % n; var k = f - Math.floor(f)
        var a = pts[i], b = pts[(i + 1) % n]
        return Qt.vector3d(a[0] + (b[0] - a[0]) * k, 0, a[1] + (b[1] - a[1]) * k)
    }
    function heading(r, t) {
        var pts = routes[r]; var n = pts.length
        var f = (t - Math.floor(t)) * n; var i = Math.floor(f) % n
        var a = pts[(i + n - 1) % n], b = pts[(i + 2) % n]
        return Math.atan2(b[0] - a[0], b[1] - a[1]) * 180 / Math.PI
    }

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
            }
        }
        Model { source: "#Cube"; y: bld.h * 100 + 15; scale: Qt.vector3d(bld.w * 1.05, 0.3, bld.d * 1.05); castsShadows: false
                materials: PrincipledMaterial { baseColor: Qt.darker(bld.col, 1.35); roughness: 0.9 } }
    }

    component Car: Node {
        id: car
        property int route: 0
        property real t0: 0
        property real lap: 60000
        property color col: "red"
        property bool bus: false
        property real t: t0
        scale: Qt.vector3d(1.7, 1.7, 1.7)
        NumberAnimation on t { from: car.t0; to: car.t0 + 1; duration: car.lap; loops: Animation.Infinite }
        position: root.at(route, t).plus(Qt.vector3d(0, 2, 0))
        eulerRotation.y: root.heading(route, t)
        Prim { source: "#Cube"; y: car.bus ? 95 : 48; scale: car.bus ? Qt.vector3d(1.5, 1.5, 4.6) : Qt.vector3d(1.3, 0.55, 2.5); col: car.col; rough: 0.35 }
        Prim { source: "#Cube"; y: car.bus ? 140 : 95; z: car.bus ? 0 : -15; scale: car.bus ? Qt.vector3d(1.52, 0.45, 4.3) : Qt.vector3d(1.15, 0.45, 1.3); col: "#bfe6ff"; rough: 0.1; castsShadows: false }
        Prim { source: "#Cube"; y: car.bus ? 172 : 120; z: car.bus ? 0 : -15; scale: car.bus ? Qt.vector3d(1.5, 0.12, 4.6) : Qt.vector3d(1.18, 0.1, 1.35); col: car.col; castsShadows: false }
        Repeater3D {
            model: 4
            Prim { source: "#Cylinder"; castsShadows: false
                   x: (index % 2 ? 1 : -1) * (car.bus ? 72 : 62)
                   y: 28; z: (index < 2 ? 1 : -1) * (car.bus ? 160 : 80)
                   eulerRotation.z: 90; scale: Qt.vector3d(0.56, 0.24, 0.56); col: "#2d2840" }
        }
        Prim { source: "#Cube"; y: car.bus ? 80 : 52; z: car.bus ? 231 : 126; scale: Qt.vector3d(car.bus ? 1.2 : 1.0, 0.12, 0.04); col: "#fff6b0"; glow: 0.8; castsShadows: false }
    }

    component Person: Node {
        id: person
        property int route: 0
        property real t0: 0
        property real lap: 200000
        property color shirt: "red"
        property color skin: "#f1c27d"
        property real t: t0
        scale: Qt.vector3d(1.5, 1.5, 1.5)
        NumberAnimation on t { from: person.t0; to: person.t0 + 1; duration: person.lap; loops: Animation.Infinite }
        property real step: root.time * 7 + t0 * 50
        position: root.at(route, t).plus(Qt.vector3d(0, Math.abs(Math.sin(step)) * 6, 0))
        eulerRotation.y: root.heading(route, t)
        eulerRotation.z: Math.sin(step) * 4
        Prim { source: "#Cylinder"; y: 25; scale: Qt.vector3d(0.3, 0.5, 0.22); col: "#3a3550"; castsShadows: false }
        Prim { source: "#Cylinder"; y: 70; scale: Qt.vector3d(0.42, 0.45, 0.3); col: person.shirt; castsShadows: false }
        Prim { source: "#Sphere"; y: 108; scale: Qt.vector3d(0.32, 0.32, 0.32); col: person.skin; castsShadows: false }
    }

    component Fan: Node {
        id: fan
        property color shirt: "red"
        property color skin: "#f1c27d"
        property real phase: 0
        scale: Qt.vector3d(1.5, 1.5, 1.5)
        y: Math.max(0, root.cheer * Math.abs(Math.sin(root.time * 9 + phase)) * 45 + Math.sin(root.time * 2 + phase) * 2)
        Prim { source: "#Cylinder"; y: 25; scale: Qt.vector3d(0.3, 0.5, 0.22); col: "#3a3550"; castsShadows: false }
        Prim { source: "#Cylinder"; y: 70; scale: Qt.vector3d(0.42, 0.45, 0.3); col: fan.shirt; castsShadows: false }
        Prim { source: "#Sphere"; y: 108; scale: Qt.vector3d(0.32, 0.32, 0.32); col: fan.skin; castsShadows: false }
        Prim { source: "#Cylinder"; x: -26; y: 82 + root.cheer * 30; eulerRotation.z: 20 + root.cheer * 130; scale: Qt.vector3d(0.09, 0.42, 0.09); col: fan.shirt; castsShadows: false }
        Prim { source: "#Cylinder"; x: 26; y: 82 + root.cheer * 30; eulerRotation.z: -20 - root.cheer * 130; scale: Qt.vector3d(0.09, 0.42, 0.09); col: fan.shirt; castsShadows: false }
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
        property int sign: 0
        onLevelChanged: { lot.grow = 0.05; growAnim.restart() }
        NumberAnimation { id: growAnim; target: lot; property: "grow"; from: 0.05; to: 1; duration: 900; easing.type: Easing.OutBack }
        // for sale: a little garden with a sign
        Node {
            visible: lot.level === 0
            Prim { source: "#Cube"; y: 8; scale: Qt.vector3d(5.4, 0.16, 9.2); col: "#8fd18a"; castsShadows: false }
            Prim { source: "#Cylinder"; x: -140; y: 160; z: 300; scale: Qt.vector3d(0.12, 3.2, 0.12); col: "#5a3d2a" }
            Prim { source: "#Cylinder"; x: 140; y: 160; z: 300; scale: Qt.vector3d(0.12, 3.2, 0.12); col: "#5a3d2a" }
            Repeater3D { model: 2
                Model { source: "#Rectangle"; y: 260; z: index ? 296 : 304; eulerRotation.y: index ? 180 : 0; scale: Qt.vector3d(3.4, 1.7, 1); castsShadows: false
                    materials: PrincipledMaterial { roughness: 0.6; baseColorMap: Texture { source: "@@SIGNS@@"; scaleU: 0.25; scaleV: 0.2; positionU: 0; positionV: 0 } } } }
            Repeater3D { model: 2
                Node { x: index ? 150 : -150; z: -220
                    Prim { source: "#Cylinder"; y: 120; scale: Qt.vector3d(0.35, 2.4, 0.35); col: "#7a4a22" }
                    Prim { source: "#Sphere"; y: 320; scale: Qt.vector3d(2.6, 2.8, 2.6); col: index ? "#3fbf5f" : "#2fa64f" } } }
        }
        // a house
        Node {
            visible: lot.level === 1; scale: Qt.vector3d(lot.grow, lot.grow, lot.grow)
            Prim { source: "#Cube"; y: 230; scale: Qt.vector3d(5.0, 4.6, 6.4); col: "#fff1d6" }
            Prim { source: "#Cube"; y: 460; eulerRotation.z: 45; scale: Qt.vector3d(3.9, 3.9, 7.0); col: lot.col }
            Prim { source: "#Cube"; x: 140; y: 640; z: -120; scale: Qt.vector3d(0.7, 2.2, 0.7); col: "#b5523b" }
            Prim { source: "#Cube"; y: 115; z: 321; scale: Qt.vector3d(1.2, 2.3, 0.06); col: "#8a5a35"; castsShadows: false }
            Repeater3D { model: 2
                Prim { source: "#Cube"; x: index ? 160 : -160; y: 280; z: 321; scale: Qt.vector3d(1.1, 1.1, 0.06); col: "#8ecae6"; castsShadows: false } }
            Prim { source: "#Sphere"; x: 140; y: 800 + (root.time * 90) % 220; z: -120; scale: Qt.vector3d(0.8, 0.8, 0.8)
                   col: "#eeeeee"; castsShadows: false; opacity: 1 - ((root.time * 90) % 220) / 220 }
        }
        // an apartment block
        Node {
            visible: lot.level === 2; scale: Qt.vector3d(lot.grow, lot.grow, lot.grow)
            Model { source: "#Cube"; y: 650; scale: Qt.vector3d(5.4, 13, 7.8)
                materials: PrincipledMaterial { baseColor: "#fdf0dc"; roughness: 0.85
                    baseColorMap: Texture { source: "@@WINDOWS@@"; tilingModeHorizontal: Texture.Repeat; tilingModeVertical: Texture.Repeat; scaleU: 2; scaleV: 4 } } }
            Prim { source: "#Cube"; y: 1320; scale: Qt.vector3d(5.8, 0.5, 8.2); col: lot.col }
            Repeater3D { model: 3
                Prim { source: "#Cube"; y: 380 + index * 330; z: 405; scale: Qt.vector3d(5.6, 0.3, 0.7); col: lot.col; castsShadows: false } }
            Prim { source: "#Cylinder"; x: -120; y: 1500; z: -150; scale: Qt.vector3d(1.4, 2.4, 1.4); col: "#a0612d" }
            Prim { source: "#Cone"; x: -120; y: 1620; z: -150; scale: Qt.vector3d(1.6, 0.9, 1.6); col: lot.col }
            Prim { source: "#Cube"; y: 140; z: 392; scale: Qt.vector3d(1.6, 2.8, 0.06); col: "#8a5a35"; castsShadows: false }
        }
        // a castle with a golden crown
        Node {
            visible: lot.level >= 3; scale: Qt.vector3d(lot.grow, lot.grow, lot.grow)
            Model { source: "#Cube"; y: 650; scale: Qt.vector3d(5.4, 13, 7.4)
                materials: PrincipledMaterial { baseColor: "#f0dcb4"; roughness: 0.9
                    baseColorMap: Texture { source: "@@WINDOWS@@"; tilingModeHorizontal: Texture.Repeat; tilingModeVertical: Texture.Repeat; scaleU: 2; scaleV: 4 } } }
            Repeater3D { model: 4
                Node {
                    x: (index % 2 ? 1 : -1) * 260; z: (index < 2 ? 1 : -1) * 350
                    Prim { source: "#Cylinder"; y: 850; scale: Qt.vector3d(2.2, 17, 2.2); col: "#f7e6c4" }
                    Prim { source: "#Cylinder"; y: 1720; scale: Qt.vector3d(2.5, 0.6, 2.5); col: "#e8d1a3" }
                    Prim { source: "#Cone"; y: 1750; scale: Qt.vector3d(2.7, 3.6, 2.7); col: lot.col }
                }
            }
            Repeater3D { model: 7
                Prim { source: "#Cube"; x: -270 + index * 90; y: 1340; z: 372; scale: Qt.vector3d(0.5, 0.8, 0.4); col: "#f0dcb4"; castsShadows: false } }
            Prim { source: "#Cylinder"; y: 1250; scale: Qt.vector3d(3.2, 25, 3.2); col: "#f7e6c4" }
            Prim { source: "#Cone"; y: 2500; scale: Qt.vector3d(3.9, 3.4, 3.9); col: lot.col }
            Prim { source: "#Cube"; y: 120; z: 372; scale: Qt.vector3d(2.0, 3.0, 0.1); col: "#8a5a35"; castsShadows: false }
            Node {
                y: 2950; eulerRotation.y: root.time * 25
                Prim { source: "#Cylinder"; scale: Qt.vector3d(3.4, 0.9, 3.4); col: "#ffcc33"; rough: 0.2; glow: 0.35 }
                Repeater3D { model: 6
                    Node { eulerRotation.y: index * 60
                        Prim { source: "#Cone"; x: 150; y: 40; scale: Qt.vector3d(0.9, 1.4, 0.9); col: "#ffcc33"; rough: 0.2; glow: 0.35 }
                        Prim { source: "#Sphere"; x: 172; y: 0; scale: Qt.vector3d(0.45, 0.45, 0.45); col: index % 2 ? "#e63946" : "#3a86ff"; glow: 0.3; castsShadows: false } } }
            }
            Prim { source: "#Cylinder"; x: 260; y: 2300; z: 350; scale: Qt.vector3d(0.15, 5, 0.15); col: "#5a3d2a" }
            Prim { source: "#Cube"; x: 380; y: 2700; z: 350; scale: Qt.vector3d(2.4, 1.3, 0.05); col: lot.col; castsShadows: false
                   eulerRotation.y: Math.sin(root.time * 5) * 18 }
        }
    }

    component Pawn: Node {
        id: pawn
        property string character: "captain"
        property color col: "red"
        property real flap: 0
        property real spin: 0
        property real scuttle: 0
        property bool active: false
        property bool onBase: true
        scale: Qt.vector3d(1.3, 1.3, 1.3)
        Node {
            visible: pawn.onBase
            Prim { source: "#Cylinder"; y: 7; scale: Qt.vector3d(0.85, 0.14, 0.85); col: Qt.darker(pawn.col, 1.3) }
            Prim { source: "#Cylinder"; y: 15; scale: Qt.vector3d(0.8, 0.03, 0.8); col: pawn.col; castsShadows: false }
        }
        Prim { source: "#Cylinder"; visible: pawn.active; y: 3; castsShadows: false
               scale: Qt.vector3d(1.25 + 0.12 * Math.sin(root.time * 6), 0.02, 1.25 + 0.12 * Math.sin(root.time * 6)); col: "#ffd60a"; glow: 0.8 }
        Prim { source: "#Cone"; visible: pawn.active; y: 240 + Math.sin(root.time * 5) * 12; eulerRotation.x: 180; castsShadows: false
               scale: Qt.vector3d(0.35, 0.45, 0.35); col: pawn.col; glow: 0.3 }
        // the captain
        Node {
            visible: pawn.character === "captain"; y: 16
            Prim { source: "#Cone"; scale: Qt.vector3d(0.72, 0.85, 0.72); col: pawn.col }
            Prim { source: "#Cylinder"; y: 50; scale: Qt.vector3d(0.42, 0.25, 0.42); col: pawn.col }
            Prim { source: "#Cylinder"; y: 34; scale: Qt.vector3d(0.6, 0.07, 0.6); col: "#2d2840"; castsShadows: false }
            Prim { source: "#Sphere"; y: 88; scale: Qt.vector3d(0.46, 0.46, 0.46); col: "#ffdcb8" }
            Prim { source: "#Sphere"; x: 9; y: 93; z: 20; scale: Qt.vector3d(0.07, 0.08, 0.06); col: "#2d2840"; castsShadows: false }
            Prim { source: "#Cylinder"; x: -9; y: 93; z: 20; eulerRotation.x: 90; scale: Qt.vector3d(0.13, 0.04, 0.13); col: "#2d2840"; castsShadows: false }
            Prim { source: "#Cylinder"; y: 110; scale: Qt.vector3d(0.78, 0.05, 0.62); col: "#2b2540" }
            Prim { source: "#Cylinder"; y: 122; scale: Qt.vector3d(0.42, 0.24, 0.42); col: "#2b2540" }
            Prim { source: "#Sphere"; y: 122; z: 21; scale: Qt.vector3d(0.09, 0.09, 0.04); col: "white"; castsShadows: false }
            Prim { source: "#Cylinder"; y: 112; scale: Qt.vector3d(0.44, 0.04, 0.44); col: pawn.col; castsShadows: false }
        }
        // Polly the parrot
        Node {
            visible: pawn.character === "parrot"; y: 16
            Prim { source: "#Sphere"; y: 52; scale: Qt.vector3d(0.5, 0.66, 0.46); col: pawn.col }
            Prim { source: "#Sphere"; y: 48; z: 13; scale: Qt.vector3d(0.32, 0.46, 0.22); col: "#ffe066"; castsShadows: false }
            Prim { source: "#Sphere"; y: 98; z: 4; scale: Qt.vector3d(0.4, 0.4, 0.4); col: Qt.lighter(pawn.col, 1.15) }
            Prim { source: "#Cone"; y: 94; z: 20; eulerRotation.x: 100; scale: Qt.vector3d(0.15, 0.24, 0.15); col: "#ffb703"; castsShadows: false }
            Repeater3D { model: 2
                Node { x: index ? 11 : -11; y: 104; z: 17
                    Prim { source: "#Sphere"; scale: Qt.vector3d(0.13, 0.13, 0.1); col: "white"; castsShadows: false }
                    Prim { source: "#Sphere"; z: 4; scale: Qt.vector3d(0.065, 0.065, 0.05); col: "#2d2840"; castsShadows: false } } }
            Prim { source: "#Sphere"; y: 125; scale: Qt.vector3d(0.12, 0.2, 0.12); col: "#ffcc33"; castsShadows: false }
            Repeater3D { model: 2
                Node { x: index ? 24 : -24; y: 70
                       eulerRotation.z: (index ? -1 : 1) * (10 + pawn.flap * (50 + 45 * Math.sin(root.time * 24)))
                    Prim { source: "#Sphere"; x: index ? 8 : -8; y: -18; scale: Qt.vector3d(0.14, 0.46, 0.34); col: Qt.darker(pawn.col, 1.2) } } }
            Prim { source: "#Cube"; y: 18; z: -20; eulerRotation.x: -35; scale: Qt.vector3d(0.2, 0.45, 0.05); col: Qt.darker(pawn.col, 1.35) }
        }
        // Crabby
        Node {
            visible: pawn.character === "crab"; y: 16
            x: Math.sin(root.time * (pawn.scuttle > 0 ? 16 : 1.5)) * (pawn.scuttle > 0 ? 6 : 1.5)
            Prim { source: "#Sphere"; y: 30; scale: Qt.vector3d(0.95, 0.44, 0.72); col: pawn.col }
            Repeater3D { model: 6
                Prim { source: "#Cube"; castsShadows: false
                       x: (index % 2 ? 1 : -1) * 48; y: 16; z: -18 + Math.floor(index / 2) * 16
                       eulerRotation.z: (index % 2 ? -1 : 1) * (28 + 12 * Math.sin(root.time * (pawn.scuttle > 0 ? 20 : 3) + index))
                       scale: Qt.vector3d(0.42, 0.06, 0.06); col: Qt.darker(pawn.col, 1.25) } }
            Repeater3D { model: 2
                Node { x: index ? 52 : -52; y: 48; z: 22
                       eulerRotation.x: -10 + 15 * Math.sin(root.time * 3 + index)
                    Prim { source: "#Sphere"; scale: Qt.vector3d(0.34, 0.27, 0.27); col: Qt.lighter(pawn.col, 1.1) }
                    Prim { source: "#Cube"; y: 12; z: 8; eulerRotation.x: -25 - 20 * Math.abs(Math.sin(root.time * 4 + index)); scale: Qt.vector3d(0.12, 0.05, 0.2); col: Qt.lighter(pawn.col, 1.1); castsShadows: false } } }
            Repeater3D { model: 2
                Node { x: index ? 13 : -13; z: 18
                    Prim { source: "#Cylinder"; y: 58; scale: Qt.vector3d(0.05, 0.32, 0.05); col: Qt.darker(pawn.col, 1.2); castsShadows: false }
                    Prim { source: "#Sphere"; y: 78; scale: Qt.vector3d(0.15, 0.15, 0.15); col: "white"; castsShadows: false }
                    Prim { source: "#Sphere"; y: 78; z: 6; scale: Qt.vector3d(0.08, 0.08, 0.06); col: "#2d2840"; castsShadows: false } } }
        }
        // Cheeky Monkey
        Node {
            visible: pawn.character === "monkey"; y: 16
            Node {
                y: 60; eulerRotation.x: pawn.spin
                Node { y: -60
                    Prim { source: "#Sphere"; y: 45; scale: Qt.vector3d(0.55, 0.66, 0.5); col: "#8b5a2b" }
                    Prim { source: "#Sphere"; y: 43; z: 14; scale: Qt.vector3d(0.34, 0.44, 0.22); col: "#ecc9a0"; castsShadows: false }
                    Prim { source: "#Sphere"; x: -14; y: 10; scale: Qt.vector3d(0.22, 0.2, 0.3); col: "#8b5a2b"; castsShadows: false }
                    Prim { source: "#Sphere"; x: 14; y: 10; scale: Qt.vector3d(0.22, 0.2, 0.3); col: "#8b5a2b"; castsShadows: false }
                    Prim { source: "#Sphere"; y: 96; scale: Qt.vector3d(0.5, 0.48, 0.48); col: "#8b5a2b" }
                    Prim { source: "#Sphere"; y: 91; z: 15; scale: Qt.vector3d(0.38, 0.3, 0.24); col: "#ecc9a0"; castsShadows: false }
                    Prim { source: "#Sphere"; x: -28; y: 98; scale: Qt.vector3d(0.2, 0.2, 0.1); col: "#ecc9a0"; castsShadows: false }
                    Prim { source: "#Sphere"; x: 28; y: 98; scale: Qt.vector3d(0.2, 0.2, 0.1); col: "#ecc9a0"; castsShadows: false }
                    Prim { source: "#Sphere"; x: -8; y: 101; z: 22; scale: Qt.vector3d(0.07, 0.08, 0.05); col: "#2d2840"; castsShadows: false }
                    Prim { source: "#Sphere"; x: 8; y: 101; z: 22; scale: Qt.vector3d(0.07, 0.08, 0.05); col: "#2d2840"; castsShadows: false }
                    Prim { source: "#Cylinder"; y: 113; scale: Qt.vector3d(0.5, 0.09, 0.5); col: pawn.col; castsShadows: false }
                    Prim { source: "#Cylinder"; y: 40; z: -32; eulerRotation.x: -55; scale: Qt.vector3d(0.07, 0.55, 0.07); col: "#8b5a2b"; castsShadows: false }
                    Repeater3D { model: 2
                        Prim { source: "#Cylinder"; x: index ? 30 : -30; y: 72 + 8 * Math.sin(root.time * 4 + index * 3)
                               eulerRotation.z: (index ? -1 : 1) * (40 + 20 * Math.sin(root.time * 4 + index * 3))
                               scale: Qt.vector3d(0.09, 0.4, 0.09); col: "#8b5a2b"; castsShadows: false } }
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
            clearColor: "#a9dcff"
            backgroundMode: SceneEnvironment.Color
            antialiasingMode: root.lowQuality ? SceneEnvironment.NoAA : SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.Medium
            fog: Fog { enabled: true; color: "#cbe9ff"; depthEnabled: true; depthNear: 16000; depthFar: 52000 }
        }
        PerspectiveCamera { id: cam; objectName: "cam"; fieldOfView: 52; clipNear: 20; clipFar: 90000; frustumCullingEnabled: true
                            position: Qt.vector3d(0, 9500, 7000); eulerRotation.x: -50 }
        DirectionalLight {
            eulerRotation: Qt.vector3d(-52, -38, 0); brightness: 1.05
            castsShadow: !root.lowQuality; shadowMapQuality: Light.ShadowMapQualityHigh; shadowFactor: 45
            shadowMapFar: 26000; shadowBias: 12
        }
        DirectionalLight { eulerRotation: Qt.vector3d(-35, 150, 0); brightness: 0.45 }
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


def _instances(src: str, entries, extra: str = "", rough: float = 0.8) -> str:
    """One draw call for many copies (position (m), scale, colour)."""
    if not entries:
        return ""
    rows = ",\n".join(f'InstanceListEntry {{ position: {v3(*pos)}; scale: {sc(*size)}; color: "{col}"'
                      + (f"; eulerRotation: {sc(*rot)}" if rot else "") + " }"
                      for pos, size, col, rot in entries)
    return (f'Model {{ source: "{src}"; {extra}\n instancing: InstanceList {{ instances: [\n{rows}\n] }}\n'
            f' materials: PrincipledMaterial {{ baseColor: "white"; roughness: {rough} }} }}\n')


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

    def route(self, pts) -> int:
        self.routes.append(pts)
        return len(self.routes) - 1

    def build(self) -> str:
        parts = [self._ground(), self._board(), self._plots(), self._roads(), self._city(), self._harbour(),
                 self._plaza(), self._traffic(), self._people(), self._sky(), self._game_objects()]
        head = (QML_HEAD.replace("@@WINDOWS@@", self.windows_url).replace("@@DICE@@", self.dice_url)
                .replace("@@SIGNS@@", self.sign_url)
                .replace("@@ROUTES@@", repr(self.routes)).replace("@@DIEFACES@@", repr(self.die_faces)))
        return head + "".join(parts) + QML_TAIL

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
            _box((0, BOARD_TOP / 2 - 0.01, 0), (2 * h + 0.4, BOARD_TOP, 2 * h + 0.4), "#8a5a35", "castsShadows: false"),
            f'Model {{ source: "#Rectangle"; position: {v3(0, BOARD_TOP + 0.005, 0)}; eulerRotation.x: -90; '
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
        looks = {"map": ("#8ecae6", 9.0, "#1f6fb8"), "game": ("#c084fc", 11.0, "#ff00d4"), "chest": ("#f6bd60", 13.0, "#ffcc33")}
        rng = random.Random(9)
        for sq in self.squares:
            x, z = self.lot_xz(sq.index)
            side = sq.index // (self.geo.side - 1)
            ox, oz = self.outward(side)
            if sq.kind in looks:
                col, hgt, glow = looks[sq.kind]
                w, d = (5.4, 8.0) if side in (0, 2) else (8.0, 5.4)
                out.append(f'Building {{ position: {v3(x, BOARD_TOP, z)}; w: {w}; d: {d}; h: {hgt}; col: "{col}" }}\n')
                fx, fz = x + ox * 4.1, z + oz * 4.1
                sw = (4.6, 1.1, 0.25) if side in (0, 2) else (0.25, 1.1, 4.6)
                out.append(_box((fx, BOARD_TOP + 4.4, fz), sw, glow, "glow: 0.7; castsShadows: false"))
                aw = (5.0, 0.2, 1.6) if side in (0, 2) else (1.6, 0.2, 5.0)
                out.append(_box((x + ox * 4.6, BOARD_TOP + 3.0, z + oz * 4.6), aw, rng.choice(SHIRTS), "castsShadows: false"))
            elif sq.kind != "word":  # the four big corner buildings
                hgt = {"start": 26.0, "brig": 16.0, "bay": 30.0, "kraken": 22.0}[sq.kind]
                col = {"start": "#a0c4ff", "brig": "#9ca3af", "bay": "#ffd6a5", "kraken": "#bdb2ff"}[sq.kind]
                out.append(f'Building {{ position: {v3(x, BOARD_TOP, z)}; w: 9.0; d: 9.0; h: {hgt}; col: "{col}" }}\n')
        return "".join(out)

    def _roads(self) -> str:
        out = []
        mid = (ROAD_IN + ROAD_OUT) / 2
        w = ROAD_OUT - ROAD_IN
        span = 2 * ROAD_OUT
        for dx, dz, sx, sz in ((0, mid, span, w), (0, -mid, span, w), (mid, 0, w, span), (-mid, 0, w, span)):
            out.append(_box((dx, 0.0, dz), (sx, 0.04, sz), "#4a4e5a", "castsShadows: false"))
        for half, width in ((BOARD_HALF + 1.0, 2.0), (ROAD_OUT + 1.5, 3.0)):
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
        out.append(_instances("#Sphere", lamps, "castsShadows: false", 0.2))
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
                if side != "s" and z < QUAY_Z + depth / 2 + 1:
                    continue
                out.append(f'Building {{ position: {v3(x, 0, z)}; w: {w:.2f}; d: {d:.2f}; h: {hgt:.2f}; col: "{col}" }}\n')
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
        # the fountain in the middle of the city
        out.append(_model("#Cylinder", (0, t + 0.4, 0), (8.0, 0.8, 8.0), "#cfd8e3"))
        out.append(_model("#Cylinder", (0, t + 0.78, 0), (7.2, 0.12, 7.2), "#58c4f0", "castsShadows: false; rough: 0.1"))
        out.append(_model("#Cylinder", (0, t + 2.0, 0), (1.2, 3.2, 1.2), "#cfd8e3"))
        out.append(_model("#Cylinder", (0, t + 3.6, 0), (3.6, 0.3, 3.6), "#cfd8e3"))
        for j in range(12):
            a = j * 2 * math.pi / 12
            out.append(
                f'Prim {{ source: "#Sphere"; castsShadows: false; col: "#bfeaff"; rough: 0.1\n'
                f'  property real u: (root.time * 0.8 + {j % 3 / 3:.2f}) % 1\n'
                f'  position: Qt.vector3d({math.cos(a) * 280:.0f} * u, {(t + 3.8) * 100:.0f} + 220 * u - 380 * u * u, {math.sin(a) * 280:.0f} * u)\n'
                f'  scale: Qt.vector3d(0.4, 0.4, 0.4) }}\n')
        trunks, crowns = [], []
        for x, z in ((-8.5, -8.5), (8.5, -8.5), (-8.5, 8.5), (8.5, 8.5), (0, 8.8), (-8.8, 0)):
            trunks.append(((x, t + 1.4, z), (0.45, 2.8, 0.45), "#7a4a22", None))
            crowns.append(((x, t + 3.8, z), (3.4, 3.6, 3.4), self.rng.choice(["#3fbf5f", "#2fa64f", "#57cc72"]), None))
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
        sx, sz = 6.5, -6.0
        out.append(_box((sx, t + 0.8, sz), (2.4, 1.6, 2.4), "#cfd8e3"))
        out.append(_model("#Cone", (sx, t + 1.6, sz), (1.8, 2.8, 1.8), "#b8c2cc"))
        out.append(_model("#Sphere", (sx, t + 4.7, sz), (1.2, 1.2, 1.2), "#b8c2cc"))
        out.append(_model("#Cylinder", (sx, t + 5.3, sz), (1.8, 0.16, 1.4), "#9aa5b1"))
        for x, z, rot in ((-4.0, 6.0, 0), (4.0, 6.0, 0), (-6.0, -4.0, 90)):
            out.append(_box((x, t + 0.45, z), (2.6, 0.24, 0.9), "#a0612d", f"eulerRotation.y: {rot}"))
        return "".join(out)

    def _traffic(self) -> str:
        out = []
        inner = self.route(rrect_route(ROAD_IN + 2.0, 6.0, 360, clockwise=True))
        outer = self.route(rrect_route(ROAD_OUT - 2.0, 8.0, 400))
        rng = random.Random(5)
        for lane, n, lap in ((inner, 12, 42000), (outer, 13, 48000)):
            for k in range(n):
                bus = k % 6 == 3
                col = "#ffbe0b" if k % 6 == 1 else ("#e63946" if bus else rng.choice(CAR_COLORS))
                out.append(f'Car {{ route: {lane}; t0: {k / n + rng.uniform(-0.01, 0.01):.3f}; lap: {lap}; col: "{col}"; '
                           f'bus: {"true" if bus else "false"} }}\n')
        return "".join(out)

    def _people(self) -> str:
        out = []
        inner_walk = self.route(rrect_route(BOARD_HALF + 1.4, 1.5, 360))
        outer_walk = self.route(rrect_route(ROAD_OUT + 1.0, 1.5, 420, clockwise=True))
        outer_walk2 = self.route(rrect_route(ROAD_OUT + 2.0, 1.5, 420))
        rng = random.Random(6)
        for lane, n in ((inner_walk, 14), (outer_walk, 16), (outer_walk2, 12)):
            for k in range(n):
                lap = rng.randint(160000, 240000)
                out.append(f'Person {{ route: {lane}; t0: {(k + rng.uniform(0, 0.6)) / n:.3f}; lap: {lap}; '
                           f'shirt: "{rng.choice(SHIRTS)}"; skin: "{rng.choice(SKINS)}" }}\n')
        # a cheering crowd on the pavement right next to the board
        rng = random.Random(8)
        r = BOARD_HALF + 0.6
        for k in range(20):
            u = rng.uniform(-r + 4, r - 4)
            x, z = ((u, r), (r, u), (-r, u), (u, -r))[k % 4]
            yaw = math.degrees(math.atan2(-x if abs(x) >= abs(z) else 0, -z if abs(z) > abs(x) else 0))
            out.append(f'Fan {{ position: {v3(x, 0.14, z)}; eulerRotation.y: {yaw:.0f}; shirt: "{rng.choice(SHIRTS)}"; '
                       f'skin: "{rng.choice(SKINS)}"; phase: {rng.uniform(0, 6):.2f} }}\n')
        return "".join(out)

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

    def _game_objects(self) -> str:
        out = []
        for i, sq in enumerate(self.squares):
            if sq.kind != "word":
                continue
            x, z = self.lot_xz(i)
            ox, oz = self.outward(i // (self.geo.side - 1))
            yaw = math.degrees(math.atan2(ox, oz))
            out.append(f'Lot {{ objectName: "lot{i}"; position: {v3(x, BOARD_TOP, z)}; eulerRotation.y: {yaw:.0f} }}\n')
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


class CityView(QQuickWidget if HAVE_QUICK else object):
    """The live 3D city. Check `.ok` after creating it."""

    def __init__(self, geo, squares, board_image: QImage, die_kinds: list[tuple[str, str]], die_faces: list[list[int]],
                 group_colors: list[str], parent=None):
        super().__init__(parent)
        self.ok = False
        self.setResizeMode(QQuickWidget.SizeRootObjectToView)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.setClearColor(QColor("#a9dcff"))
        signs = [(sq.word, group_colors[sq.group]) for sq in squares if sq.kind == "word"]
        stamp = random.randint(0, 10 ** 9)
        builder = CityBuilder(geo, squares, _save(board_image, f"board_{stamp}.jpg"), _save(signs_texture(signs), f"signs_{stamp}.jpg"),
                              _save(windows_texture(), "windows.png"), _save(dice_texture(die_kinds), "dice.png"), die_faces)
        self.builder = builder
        qml_path = os.path.join(_texture_dir(), f"city_{stamp}.qml")
        with open(qml_path, "w", encoding="utf-8") as f:
            f.write(builder.build())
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
        self.pot_obj = find("potpile")
        self.ok = all(o is not None for o in [self.view, self.cam, *self.pawns, *self.dice, self.highlight_obj])
        self._frames = 0
        self._fps_clock = None
        self.quickWindow().frameSwapped.connect(self._count_frame)
        self.fps = 0.0
        self._slow_seconds = 0

    # -- per-frame updates from the game --------------------------------------
    def set_camera(self, eye, target) -> None:
        self.cam.setProperty("position", QVector3D(eye[0] * 100, eye[1] * 100, eye[2] * 100))
        self.cam.setProperty("rotation", look_quat(eye, target))

    def set_pawn(self, k: int, visible: bool, pos=(0, 0, 0), yaw: float = 0.0, character: str = "captain",
                 color: str = "red", flap: float = 0.0, spin: float = 0.0, scuttle: float = 0.0, active: bool = False,
                 on_base: bool = True) -> None:
        o = self.pawns[k]
        o.setProperty("visible", visible)
        if not visible:
            return
        o.setProperty("position", QVector3D(pos[0] * 100, pos[1] * 100, pos[2] * 100))
        o.setProperty("eulerRotation", QVector3D(0, yaw, 0))
        o.setProperty("character", character)
        o.setProperty("col", QColor(color))
        o.setProperty("flap", flap)
        o.setProperty("spin", spin)
        o.setProperty("scuttle", scuttle)
        o.setProperty("active", active)
        o.setProperty("onBase", on_base)

    def set_die(self, k: int, visible: bool, pos=(0, 0, 0), rot=None, kind: int = 0) -> None:
        o = self.dice[k]
        o.setProperty("visible", visible)
        if not visible:
            return
        o.setProperty("position", QVector3D(pos[0] * 100, pos[1] * 100, pos[2] * 100))
        if rot is not None:
            o.setProperty("rotation", mat_to_quat(rot))
        o.setProperty("kind", kind)

    def set_lot(self, i: int, level: int, color: str) -> None:
        o = self.lots.get(i)
        if o is None:
            return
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
            if self.fps < 22 and self.isVisible():
                self._slow_seconds += 1
                if self._slow_seconds >= 3 and not self.root.property("lowQuality"):
                    self.root.setProperty("lowQuality", True)  # no shadows / anti-aliasing
            else:
                self._slow_seconds = 0
