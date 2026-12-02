import QtQuick
import qs.Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "frostmute.oh-my-launch"
  readonly property bool opened: panelLoader.item ? panelLoader.item.opened : false
  // Allows the Omarchy preview tool to exercise the panel without installing it.
  property bool previewOpen: false
  onPreviewOpenChanged: if (previewOpen) Qt.callLater(root.open)
  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing : false
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  function injectPanel() {
    if (!panelLoader.item) return
    panelLoader.item.bar = root.bar
    panelLoader.item.anchorItem = button
    panelLoader.item.hostWidget = root
  }
  function open() { if (panelLoader.item) panelLoader.item.open() }
  function close() { if (panelLoader.item) panelLoader.item.close() }
  function closeForPopoutSwitch() { if (panelLoader.item) panelLoader.item.closeForPopoutSwitch() }
  onBarChanged: injectPanel()

  Loader {
    id: panelLoader
    active: true
    visible: false
    source: Qt.resolvedUrl("Panel.qml")
    onLoaded: { root.injectPanel(); Qt.callLater(root.injectPanel) }
  }
  ShellIpc {
    target: "frostmute.oh-my-launch"
    function open(): void { root.open() }
    function close(): void { root.close() }
    function toggle(): void { root.opened ? root.close() : root.open() }
  }
  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󰀻"
    tooltipText: "Manage launcher entries"
    onPressed: root.opened ? root.close() : root.open()
  }
}
