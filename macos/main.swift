import AppKit
import WebKit

@MainActor
private final class RobotOps: NSObject, NSApplicationDelegate, WKNavigationDelegate,
  WKDownloadDelegate, WKUIDelegate, NSToolbarDelegate, NSToolbarItemValidation, NSMenuItemValidation
{
  private var window: NSWindow!
  private let releaseAlerts = ReleaseAlerts()
  private var web: WKWebView!
  private let progress = NSProgressIndicator()
  private let status = NSTextField(wrappingLabelWithString: "")
  private lazy var stack = NSStackView(views: [progress, status])
  private var navigation: WKNavigation?
  private var backend: Process?
  private var lifetime: Pipe?
  private var endpoint: URL?
  private var locationObservation: NSKeyValueObservation?
  private lazy var retry = NSButton(title: "Try Again", target: self, action: #selector(start))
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
    web.uiDelegate = self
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
    start()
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
  // History can span backend restarts. Never revisit an expired session.
  private func inSession(_ url: URL) -> Bool {
    guard let endpoint, !web.isHidden, backend?.isRunning == true else { return false }
    return url.scheme == "http" && url.host == "127.0.0.1" && url.port == endpoint.port
      && url.user == nil && url.password == nil
      && url.path == endpoint.appendingPathComponent("workspace").path
  }
  func webView(
    _ view: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
    initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void
  ) {
    guard view === web, frame.isMainFrame, let url = view.url, inSession(url) else {
      completionHandler(nil)
      return
    }
    let picker = NSOpenPanel()
    picker.canChooseDirectories = false
    picker.allowsMultipleSelection = parameters.allowsMultipleSelection
    picker.beginSheetModal(for: window) { response in
      completionHandler(response == .OK && view.url == url ? picker.urls : nil)
    }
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
      return historyItem(back: true) != nil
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
    }
  }
  @objc private func forward() {
    if let item = historyItem(back: false) { navigation = web.go(to: item) }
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

  @objc private func start() {
    stop()
    attempts = 0
    retry.isHidden = true
    web.isHidden = true
    stack.isHidden = false
    progress.startAnimation(nil)
    status.stringValue = "Opening RobotOps…"
    let resources = Runtime.resources
    let process = Process()
    process.executableURL = Runtime.python
    process.currentDirectoryURL = resources
    process.arguments = ["-I", "-B", "-u", "-m", "robotops.desktop", "workspace"]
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
        self.navigation = self.web.load(URLRequest(url: url.appendingPathComponent("workspace")))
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
    if !smoke { releaseAlerts.use(endpoint) }
    if smoke && attempts == 0 { checkViewer() }
  }

  private func checkViewer() {
    attempts += 1
    let check: String
    switch smokeStep {
    case 0, 2:
      check = "!!document.querySelector('.ws-item[href*=puck]')"
    case 1, 3:
      check = """
        (()=>{ if(!e || !document.getElementById('photos').dataset.frame)return false;
        return !!gl && gl.getContext().getError()===0 && photos.length>0 && photos.every(p=>p.im.naturalWidth>0)
            && n > 0 })()
        """
    case 4: check = "!!document.querySelector('.ws-tabs a[href$=\"#models\"]')"
    case 5: check = "!!document.querySelector('#modelSettings [data-model=depth]')"
    default: check = "!!document.querySelector('#commandDocs [data-command=workspace]')"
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
          self.web.evaluateJavaScript("document.querySelector('.ws-side a[href=\"#settings\"]').click()")
        case 4:
          self.web.evaluateJavaScript("document.querySelector('.ws-tabs a[href$=\"#models\"]').click()")
        case 5:
          self.web.evaluateJavaScript("document.querySelector('.ws-tabs a[href$=\"#docs\"]').click()")
        default:
          print("PASS", "workspace", self.endpoint!.absoluteString)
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
  func applicationWillTerminate(_ notification: Notification) {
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
