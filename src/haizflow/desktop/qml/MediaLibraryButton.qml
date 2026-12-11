pragma ComponentBehavior: Bound

import QtQuick
import "."

StudioButton {
    id: root
    property alias usage: picker.usage
    signal mediaChosen(string path)

    text: qsTr("Thư viện")
    variant: "secondary"
    onClicked: picker.pick()

    MediaLibraryPickerLoader {
        id: picker
        onMediaChosen: path => root.mediaChosen(path)
    }
}
