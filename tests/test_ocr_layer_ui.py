"""QML integration tests of staged OCR controls and mask menus."""
import os
from pathlib import Path

from PySide6.QtCore import Q_ARG, QMetaObject, QObject, QPoint, Property, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlExpression
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest


QML_DIR = Path(__file__).resolve().parents[1] / "src/haizflow/desktop/qml"


class Backend(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.removes = True
        self.mode = "patch"
        self.calls = []

    @Property(bool, notify=changed)
    def removeOriginalSubtitles(self):
        return self.removes

    @Property(str, notify=changed)
    def originalSubtitleRemovalMode(self):
        return self.mode

    @Property("QVariantMap", constant=True)
    def reviewPreviewMedia(self):
        return {}

    @Slot("QVariantMap", result=bool)
    def setOriginalSubtitleRegion(self, region):
        self.calls.append(("region", dict(region)))
        self.changed.emit()
        return True

    @Slot(str, "QVariantMap", result=bool)
    def setManualSubtitleTreatment(self, mode, region):
        self.calls.append(("region", dict(region)))
        self.calls.append(("mode", mode))
        self.removes = mode != "keep"
        if mode != "keep":
            self.mode = mode
        self.changed.emit()
        return True

    @Slot(str, result=str)
    def addMask(self, mode):
        self.calls.append(("add", mode))
        return "extra"

    @Slot(str, "QVariantMap", str, result=bool)
    @Slot(str, "QVariantMap", str, int, result=bool)
    def updateOcrLayer(self, clip_id, region, mode, time_ms=None):
        self.calls.append(("layer", clip_id, dict(region), mode) if time_ms is None
                          else ("point", clip_id, dict(region), mode, time_ms))
        return True


def test_keep_selection_is_applied_even_when_region_commit_refreshes_bindings():
    app = QGuiApplication.instance() or QGuiApplication([])
    if os.getenv("HAIZFLOW_UI_CAPTURE_DIR") and os.name == "nt":
        for font in ("SegUIVar.ttf", "SegoeIcons.ttf"):
            path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / font
            if path.is_file():
                QFontDatabase.addApplicationFont(str(path))
    engine = QQmlEngine()
    backend = Backend()
    engine.rootContext().setContextProperty("ocrBackend", backend)
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 360; height: 390; visible: true; color: Theme.surface
    Component.onCompleted: I18n.language = "vi"
    QtObject {{
        id: testInspector
        objectName: "testInspector"
        property var selectedOcrLayer: ({{clip_id: "ocr-source-region", primary: true,
            region: {{x_percent: 10, y_percent: 40, width_percent: 60, height_percent: 15}}}})
        property var ocrLayers: [selectedOcrLayer]
        property var ocrModeDrafts: ({{}})
        property string ocrOwner: "source-a"
        property int committedStrength: 0
        property int strengthEdits: 0
        property int previewStrength: 0
        signal ocrBlurCommitted(string clipId, int strength)
        signal ocrBlurPreviewed(string clipId, int strength)
        onOcrBlurCommitted: function(clipId, strength) {{
            if (clipId !== selectedOcrLayer.clip_id) return;
            committedStrength = strength;
            strengthEdits += 1;
            selectedOcrLayer = Object.assign({{}}, selectedOcrLayer, {{blur_strength: strength}});
        }}
        onOcrBlurPreviewed: (clipId, strength) => {{ previewStrength = strength; }}
        property var ocrRegionDraft: ({{x_percent: 15, y_percent: 55, width_percent: 60, height_percent: 15}})
        property int ocrPointDraftTime: -1
        property bool ocrComparisonEnabled: true
        property bool ocrComparing: false
        signal ocrCompareRequested()
        onOcrCompareRequested: ocrComparing = !ocrComparing
        property bool editable: true
        property bool taskQueued: false
        property bool maskLayerEnabled: true
        signal ocrModeDraftRequested(string clipId, string mode)
        signal maskLayerRequested(string mode)
        signal ocrLayerSelected(string clipId)
        signal ocrRegionDiscardRequested()
        onOcrModeDraftRequested: function(clipId, mode) {{
            ocrModeDrafts = Object.assign({{}}, ocrModeDrafts, {{[clipId]: mode}});
        }}
        onMaskLayerRequested: function(mode) {{
            const id = ocrBackend.addMask(mode);
            selectedOcrLayer = {{clip_id: id, name: "Lớp che 1", primary: false, mode: mode, pending: true, region: ocrRegionDraft}};
            ocrLayers = [selectedOcrLayer];
        }}
    }}
    SectionHeader {{ x: 16; y: 14; width: parent.width - 32; title: "Che phụ đề" }}
    ManualImageToolPanel {{
        id: panel; objectName: "panel"
        x: 16; y: 54; width: parent.width - 32
        inspector: testInspector
        controller: ocrBackend
    }}
    StudioButton {{
        objectName: "applyButton"
        anchors.right: panel.right; anchors.left: panel.left
        anchors.top: panel.bottom; anchors.topMargin: 16
        text: "Áp dụng"; variant: "primary"
        onClicked: panel.applyTreatment()
    }}
}}'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    try:
        window.requestActivate()
        QTest.qWait(50)
        selector = window.findChild(QQuickItem, "ocrTreatmentSelector")
        assert selector is not None
        def visual(item, name):
            if item.objectName() == name:
                return item
            return next((match for child in item.childItems() if (match := visual(child, name)) is not None), None)

        for mode in ("keep", "blur", "patch"):
            still = visual(selector, f"manualCoverStill_{mode}")
            assert still is not None and still.property("loaded")
        if directory := os.getenv("HAIZFLOW_UI_CAPTURE_DIR"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            assert window.grabWindow().save(str(Path(directory) / "manual-subtitle-cover.png"))
        slider = window.findChild(QQuickItem, "ocrBlurStrengthSlider")
        assert not slider.isVisible()  # Patch never exposes blur strength.
        assert window.findChild(QObject, "addOcrLayerButton") is not None
        assert window.findChild(QObject, "ocrLayerSelector") is not None
        keep = visual(selector, "manualCoverMode_keep")
        keep.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Space)
        QTest.qWait(30)
        panel = window.findChild(QObject, "panel")
        assert panel.property("draftTreatment") == "keep", {
            "value": selector.property("currentMode"),
            "enabled": selector.property("enabled"), "width": selector.property("width"),
            "selected": panel.property("clipId"),
        }
        assert window.findChild(QQuickItem, "ocrLayerSelector").property("currentText") == "Giữ nguyên · Tự động"
        # Exercise the same panel command used by the inspector's Apply button;
        # offscreen popup animations can swallow a synthetic second click.
        assert QMetaObject.invokeMethod(panel, "applyTreatment", Qt.DirectConnection)
        QTest.qWait(30)
        assert backend.calls[-1] == ("mode", "keep")
        assert not backend.removes
        # Adding a layer is only a draft. It must not start OCR or apply a mask.
        before = len(backend.calls)
        add = window.findChild(QObject, "addOcrLayerButton")
        assert QMetaObject.invokeMethod(add, "clicked", Qt.DirectConnection)
        QTest.qWait(60)
        patch_action = add.findChild(QQuickItem, "addPatchMaskAction")
        assert patch_action.isVisible()
        assert QMetaObject.invokeMethod(patch_action, "triggered", Qt.DirectConnection)
        assert backend.calls[before:] == [("add", "patch")]
        assert panel.property("clipId") == "extra"
        assert panel.property("draftTreatment") == "patch"
        assert visual(selector, "manualCoverMode_keep") is None
        assert QMetaObject.invokeMethod(selector, "modeSelected", Qt.DirectConnection, Q_ARG(str, "blur"))
        assert panel.property("draftTreatment") == "blur"
        assert window.findChild(QQuickItem, "ocrLayerSelector").property("currentText") == "Làm mờ · Lớp che 1"
        assert QMetaObject.invokeMethod(panel, "applyTreatment", Qt.DirectConnection)
        assert backend.calls[-1][0:2] == ("layer", "extra")
        assert backend.calls[-1][-1] == "blur"
        assert not backend.removes  # Independent of the primary keep setting.

        inspector = window.findChild(QObject, "testInspector")
        set_blur = QQmlExpression(engine.rootContext(), inspector, '''
            ocrModeDrafts = ({});
            selectedOcrLayer = Object.assign({}, selectedOcrLayer, {mode: "blur", pending: false, blur_strength: 100});
        ''')
        set_blur.evaluate()
        QTest.qWait(40)
        assert slider.isVisible()
        assert not window.findChild(QQuickItem, "ocrTreatmentHint").isVisible()
        start = slider.mapToScene(slider.property("handle").position()).toPoint() + QPoint(8, 8)
        end = start + QPoint(45, 0)
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, end)
        assert inspector.property("previewStrength") > 100
        assert inspector.property("strengthEdits") == 0
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
        assert inspector.property("committedStrength") > 100
        assert inspector.property("strengthEdits") == 1
        assert inspector.property("previewStrength") == 0
        button = window.findChild(QQuickItem, "ocrCompareButton")
        assert button.isVisible()
        button.clicked.emit()
        assert inspector.property("ocrComparing")
        before = len(backend.calls)
        QQmlExpression(engine.rootContext(), inspector, '''
            selectedOcrLayer = {clip_id: "extra", mode: "patch", motion_points: [{time_ms: 0}]};
            ocrRegionDraft = {x_percent: 10, y_percent: 20, width_percent: 40, height_percent: 30};
            ocrPointDraftTime = 1250;
        ''').evaluate()
        assert len(backend.calls) == before
        panel.applyTreatment()
        assert backend.calls[-1] == ("point", "extra", {"x_percent": 10, "y_percent": 20,
                                                        "width_percent": 40, "height_percent": 30}, "patch", 1250)
        if directory := os.getenv("HAIZFLOW_UI_CAPTURE_DIR"):
            QTest.qWait(100)
            Path(directory).mkdir(parents=True, exist_ok=True)
            assert window.grabWindow().save(str(Path(directory) / "ocr-layer-panel.png"))
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()


def test_layer_menu_opens_with_readable_items():
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import QtQuick.Controls.Basic
import "{QML_DIR.as_uri()}"
ApplicationWindow {{
    width: 480; height: 260; visible: true
    OcrLayerList {{
        x: 16; y: 16; width: 420
        selectedId: "extra"
        layers: [{{clip_id: "extra", track_id: "extra", name: "Lớp che 1",
            primary: false, visible: true}}]
    }}
}}'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    try:
        QTest.qWait(50)
        button = window.findChild(QQuickItem, "ocrLayerMenuButton")
        point = button.mapToScene(button.boundingRect().center())
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(point.x()), round(point.y())))
        QTest.qWait(50)
        menu = window.findChild(QObject, "ocrLayerMenu")
        assert menu.property("opened")
        assert menu.property("width") >= 180
        labels = [obj.property("text") for obj in window.findChildren(QObject, "menuItemLabel")]
        assert "Ẩn lớp" in labels and "Xóa lớp" in labels
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()


def test_live_mask_drag_previews_without_writing_until_release():
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import "{QML_DIR.as_uri()}"
Window {{
    width: 400; height: 300; visible: true
    OcrRegionOverlay {{
        objectName: "mask"; anchors.fill: parent
        interactive: true; editing: true; livePreview: true
        region: ({{x_percent: 25, y_percent: 20, width_percent: 50, height_percent: 20}})
        property int commits: 0
        property real previewX: -1
        property real savedX: -1
        onRegionPreviewed: value => previewX = value ? value.x_percent : -1
        onRegionEdited: value => {{ commits++; savedX = value.x_percent }}
    }}
}}'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    try:
        assert window is not None
        QTest.qWait(40)
        mask = window.findChild(QObject, "mask")
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, QPoint(200, 90))
        QTest.mouseMove(window, QPoint(240, 90))
        assert mask.property("previewX") == 35
        assert mask.property("commits") == 0
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(240, 90))
        assert mask.property("commits") == 1
        assert mask.property("savedX") == 35
        assert mask.property("previewX") == -1
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()


def test_only_the_selected_mask_has_a_frame_while_editing():
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import "{QML_DIR.as_uri()}"
Window {{
    width: 400; height: 300; visible: true
    OcrLayersOverlay {{
        objectName: "maskOverlay"; anchors.fill: parent
        interactive: true; editing: true; selectedLayerId: "blur"
        layers: [
            {{clip_id: "blur", enabled: true, start_ms: 0, duration_ms: 500,
              region: {{x_percent: 25, y_percent: 20, width_percent: 50, height_percent: 20}}}},
            {{clip_id: "patch", enabled: true, start_ms: 0, duration_ms: 500,
              region: {{x_percent: 25, y_percent: 40, width_percent: 50, height_percent: 20}}}}
        ]
    }}
}}'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    try:
        overlay = window.findChild(QQuickItem, "maskOverlay")

        def widths():
            boxes = [child for layer in overlay.childItems() for canvas in layer.childItems()
                     for child in canvas.childItems() if child.objectName() == "ocrRegionBox"]
            return sorted(QQmlExpression(engine.rootContext(), box, "border.width").evaluate()[0] for box in boxes)

        assert widths() == [0, 2]
        overlay.setProperty("editing", False)
        assert widths() == [0, 0]
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()


def test_animated_mask_outline_interpolates_size_and_can_be_resized():
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(f'''import QtQuick
import "{QML_DIR.as_uri()}"
Window {{
    width: 400; height: 300; visible: true
    OcrLayersOverlay {{
        id: overlay; objectName: "motionMask"; anchors.fill: parent
        interactive: true; editing: true; selectedLayerId: "moving"; positionSeconds: 0.5
        property var lastCommit: null
        onRegionEdited: (id, region) => lastCommit = region
        layers: [{{clip_id: "moving", enabled: true, start_ms: 0, duration_ms: 1500,
            region: {{x_percent: 25, y_percent: 20, width_percent: 20, height_percent: 20}},
            motion_points: [{{time_ms: 0, x_percent: 25, y_percent: 20, width_percent: 20, height_percent: 20}},
                            {{time_ms: 1000, x_percent: 25, y_percent: 20, width_percent: 40, height_percent: 40}}]}}]
    }}
}}'''.encode(), QUrl())
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window
    try:
        QTest.qWait(60)
        overlay = window.findChild(QQuickItem, "motionMask")
        box = next(child for layer in overlay.childItems() for canvas in layer.childItems()
                   for child in canvas.childItems() if child.objectName() == "ocrRegionBox")
        assert (box.width(), box.height()) == (120, 90)
        handle = next(child for child in box.childItems() if child.objectName() == "subtitleBoxHandle_1_1")
        assert handle.isVisible()
        start = handle.mapToScene(handle.boundingRect().center()).toPoint()
        target = start + QPoint(40, 30)
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(window, target)
        draft = overlay.property("lastCommit")
        assert (draft.toVariant() if hasattr(draft, "toVariant") else draft) is None
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, target)
        value = overlay.property("lastCommit")
        assert (value.toVariant() if hasattr(value, "toVariant") else value) == {
            "x_percent": 25, "y_percent": 20, "width_percent": 40, "height_percent": 40}
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()
