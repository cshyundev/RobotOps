import AppKit
import SwiftUI
import WebKit

private enum Mode: String {
  case library, open, workspace
}

@MainActor
private final class RobotOps: NSObject, NSApplicationDelegate, WKNavigationDelegate,
  WKDownloadDelegate, NSToolbarDelegate, NSToolbarItemValidation, NSMenuItemValidation
{
  private var window: NSWindow!
  private let operations = Operations()
  private let releaseAlerts = ReleaseAlerts()
  private var panel: NSWindow?
  @objc private func showViewer() {
    window.makeKeyAndOrderFront(nil)
  }
  @objc private func showOperations() {
    if panel == nil {
      let root = Workspace(ops: operations, viewer: { [weak self] in self?.showViewer() })
      let w = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: 1140, height: 790),
        styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered,
        defer: false)
      w.identifier = NSUserInterfaceItemIdentifier("Operations")
      w.title = "RobotOps — Operations"
      w.isReleasedWhenClosed = false
      w.contentView = NSHostingView(rootView: root)
      w.minSize = NSSize(width: 935, height: 710)
      w.center()
      w.setFrameAutosaveName("RobotOpsOperations")
      panel = w
    }
    panel?.makeKeyAndOrderFront(nil)
  }

  private var web: WKWebView!
  private let progress = NSProgressIndicator()
  private let status = NSTextField(wrappingLabelWithString: "")
  private lazy var stack = NSStackView(views: [progress, status])
  private var navigation: WKNavigation?
  private var backend: Process?
  private var lifetime: Pipe?
  private var endpoint: URL?
  private var mode: Mode = .workspace
  private var returnRoute: (query: String?, fragment: String?)?
  private var locationObservation: NSKeyValueObservation?
  private lazy var retry = NSButton(title: "Return to Workspace", target: self, action: #selector(workspace))
  private let smoke = CommandLine.arguments.contains("--smoke-test")
  private var attempts = 0
  private var smokeStep = 0

  func applicationDidFinishLaunching(_ notification: Notification) {
    installMenu()
    window = NSWindow(
      contentRect: NSRect(x: 0, y: 0, width: 1320, height: 840),
      styleMask: [.titled, .closable, .resizable, .miniaturizable],
      backing: .buffered, defer: false)
    window.title = "RobotOps"
    window.minSize = NSSize(width: 720, height: 540)
    window.isReleasedWhenClosed = false
    window.center()
    if !smoke { window.setFrameAutosaveName("RobotOpsInspector") }
    let toolbar = NSToolbar(identifier: "Inspector")
    toolbar.delegate = self
    toolbar.displayMode = .iconAndLabel
    window.toolbar = toolbar
    window.toolbarStyle = .unified
    let parent = window.contentView!
    let config = WKWebViewConfiguration()
    config.websiteDataStore = .nonPersistent()
    web = WKWebView(frame: parent.bounds, configuration: config)
    web.autoresizingMask = [.width, .height]
    web.navigationDelegate = self
    web.underPageBackgroundColor = NSColor(calibratedWhite: 0.08, alpha: 1)
    parent.addSubview(web)
    locationObservation = web.observe(\.url) { [weak self] _, _ in
      DispatchQueue.main.async { self?.window.toolbar?.validateVisibleItems() }
    }
    stack.addArrangedSubview(retry)
    progress.style = .spinning
    progress.isDisplayedWhenStopped = false
    status.alignment = .center
    status.font = .systemFont(ofSize: 15, weight: .medium)
    status.maximumNumberOfLines = 8
    stack.orientation = .vertical
    stack.spacing = 14
    stack.translatesAutoresizingMaskIntoConstraints = false
    parent.addSubview(stack)
    NSLayoutConstraint.activate([
      stack.centerXAnchor.constraint(equalTo: parent.centerXAnchor),
      stack.centerYAnchor.constraint(equalTo: parent.centerYAnchor),
      status.widthAnchor.constraint(equalToConstant: 500),
    ])
    window.makeKeyAndOrderFront(nil)
    NSApp.activate(ignoringOtherApps: true)
    start(.workspace)
  }

  private func installMenu() {
    let main = NSMenu()
    func submenu(_ name: String) -> NSMenu {
      let menu = NSMenu(title: name)
      main.addItem(withTitle: name, action: nil, keyEquivalent: "").submenu = menu
      return menu
    }
    let app = submenu("RobotOps")
    app.addItem(
      withTitle: "About RobotOps",
      action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
    if !smoke { releaseAlerts.install(in: app) }
    app.addItem(.separator())
    app.addItem(
      withTitle: "Hide RobotOps", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
    app.addItem(
      withTitle: "Quit RobotOps", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"
    )
    let file = submenu("File")
    file.addItem(withTitle: "Show Viewer", action: #selector(showViewer), keyEquivalent: "1")
      .target = self
    file.addItem(
      withTitle: "Show Operations", action: #selector(showOperations), keyEquivalent: "2"
    ).target = self
    file.addItem(.separator())
    file.addItem(
      withTitle: "Preview Recording or Folder…", action: #selector(pick), keyEquivalent: "o"
    ).target = self
    file.addItem(withTitle: "Show Workspace", action: #selector(workspace), keyEquivalent: "3")
      .target = self
    file.addItem(withTitle: "Browse Recordings", action: #selector(library), keyEquivalent: "l").target =
      self
    file.addItem(
      withTitle: "Open in Browser", action: #selector(openBrowser), keyEquivalent: "b"
    ).target = self
    let navigate = submenu("Navigate")
    navigate.addItem(withTitle: "Back", action: #selector(back), keyEquivalent: "[").target = self
    navigate.addItem(withTitle: "Forward", action: #selector(forward), keyEquivalent: "]").target = self
    file.addItem(.separator())
    file.addItem(
      withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
    let edit = submenu("Edit")
    for (name, key) in [
      ("Undo", "z"), ("Cut", "x"), ("Copy", "c"), ("Paste", "v"), ("Select All", "a"),
    ] {
      let selector = name == "Select All" ? "selectAll:" : name.lowercased() + ":"
      edit.addItem(withTitle: name, action: NSSelectorFromString(selector), keyEquivalent: key)
    }
    NSApp.mainMenu = main
  }

  private let tools: [(String, String, Selector)] = [
    ("Back", "chevron.left", #selector(back)),
    ("Forward", "chevron.right", #selector(forward)),
    ("Open in Browser", "safari", #selector(openBrowser)),
  ]
  func toolbarDefaultItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] {
    [.init("Back"), .init("Forward"), .flexibleSpace, .init("Open in Browser")]
  }
  func toolbarAllowedItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] {
    toolbarDefaultItemIdentifiers(toolbar)
  }
  func toolbar(
    _ toolbar: NSToolbar, itemForItemIdentifier id: NSToolbarItem.Identifier,
    willBeInsertedIntoToolbar flag: Bool
  ) -> NSToolbarItem? {
    guard let (name, symbol, action) = tools.first(where: { $0.0 == id.rawValue }) else {
      return nil
    }
    let item = NSToolbarItem(itemIdentifier: id)
    item.label = name
    item.toolTip = name
    item.isNavigational = action == #selector(back) || action == #selector(forward)
    item.image = NSImage(systemSymbolName: symbol, accessibilityDescription: name)
    item.target = self
    item.action = action
    return item
  }
  @objc private func pick() {
    let panel = NSOpenPanel()
    panel.canChooseFiles = true
    panel.canChooseDirectories = true
    panel.message =
      "Preview a recording or dataset folder without registering it. This ends the current browser session."
    panel.beginSheetModal(for: window) { [weak self] result in
      if result == .OK, let url = panel.url { self?.start(.open, url) }
    }
  }
  // History can span backend restarts. Never revisit an expired session.
  private func inSession(_ url: URL) -> Bool {
    guard let endpoint, !web.isHidden, backend?.isRunning == true else { return false }
    return url.scheme == "http" && url.host == "127.0.0.1" && url.port == endpoint.port
      && url.user == nil && url.password == nil
      && [endpoint.path, endpoint.appendingPathComponent("workspace").path].contains(url.path)
  }
  private var browserURL: URL? {
    guard let current = web.url, inSession(current) else { return nil }
    return current
  }
  private func historyItem(back: Bool) -> WKBackForwardListItem? {
    let list = web.backForwardList
    guard let item = back ? list.backItem : list.forwardItem, inSession(item.url) else { return nil }
    return item
  }
  private func available(_ action: Selector?) -> Bool {
    switch action {
    case #selector(back):
      return historyItem(back: true) != nil || (mode != .workspace && browserURL != nil)
    case #selector(forward): return historyItem(back: false) != nil
    case #selector(openBrowser): return browserURL != nil
    default: return true
    }
  }
  func validateToolbarItem(_ item: NSToolbarItem) -> Bool { available(item.action) }
  func validateMenuItem(_ item: NSMenuItem) -> Bool { available(item.action) }
  @objc private func back() {
    if let item = historyItem(back: true) {
      navigation = web.go(to: item)
    } else if mode != .workspace { workspace() }
  }
  @objc private func forward() {
    if let item = historyItem(back: false) { navigation = web.go(to: item) }
  }
  @objc private func workspace() {
    showViewer()
    guard let endpoint, mode != .open, let url = browserURL else {
      start(.workspace)
      return
    }
    if url.path == endpoint.path {
      if historyItem(back: true)?.url.path == endpoint.appendingPathComponent("workspace").path {
        back()
      } else {
        navigation = web.load(URLRequest(url: endpoint.appendingPathComponent("workspace")))
      }
    }
  }
  @objc private func library() {
    showViewer()
    if let endpoint, mode != .open, let url = browserURL {
      if url.path != endpoint.path { navigation = web.load(URLRequest(url: endpoint)) }
    } else {
      start(.library)
    }
  }

  @objc private func openBrowser() {
    guard let url = browserURL, NSWorkspace.shared.open(url) else {
      NSSound.beep()
      return
    }
  }

  private func stop() {
    let process = backend
    backend = nil
    releaseAlerts.use(nil)
    endpoint = nil
    navigation = nil
    web.stopLoading()
    try? lifetime?.fileHandleForWriting.close()
    lifetime = nil
    if let process, process.isRunning { process.terminate() }
  }

  private func start(_ next: Mode, _ file: URL? = nil) {
    if next == .open, let current = browserURL,
      current.path == endpoint?.appendingPathComponent("workspace").path,
      let parts = URLComponents(url: current, resolvingAgainstBaseURL: false) {
      returnRoute = (parts.percentEncodedQuery, parts.percentEncodedFragment)
    }
    stop()
    mode = next
    attempts = 0
    retry.isHidden = true
    window.title = file?.lastPathComponent ?? "RobotOps"
    web.isHidden = true
    stack.isHidden = false
    progress.startAnimation(nil)
    status.stringValue = "Opening RobotOps…"
    let resources = Runtime.resources
    let process = Process()
    process.executableURL = Runtime.python
    process.currentDirectoryURL = resources
    process.arguments =
      ["-I", "-B", "-u", "-m", "robotops.desktop", next.rawValue] + (file.map { [$0.path] } ?? [])
    process.environment = Runtime.environment
    let input = Pipe()
    let output = Pipe()
    process.standardInput = input
    process.standardOutput = output
    process.standardError = smoke ? FileHandle.standardError : FileHandle.nullDevice
    backend = process
    lifetime = input
    do { try process.run() } catch {
      fail(error.localizedDescription)
      return
    }
    DispatchQueue.global(qos: .userInitiated).async { [weak self] in
      let reader = output.fileHandleForReading
      var bytes = Data()
      while !bytes.contains(10) && bytes.count < 2048 {
        let chunk = reader.availableData
        if chunk.isEmpty { break }
        bytes.append(chunk)
      }
      let line = String(decoding: bytes.prefix(while: { $0 != 10 }), as: UTF8.self)
      DispatchQueue.main.async { [weak self] in
        guard let self, self.backend === process else { return }
        guard let url = URL(string: line), url.scheme == "http", url.host == "127.0.0.1",
          url.port != nil,
          url.path.range(of: "^/s/[0-9a-f]{64}/?$", options: .regularExpression) != nil,
          url.user == nil, url.password == nil, url.fragment == nil, url.query == nil
        else {
          self.fail(
            line.hasPrefix("ERROR ")
              ? String(line.dropFirst(6)) : "The local viewer could not start.")
          return
        }
        self.endpoint = url
        var target = url
        if next == .workspace {
          target = url.appendingPathComponent("workspace")
          if let route = self.returnRoute,
            var parts = URLComponents(url: target, resolvingAgainstBaseURL: false) {
            parts.percentEncodedQuery = route.query
            parts.percentEncodedFragment = route.fragment
            target = parts.url ?? target
          }
        }
        self.navigation = self.web.load(URLRequest(url: target))
      }
      process.waitUntilExit()
      DispatchQueue.main.async { [weak self] in
        guard let self, self.backend === process else { return }
        self.fail("The local viewer stopped unexpectedly.")
      }
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 60) { [weak self] in
      guard let self, self.backend === process, self.web.isHidden else { return }
      self.fail("The local viewer timed out.")
    }
  }

  private func fail(_ message: String) {
    stop()
    progress.stopAnimation(nil)
    web.isHidden = true
    stack.isHidden = false
    status.stringValue = message
    retry.isHidden = false
    if smoke {
      fputs(message + "\n", stderr)
      exit(1)
    }
  }

  func webView(
    _ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
    withError error: Error
  ) {
    webView(view, didFail: navigation, withError: error)
  }

  func webView(_ view: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
    guard let navigation, navigation === self.navigation else { return }
    fail(error.localizedDescription)
  }

  func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) {
    guard view.url?.port == endpoint?.port, endpoint != nil else { return }
    stack.isHidden = true
    status.stringValue = ""
    progress.stopAnimation(nil)
    view.isHidden = false
    window.makeFirstResponder(view)
    window.toolbar?.validateVisibleItems()
    if mode != .open {
      mode = view.url?.path == endpoint?.path ? .library : .workspace
      if mode == .workspace { returnRoute = nil }
      if !smoke { releaseAlerts.use(mode == .workspace ? endpoint : nil) }
    }
    view.evaluateJavaScript("document.documentElement.lang") { [weak self] code, _ in
      if let code = code as? String { self?.operations.korean = code == "ko" }
    }
    if smoke && attempts == 0 { checkViewer() }
  }

  private func checkViewer() {
    attempts += 1
    let check: String
    switch smokeStep {
    case 0, 2:
      check = "!!document.querySelector('.ws-item[href*=puck]')"
    case 1, 3, 5:
      check = "!!document.querySelector('.ws-path a[href=\"#datasets\"]') && !!document.querySelector('#photos[data-frame]')"
    default:
      check = """
        (()=>{ if(!e || !document.getElementById('photos').dataset.frame)return false;
        return !!gl && gl.getContext().getError()===0 && photos.length>0 && photos.every(p=>p.im.naturalWidth>0)
            && n > 0 })()
        """
    }
    web.evaluateJavaScript(check) { [weak self] value, error in
      guard let self else { return }
      if value as? Bool == true, self.browserURL != nil {
        let step = self.smokeStep
        self.smokeStep += 1
        self.attempts = 1
        switch step {
        case 0:
          self.web.evaluateJavaScript("document.querySelector('.ws-item[href*=puck]').click()")
        case 1:
          guard self.available(#selector(self.back)) else { return self.fail("Missing Back") }
          self.back()
        case 2:
          guard self.available(#selector(self.forward)) else { return self.fail("Missing Forward") }
          self.forward()
        case 3:
          print("PASS", "workspace", self.endpoint!.absoluteString)
          if let path = ProcessInfo.processInfo.environment["ROBOTOPS_TEST_RECORDING"] {
            self.start(.open, URL(fileURLWithPath: path))
          } else { NSApp.terminate(nil) }
          return
        case 4:
          print("PASS", "open", self.endpoint!.absoluteString)
          self.back()
          return
        default:
          print("PASS", "return", self.endpoint!.absoluteString)
          NSApp.terminate(nil)
          return
        }
      } else if self.attempts > 100 {
        return self.fail(error?.localizedDescription ?? "Viewer smoke step \(self.smokeStep) failed")
      }
      DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { self.checkViewer() }
    }
  }

  func webView(
    _ view: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
  ) {
    guard let url = action.request.url, let endpoint else {
      decisionHandler(.cancel)
      return
    }
    if action.shouldPerformDownload
      && url.absoluteString.hasPrefix("blob:http://127.0.0.1:\(endpoint.port!)/")
    {
      decisionHandler(.download)
    } else if url.scheme == "http", url.host == "127.0.0.1", url.port == endpoint.port {
      decisionHandler(.allow)
    } else {
      decisionHandler(.cancel)
    }
  }

  func webView(
    _ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload
  ) {
    download.delegate = self
  }
  func download(
    _ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
    completionHandler: @escaping (URL?) -> Void
  ) {
    let panel = NSSavePanel()
    panel.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
    panel.beginSheetModal(for: window) { result in
      completionHandler(result == .OK ? panel.url : nil)
    }
  }
  func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
    if (error as NSError).code != NSURLErrorCancelled {
      NSAlert(error: error).beginSheetModal(for: window)
    }
  }

  func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
    fail("The display process stopped.")
  }
  func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
  func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
    if operations.history.contains(where: { $0.process.isRunning && !$0.interruptible }) {
      showOperations()
      operations.failure = operations.label(
        "Wait for running commands to finish.",
        "실행 중인 명령이 있습니다. 완료 후 종료하세요.")
      return .terminateCancel
    }
    return .terminateNow
  }
  func applicationWillTerminate(_ notification: Notification) {
    operations.cleanup()
    stop()
  }
}

MainActor.assumeIsolated {
  let app = NSApplication.shared
  let delegate = RobotOps()
  app.setActivationPolicy(.regular)
  app.delegate = delegate
  withExtendedLifetime(delegate) { app.run() }
}
