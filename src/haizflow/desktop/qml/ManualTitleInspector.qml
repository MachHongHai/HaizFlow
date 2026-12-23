pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."
import "EditorTimecode.js" as EditorTimecode

ColumnLayout {
    id: root
    property var controller: AppController
    property var request: null
    property var owner: ({})
    property bool editable: true
    property string clipId: ""
    property string errorMessage: ""
    property string titleColor: "#20150A"
    property string backgroundColor: "#EBC084"
    property string alignment: "center"
    property string preset: "badge"
    property bool advanced: false
    property bool ready: false
    property bool portrait: false
    property bool externalSave: false
    property string draftArtwork: ""
    readonly property int inMs: EditorTimecode.parse(fromTime.text, owner.durationMs || 0)
    readonly property int outMs: EditorTimecode.parse(toTime.text, owner.durationMs || 0)
    readonly property bool validText: message.text.trim().length > 0 && message.length <= 160
    readonly property bool canSave: editable && !!owner.videoId && validText && inMs >= 0 && outMs - inMs >= 80
    readonly property var openingTemplates: owner.introTemplates || []
    readonly property var basicPresets: [
        {key: "badge", label: qsTr("Phần …"), background: "#EBC084", foreground: "#20150A", radius: 6, x: 50, y: 14, opacity: 100},
        {key: "cinema", label: qsTr("Giới thiệu"), background: "#131B28", foreground: "#FFFFFF", radius: 2, x: 50, y: 42, opacity: 94},
        {key: "lower_third", label: qsTr("Tên nhân vật"), background: "#18202C", foreground: "#FFFFFF", radius: 2, x: 28, y: 78, opacity: 94},
        {key: "corner", label: qsTr("Nhãn góc"), background: "#15171B", foreground: "#FFFFFF", radius: 4, x: 77, y: 12, opacity: 80},
        {key: "ribbon", label: qsTr("Dải màu"), background: "#2A5364", foreground: "#FFFFFF", radius: 1, x: 50, y: 14, opacity: 100},
        {key: "plain", label: qsTr("Chữ trần"), background: "transparent", foreground: "#FFFFFF", radius: 0, x: 50, y: 14, opacity: 0}
    ]
    readonly property var currentPreset: openingTemplates.concat(basicPresets).find(option => option.key === preset)
        || basicPresets[basicPresets.length - 1]
    readonly property var draftStyle: ({
        text: message.text, size: size.value, color: titleColor, bold: bold.checked, preset,
        alignment, background_color: backgroundColor, background_opacity: backgroundOpacity.value
    })

    signal saved(string id, int startMs)
    signal dismissed()
    signal deleteRequested(string id)

    objectName: "manualTitleInspector"
    spacing: Theme.space8

    function loadRequest() {
        if (!request)
            return;
        const data = controller.manualTitleSettings(request.clipId);
        owner = ({});
        draftArtwork = "";
        if (!data.videoId || data.sourceKey !== request.sourceKey)
            return;
        owner = data;
        clipId = request.clipId;
        preset = clipId ? (data.preset || "plain") : (openingTemplates[0] || {}).key || "badge";
        message.text = clipId ? (data.text || "") : (currentPreset.example || qsTr("Phần 1"));
        fromTime.text = EditorTimecode.label(clipId ? data.start_ms : request.startMs);
        toTime.text = EditorTimecode.label(clipId ? data.end_ms : Math.min(request.endMs, data.durationMs));
        size.value = data.size || currentPreset.size || 56;
        xPercent.value = Math.round(data.x ?? currentPreset.x);
        yPercent.value = Math.round(data.y ?? currentPreset.y);
        titleColor = clipId ? (data.color || "#FFFFFF") : currentPreset.foreground;
        backgroundColor = data.background_color || (currentPreset.opacity ? currentPreset.background : "#000000");
        backgroundOpacity.value = data.background_opacity ?? currentPreset.opacity;
        alignment = data.alignment ?? "center";
        bold.checked = data.bold === undefined || data.bold;
        errorMessage = "";
        advanced = false;
        gallery.showBasic = !!clipId && !openingTemplates.some(option => option.key === preset);
        draftTimer.restart();
        if (!clipId) {
            message.forceActiveFocus();
            message.selectAll();
        }
    }

    Component.onCompleted: { ready = true; loadRequest(); }
    onRequestChanged: { if (ready) loadRequest(); }
    onDraftStyleChanged: if (ready && owner.videoId) draftTimer.restart()
    onPortraitChanged: if (ready && owner.videoId) draftTimer.restart()

    Timer {
        id: draftTimer
        interval: 90
        onTriggered: {
            root.draftArtwork = root.owner.videoId && root.validText && typeof root.controller.manualTitlePreview === "function"
                ? root.controller.manualTitlePreview(Object.assign({portrait: root.portrait}, root.draftStyle)) : "";
        }
    }

    function choosePreset(option) {
        const priorExample = currentPreset.example || qsTr("Phần 1");
        if (!root.clipId && (!message.text.trim() || message.text === priorExample))
            message.text = option.example || qsTr("Phần 1");
        root.preset = option.key;
        root.titleColor = option.foreground;
        root.backgroundColor = option.opacity ? option.background : "#000000";
        backgroundOpacity.value = option.opacity;
        if (option.size !== undefined) {
            root.alignment = option.alignment || "center";
            size.value = option.size;
            bold.checked = option.bold ?? true;
        }
        if (!root.clipId) {
            xPercent.value = option.x;
            yPercent.value = option.y;
        }
    }

    function save() {
        if (!canSave)
            return;
        const id = controller.saveManualTitle(owner.videoId, owner.sourceKey, clipId,
            Object.assign({start_ms: inMs, end_ms: outMs, x: xPercent.value, y: yPercent.value}, draftStyle));
        if (id)
            root.saved(id, inMs);
        else
            errorMessage = qsTr("Không lưu được chữ. Kiểm tra video và số lớp chữ.");
    }

    RowLayout {
        Layout.fillWidth: true
        AppIcon {
            glyph: IconCatalog.glyph("text")
            iconColor: Theme.textMuted
            iconSize: Theme.icon
        }
        Text {
            Layout.fillWidth: true
            text: root.clipId ? qsTr("Chỉnh chữ") : qsTr("Thêm chữ")
            elide: Text.ElideRight
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.section
            font.weight: Font.DemiBold
        }
        StudioIconButton {
            visible: root.clipId.length > 0
            enabled: root.editable
            iconName: "delete"
            tone: "danger"
            toolTipText: qsTr("Xóa chữ")
            showToolTip: true
            onClicked: root.deleteRequested(root.clipId)
        }
        StudioIconButton {
            iconName: "close"
            toolTipText: qsTr("Đóng phần chỉnh chữ")
            showToolTip: true
            onClicked: root.dismissed()
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 94
        radius: Theme.radiusSmall
        gradient: Gradient {
            GradientStop { position: 0; color: Theme.titlePreviewTop }
            GradientStop { position: 1; color: Theme.titlePreviewBottom }
        }
        border.width: 1
        border.color: Theme.divider
        clip: true
        Image {
            objectName: "manualTitleDraftArtwork"
            anchors.fill: parent
            anchors.margins: Theme.space12
            source: root.draftArtwork
            sourceSize: Qt.size(640, 320)
            fillMode: Image.PreserveAspectFit
            Accessible.ignored: true
        }
        Text {
            anchors.centerIn: parent
            width: parent.width - Theme.space24
            visible: !root.draftArtwork
            text: message.text.trim() || qsTr("Phần 1")
            textFormat: Text.PlainText
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.title
            font.bold: true
            color: Theme.text
        }
    }
    AppTextArea {
        id: message
        objectName: "manualTitleText"
        Layout.fillWidth: true
        Layout.preferredHeight: 58
        enabled: root.editable
        placeholderText: qsTr("Ví dụ: Phần 2")
        accessibleName: qsTr("Nội dung chữ")
    }
    ManualTitleGallery {
        id: gallery
        Layout.fillWidth: true
        enabled: root.editable
        opening: root.openingTemplates
        basic: root.basicPresets
        currentPreset: root.preset
        onChosen: preset => root.choosePreset(preset)
    }
    StudioButton {
        Layout.fillWidth: true
        variant: "ghost"
        flat: true
        iconName: root.advanced ? "chevronUp" : "chevronDown"
        leadingIconWithText: true
        text: qsTr("Thời gian, vị trí và kiểu chữ")
        onClicked: root.advanced = !root.advanced
    }
    GridLayout {
        visible: root.advanced
        enabled: root.editable
        columns: 2
        Layout.fillWidth: true
        columnSpacing: Theme.space8
        rowSpacing: Theme.space4
        FormSection {
            title: qsTr("Bắt đầu")
            Layout.fillWidth: true
            AppTextField { id: fromTime; Layout.fillWidth: true; maximumLength: 14; accessibleName: qsTr("Thời điểm bắt đầu") }
        }
        FormSection {
            title: qsTr("Kết thúc")
            Layout.fillWidth: true
            AppTextField { id: toTime; Layout.fillWidth: true; maximumLength: 14; accessibleName: qsTr("Thời điểm kết thúc") }
        }
        InspectorValueField {
            id: xPercent
            label: qsTr("Ngang (%)")
            Layout.fillWidth: true
            from: 5; to: 95
        }
        InspectorValueField {
            id: yPercent
            label: qsTr("Dọc (%)")
            Layout.fillWidth: true
            from: 5; to: 95
        }
        InspectorValueField {
            id: size
            label: qsTr("Cỡ chữ")
            Layout.fillWidth: true
            from: 16; to: 160
        }
        StudioCheckBox { id: bold; Layout.alignment: Qt.AlignBottom; text: qsTr("Đậm") }
        TextColorStrip {
            Layout.columnSpan: 2
            Layout.fillWidth: true
            label: qsTr("Màu chữ")
            selectedColor: root.titleColor
            onColorSelected: value => { root.titleColor = value; }
        }
        TextColorStrip {
            Layout.columnSpan: 2
            Layout.fillWidth: true
            label: qsTr("Màu nền")
            selectedColor: root.backgroundColor
            onColorSelected: value => {
                root.backgroundColor = value;
                if (!backgroundOpacity.value)
                    backgroundOpacity.value = 90;
            }
        }
        InspectorValueField {
            id: backgroundOpacity
            Layout.fillWidth: true
            label: qsTr("Độ đậm nền (%)")
            from: 0; to: 100
            stepSize: 5
        }
        FormSection {
            title: qsTr("Căn chữ")
            Layout.fillWidth: true
            AppComboBox {
                id: alignmentControl
                Layout.fillWidth: true
                model: [{text: qsTr("Trái"), value: "left"}, {text: qsTr("Giữa"), value: "center"},
                    {text: qsTr("Phải"), value: "right"}]
                textRole: "text"
                valueRole: "value"
                currentIndex: root.alignment === "left" ? 0 : root.alignment === "right" ? 2 : 1
                onActivated: index => root.alignment = model[index].value
            }
        }
    }
    Text {
        Layout.fillWidth: true
        visible: text.length > 0
        text: root.errorMessage || (message.length > 160 ? qsTr("Nội dung tối đa 160 ký tự.")
            : root.advanced && (root.inMs < 0 || root.outMs - root.inMs < 80) ? qsTr("Kiểm tra lại thời gian xuất hiện của chữ.") : "")
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.label
        wrapMode: Text.WordWrap
    }
    StudioButton {
        id: saveButton
        visible: !root.externalSave
        Layout.alignment: Qt.AlignRight
        objectName: "saveManualTitleButton"
        iconName: root.clipId ? "success" : "add"
        leadingIconWithText: true
        text: root.clipId ? qsTr("Lưu") : qsTr("Thêm vào timeline")
        variant: "primary"
        enabled: root.canSave
        onClicked: root.save()
    }
}
