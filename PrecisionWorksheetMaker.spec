# PyInstaller build recipe for PrecisionWorksheetMaker.exe (one file, no console).
#
#   pyinstaller --noconfirm PrecisionWorksheetMaker.spec
#
# Pirate-opoly's 3D city needs Qt Quick 3D, which brings Qt's QML engine along. PyInstaller would
# otherwise pack every QML module Qt ships (web browser engine, charts, maps...), hundreds of MB, so
# this keeps only the QML pieces and libraries the app really uses.

import os

block_cipher = None

EXCLUDE_MODULES = [
    "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.QtWebSockets", "PySide6.QtWebView", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtBluetooth",
    "PySide6.QtSensors", "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtGraphs", "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DExtras", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DAnimation", "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtTextToSpeech",
    "PySide6.QtSerialPort", "PySide6.QtSerialBus", "PySide6.QtNfc", "PySide6.QtSpatialAudio", "PySide6.QtHttpServer",
    "PySide6.QtQuickControls2", "PySide6.QtQuickTest", "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtSql", "PySide6.QtStateMachine", "PySide6.QtVirtualKeyboard", "PySide6.QtWebEngine",
]

a = Analysis(
    ["run.py"],
    pathex=[],
    binaries=[],
    datas=[("precision_worksheets/assets", "precision_worksheets/assets")],
    hiddenimports=["PySide6.QtMultimedia", "PySide6.QtQuickWidgets", "PySide6.QtQuick3D", "PySide6.QtQuick", "PySide6.QtQml"],
    hookspath=[],
    runtime_hooks=[],
    excludes=EXCLUDE_MODULES,
    cipher=block_cipher,
    noarchive=False,
)

# QML: keep the core language, plain Qt Quick (plus its Window module) and Qt Quick 3D itself.
KEEP_QML = ("QtQml/", "QtQuick/Window/")
KEEP_QML_FLAT = ("QtQuick/", "QtQuick3D/")  # just the files directly in these folders, not their sub-modules
DROP_LIBS = ("WebEngine", "WebChannel", "WebSockets", "WebView", "Qt6Pdf", "Qt6Charts", "DataVisualization", "Qt6Graphs",
             "Location", "Positioning", "Sensors", "RemoteObjects", "Scxml", "TextToSpeech", "Qt63D", "Qt6Bluetooth",
             "Qt6Nfc", "SerialPort", "SerialBus", "SpatialAudio", "VirtualKeyboard", "QuickControls2", "QuickDialogs2",
             "QuickTemplates2", "QuickTest", "Qt6Test", "Quick3DParticles", "Quick3DPhysics", "Quick3DXr", "Quick3DHelpers",
             "Quick3DEffects", "Quick3DAssetUtils", "Quick3DSpatialAudio", "QuickTimeline", "QuickParticles", "QuickShapes",
             "QuickEffects", "QuickVectorImage", "Qt6Wayland", "Qt6Sql", "Qt6Designer", "Qt6Help", "Qt6HttpServer",
             "QuickLayouts", "Qt5Compat", "LabsAnimation", "LabsFolderListModel", "LabsQmlModels", "LabsSettings",
             "LabsSharedImage", "LabsWavefrontMesh", "LabsPlatform", "LabsSynchronizer")


def _qml_rel(dest):
    d = dest.replace("\\", "/")
    marker = "/qml/"
    return d.split(marker, 1)[1] if marker in d else None


def _keep(entry):
    dest = entry[0]
    rel = _qml_rel(dest)
    if rel is not None:
        if rel.startswith(KEEP_QML):
            return True
        for flat in KEEP_QML_FLAT:
            if rel.startswith(flat) and "/" not in rel[len(flat):]:
                return True
        return False
    name = os.path.basename(dest.replace("\\", "/"))
    return not any(part.lower() in name.lower() for part in DROP_LIBS)


a.datas = [e for e in a.datas if _keep(e)]
a.binaries = [e for e in a.binaries if _keep(e)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="PrecisionWorksheetMaker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
)
