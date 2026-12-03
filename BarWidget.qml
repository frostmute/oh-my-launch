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
  implicitWidth: root.vertical ? root.barSize : button.implicitWidth
  implicitHeight: root.vertical ? button.implicitHeight : root.barSize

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
    width: root.vertical ? root.barSize : implicitWidth
    height: root.vertical ? implicitHeight : root.barSize
    x: root.vertical ? 0 : (root.fixedEdge === "start" ? 0 : (root.fixedEdge === "end" ? root.width - width : (root.width - width) / 2))
    y: root.vertical ? (root.fixedEdge === "start" ? 0 : (root.fixedEdge === "end" ? root.height - height : (root.height - height) / 2)) : 0
    bar: root.bar
    text: "󰀻"
    tooltipText: "Customize native app launcher entries"
    onPressed: root.opened ? root.close() : root.open()
  }
}
