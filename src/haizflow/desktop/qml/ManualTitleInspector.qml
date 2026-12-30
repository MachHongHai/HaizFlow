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
    property string entrance: "none"
    property string exit: "none"
    property int entranceMs: 600
    property int exitMs: 600
    property bool previewEnding: false
    property real entrancePreviewProgress: 1
    property bool advanced: false
    property bool ready: false
    property bool portrait: false
    property bool externalSave: false
    property bool loading: false
    property var applied: ({})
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
    readonly property var effectMotion: (owner.titleEffectMotion || ({}))[previewEnding ? exit : entrance] || ({})
    readonly property var artworkStyle: ({
        text: message.text, size: size.value, color: titleColor, bold: bold.checked, preset,
        alignment, background_color: backgroundColor, background_opacity: backgroundOpacity.value
    })
    readonly property var draftStyle: Object.assign({entrance, entrance_ms: entranceMs, exit, exit_ms: exitMs}, artworkStyle)
    readonly property var draft: Object.assign(
        {start_ms: inMs, end_ms: outMs, x: xPercent.value, y: yPercent.value}, draftStyle)

    signal saved(string id, int startMs)
    signal dismissed()
    signal deleteRequested(string id)

    objectName: "manualTitleInspector"
    spacing: Theme.space8

    function loadRequest() {
        applyTimer.stop();
        loading = true;
        owner = ({});
        clipId = "";
        if (!request) {
            loading = false;
            return;
        }
        const data = controller.manualTitleSettings(request.clipId);
        draftArtwork = "";
        stopEntrancePreview();
        if (!data.videoId || data.sourceKey !== request.sourceKey) {
            loading = false;
            return;
        }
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
        entrance = data.entrance || "none";
        entranceMs = data.entrance_ms ?? 600;
        exit = data.exit || "none";
        exitMs = data.exit_ms ?? 600;
        layerEffects.expanded = false;
        bold.checked = data.bold === undefined || data.bold;
        errorMessage = "";
        advanced = false;
        gallery.focusPresetGroup();
        draftTimer.restart();
        if (!clipId) {
            message.forceActiveFocus();
            message.selectAll();
        }
        applied = draft;
        loading = false;
    }

    Component.onCompleted: { ready = true; loadRequest(); }
    onRequestChanged: {
        if (ready) {
            applyEdits();
            loadRequest();
        }
    }
    onDraftChanged: scheduleApply()
    onArtworkStyleChanged: if (ready && owner.videoId) draftTimer.restart()
    onPortraitChanged: if (ready && owner.videoId) draftTimer.restart()
    onVisibleChanged: if (ready && !visible) { applyEdits(); stopEntrancePreview(); }

    function scheduleApply() {
        if (!ready || loading || !clipId)
            return;
        // Coalesce one preset change and consecutive keystrokes.
        const optionsChanged = Object.keys(draft).some(key => key !== "text" && draft[key] !== applied[key]);
        applyTimer.interval = !optionsChanged && draft.text !== applied.text ? 280 : 0;
        applyTimer.restart();
    }

    function applyEdits(commitTiming) {
        applyTimer.stop();
        if (!ready || loading || !clipId || !editable || !owner.videoId)
            return;
        const patch = {};
        for (const key of Object.keys(draft)) {
            if (draft[key] !== applied[key])
                patch[key] = draft[key];
        }
        if (!validText)
            delete patch.text;
        if ((!commitTiming && (fromTime.activeFocus || toTime.activeFocus))
                || inMs < 0 || outMs - inMs < 80) {
            delete patch.start_ms;
            delete patch.end_ms;
        }
        if (!Object.keys(patch).length)
            return;
        if (controller.updateManualTitle(owner.videoId, owner.sourceKey, clipId, patch)) {
            applied = Object.assign({}, applied, patch);
            errorMessage = "";
        } else {
            errorMessage = qsTr("Không lưu được chữ. Kiểm tra video và số lớp chữ.");
        }
    }

    Timer { id: applyTimer; onTriggered: root.applyEdits() }

    function stopEntrancePreview() {
        entranceAnimation.stop();
        previewReset.stop();
        previewEnding = false;
        entrancePreviewProgress = 1;
    }

    function playEntrancePreview(ending) {
        stopEntrancePreview();
        if (visible && (ending ? exit : entrance) !== "none" && validText) {
            previewEnding = ending;
            entranceAnimation.restart();
        }
    }

    NumberAnimation {
        id: entranceAnimation
        target: root
        property: "entrancePreviewProgress"
        from: root.previewEnding ? 1 : 0
        to: root.previewEnding ? 0 : 1
        duration: {
            const span = Math.max(1, root.outMs - root.inMs);
            const first = root.entrance !== "none" ? root.entranceMs : 0;
            const last = root.exit !== "none" ? root.exitMs : 0;
            if (first && last && first + last > span) {
                const split = Math.max(1, Math.floor(span * first / (first + last)));
                return root.previewEnding ? Math.max(1, span - split) : split;
            }
            return Math.min(root.previewEnding ? last : first, span);
        }
        onFinished: if (root.previewEnding) previewReset.restart()
    }
    Timer { id: previewReset; interval: 220; onTriggered: root.stopEntrancePreview() }

    Timer {
        id: draftTimer
        interval: 90
        onTriggered: {
            root.draftArtwork = root.owner.videoId && root.validText && typeof root.controller.manualTitlePreview === "function"
                ? root.controller.manualTitlePreview(Object.assign({portrait: root.portrait}, root.artworkStyle)) : "";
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
        if (!canSave || clipId)
            return;
        const id = controller.saveManualTitle(owner.videoId, owner.sourceKey, clipId,
            draft);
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
            onClicked: { root.applyEdits(); root.dismissed(); }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: root.currentPreset.group === "tall" ? 142 : 94
        radius: Theme.radiusSmall
        gradient: Gradient {
            GradientStop { position: 0; color: Theme.titlePreviewTop }
            GradientStop { position: 1; color: Theme.titlePreviewBottom }
        }
        border.width: 1
        border.color: Theme.divider
        clip: true
        Item {
            objectName: "manualTitleEffectPreview"
            anchors.centerIn: parent
            width: parent.width
            height: parent.height
            readonly property real p: root.entrancePreviewProgress
            readonly property real remaining: (1 - p) ** 2
            readonly property real direction: root.previewEnding ? -1 : 1
            anchors.horizontalCenterOffset: Number(root.effectMotion.dx || 0) * remaining * width / 100 * direction
            anchors.verticalCenterOffset: Number(root.effectMotion.dy || 0) * remaining * height / 100 * direction
            opacity: p * p * (3 - 2 * p)
            scale: 1 + Number(root.effectMotion.zoom || 0) * remaining
                + Number(root.effectMotion.overshoot || 0) * 4 * p * (1 - p)
            rotation: Number(root.effectMotion.angle || 0) * remaining * direction
            Image {
                objectName: "manualTitleDraftArtwork"
                anchors.fill: parent
                anchors.margins: Theme.space12
                source: root.draftArtwork
                sourceSize: Qt.size(640, 420)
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
    }
    AppTextArea {
        id: message
        objectName: "manualTitleText"
        Layout.fillWidth: true
        Layout.preferredHeight: 58
        enabled: root.editable
        placeholderText: qsTr("Ví dụ: Phần 2")
        accessibleName: qsTr("Nội dung chữ")
        onActiveFocusChanged: if (!activeFocus && root.ready) root.applyEdits()
    }
    ManualLayerEffects {
        id: layerEffects
        Layout.fillWidth: true
        enabled: root.editable
        draftPreview: true
        previewEnabled: root.validText
        entrance: root.entrance
        exit: root.exit
        entranceMs: root.entranceMs
        exitMs: root.exitMs
        onPreviewRequested: ending => root.playEntrancePreview(ending)
        onEdited: patch => {
            if (patch.entrance !== undefined) root.entrance = patch.entrance;
            if (patch.exit !== undefined) root.exit = patch.exit;
            if (patch.entrance_ms !== undefined) root.entranceMs = patch.entrance_ms;
            if (patch.exit_ms !== undefined) root.exitMs = patch.exit_ms;
            root.playEntrancePreview(patch.exit !== undefined || patch.exit_ms !== undefined);
        }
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
            AppTextField {
                id: fromTime
                Layout.fillWidth: true
                maximumLength: 14
                accessibleName: qsTr("Thời điểm bắt đầu")
                onEditingFinished: root.applyEdits(true)
            }
        }
        FormSection {
            title: qsTr("Kết thúc")
            Layout.fillWidth: true
            AppTextField {
                id: toTime
                Layout.fillWidth: true
                maximumLength: 14
                accessibleName: qsTr("Thời điểm kết thúc")
                onEditingFinished: root.applyEdits(true)
            }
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
        visible: !root.externalSave && !root.clipId
        Layout.alignment: Qt.AlignRight
        objectName: "saveManualTitleButton"
        iconName: "add"
        leadingIconWithText: true
        text: qsTr("Thêm vào timeline")
        variant: "primary"
        enabled: root.canSave
        onClicked: root.save()
    }
}
