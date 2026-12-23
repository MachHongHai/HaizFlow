.pragma library

function treatment(mode) {
    return mode === "patch" ? qsTr("Vá nền")
        : mode === "keep" ? qsTr("Giữ nguyên") : qsTr("Làm mờ");
}

function title(mode, name, automatic) {
    return qsTr("%1 · %2").arg(treatment(mode)).arg(automatic ? qsTr("Tự động") : name);
}
