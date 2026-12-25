pragma ComponentBehavior: Bound

import QtQuick

Loader {
    id: root

    required property var catalog
    required property bool startupPage
    required property bool canOpen
    signal directoryRequested
    readonly property TikTokShopDialog dialog: status === Loader.Ready ? item as TikTokShopDialog : null
    readonly property bool dialogVisible: dialog !== null && dialog.visible
    property bool opportunityUsed: false

    active: false
    asynchronous: true
    onStartupPageChanged: {
        if (!root.startupPage)
            root.opportunityUsed = true;
    }

    function offer() {
        if (root.opportunityUsed || !root.catalog || root.catalog.products.length === 0)
            return;
        root.opportunityUsed = true;
        root.active = root.startupPage && root.canOpen;
    }

    Connections {
        target: root.catalog
        function onProductsChanged() { root.offer(); }
    }

    Timer {
        id: openDirectoryTimer
        interval: 0
        onTriggered: root.directoryRequested()
    }

    sourceComponent: TikTokShopDialog {
        id: shopOffer
        catalog: root.catalog
        onClosed: {
            if (shopOffer.openDirectoryOnClose)
                openDirectoryTimer.start();
            root.active = false;
        }
    }
    onLoaded: {
        if (root.dialog === null)
            return;
        if (root.startupPage && root.canOpen)
            root.dialog.open();
        else
            root.active = false;
    }
}
