import AppKit
import SwiftUI

enum Runtime {
  static let resources = Bundle.main.resourceURL!
  static let python = resources.appendingPathComponent("runtime/bin/python3.12")
  static let environment: [String: String] = {
    var env = ProcessInfo.processInfo.environment.filter {
      !$0.key.hasPrefix("PYTHON") && !$0.key.hasPrefix("DYLD_")
    }
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONSAFEPATH"] = "1"
    let folder = Bundle.main.bundleURL.deletingLastPathComponent()
    let work = folder.deletingLastPathComponent().appendingPathComponent("work")
    if FileManager.default.fileExists(atPath: folder.appendingPathComponent("RobotOps.html").path),
      FileManager.default.fileExists(atPath: work.appendingPathComponent("state").path)
    {
      env["ROBOTOPS_HOME"] = env["ROBOTOPS_HOME"] ?? work.appendingPathComponent("state").path
      env["ROBOTOPS_REPORTS"] = env["ROBOTOPS_REPORTS"] ?? folder.path
    }
    return env
  }()
  static let cli = ["-I", "-B", "-u", "-m", "robotops.cli"]
  static var mcpConfig: String {
    let env = environment.filter {
      [
        "ROBOTOPS_HOME", "ROBOTOPS_ARTIFACTS", "ROBOTOPS_REPORTS", "ROBOTOPS_BENCH",
        "ROBOTOPS_WORKSPACE",
        "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE", "PYTHONSAFEPATH",
      ].contains($0.key)
    }
    let server: [String: Any] = ["command": python.path, "args": cli + ["mcp"], "env": env]
    let data = try! JSONSerialization.data(
      withJSONObject: ["mcpServers": ["robotops": server]],
      options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
    return String(decoding: data, as: UTF8.self)
  }
}

struct CommandSchema: Decodable {
  let version, state: String
  let commands: [Command]
}
struct Command: Decodable, Identifiable {
  var id: String { name }
  let name, group, description, help: String
  let fields: [Field]
  let required_groups: [Int]
  func arguments(_ values: [String: String]) -> [String]? {
    var args = [name]
    var groups = Set<Int>()
    for f in fields {
      let raw = (values[f.name] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
      if raw.isEmpty {
        if f.required { return nil }
        continue
      }
      if let group = f.exclusive, !groups.insert(group).inserted { return nil }
      if let option = f.option { args.append(option) }
      if f.flag || (f.allow_empty && raw == "*") { continue }
      let items =
        f.many
        ? raw.split(whereSeparator: { $0.isWhitespace || $0 == "," }).map(String.init) : [raw]
      guard !items.isEmpty,
        items.allSatisfy({
          !$0.contains("\0") && (!$0.hasPrefix("-") || Double($0) != nil)
            && (f.choices.isEmpty || f.choices.contains($0))
        })
      else { return nil }
      args += items
    }
    return groups.isSuperset(of: required_groups) ? args : nil
  }
}
struct Field: Decodable, Identifiable {
  var id: String { name }
  let name, hint: String
  let option: String?
  let required, flag, many, allow_empty: Bool
  let choices: [String]
  let exclusive: Int?
  let `default`: String
}
struct QueueItem: Decodable, Identifiable {
  let id, status: String
  let title, created, error: String?
  let step, total: Int?
}
struct Episode: Decodable, Identifiable { let id, title, family: String }
struct Inventory: Decodable {
  struct Model: Decodable, Identifiable {
    var id: String { task }
    let task, repo, tested: String
    let revision, path, error: String?
    let bytes: Int64?
  }
  let models: [Model]
  let missing: [String]
}

func preview(_ args: [String]) -> String {
  (["robotctl"] + args).map { word in
    word.range(of: "^[a-zA-Z0-9_./:=+-]+$", options: .regularExpression) != nil
      ? word : "'" + word.replacingOccurrences(of: "'", with: "'\\''") + "'"
  }.joined(separator: " ")
}

@MainActor final class Invocation: Identifiable {
  let id = UUID(), process = Process(), args: [String], dir: URL
  var code: Int32?
  var out: URL { dir.appendingPathComponent("stdout.txt") }
  var err: URL { dir.appendingPathComponent("stderr.txt") }
  var title: String { args.joined(separator: " ") }
  var text: String { (try? String(contentsOf: out, encoding: .utf8)) ?? "" }
  var ok: Bool { code == 0 }
  var interruptible: Bool {
    ["view", "watch", "wait", "audit", "selftest", "download", "index", "mcp"].contains(
      args.first ?? "")
  }
  var recipeFile: URL? {
    guard ["plan", "submit"].contains(args.first ?? ""), args.count > 1 else { return nil }
    let file = URL(fileURLWithPath: args[1])
    return file.deletingLastPathComponent().standardizedFileURL.path
      == dir.deletingLastPathComponent().standardizedFileURL.path ? file : nil
  }
  var tail: String {
    [out, err].map { url -> String in
      guard let file = try? FileHandle(forReadingFrom: url) else { return "" }
      defer { try? file.close() }
      let n = (try? file.seekToEnd()) ?? 0
      try? file.seek(toOffset: n > 32000 ? n - 32000 : 0)
      return (n > 32000 ? "… Earlier output omitted. Save the full output to see it.\n" : "")
        + String(decoding: file.readDataToEndOfFile(), as: UTF8.self)
    }.filter { !$0.isEmpty }.joined(separator: "\n")
  }
  init(_ args: [String], _ root: URL) {
    self.args = args
    dir = root.appendingPathComponent(id.uuidString)
  }
  func launch(cwd: URL) throws {
    try FileManager.default.createDirectory(
      at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    process.executableURL = Runtime.python
    process.arguments = Runtime.cli + args
    process.currentDirectoryURL = cwd
    process.environment = Runtime.environment.merging(["ROBOTOPS_UI": "1"]) { _, v in v }
    process.standardInput = FileHandle.nullDevice
    for target in [out, err] { try Data().write(to: target) }
    let stdout = try FileHandle(forWritingTo: out)
    let stderr = try FileHandle(forWritingTo: err)
    defer {
      try? stdout.close()
      try? stderr.close()
    }
    process.standardOutput = stdout
    process.standardError = stderr
    try process.run()
  }
}

enum Screen: String, CaseIterable {
  case queue = "Job queue"
  case experiment = "New experiment"
  case models = "Models"
  case tools = "All tools"
  var korean: String {
    switch self {
    case .queue: return "작업 큐"
    case .experiment: return "새 실험"
    case .models: return "모델"
    case .tools: return "전체 도구"
    }
  }
  var icon: String {
    switch self {
    case .queue: return "list.bullet.rectangle"
    case .experiment: return "flask"
    case .models: return "cpu"
    case .tools: return "square.grid.2x2"
    }
  }
}

@MainActor final class Operations: ObservableObject {
  let tmp = FileManager.default.temporaryDirectory.appendingPathComponent(
    "RobotOps-" + UUID().uuidString)
  @Published var korean = false
  func label(_ english: String, _ translation: String) -> String {
    korean ? translation : english
  }
  @Published var screen = Screen.queue
  @Published var schema: CommandSchema?
  @Published var jobs = [QueueItem]()
  @Published var selected: String?
  @Published var episodes = [Episode]()
  @Published var models: Inventory?
  @Published var failure = ""
  @Published var draft = ""
  @Published var origin: URL?
  @Published var approvedDraft: String?
  @Published var command = "add"
  @Published var values = [String: String]()
  @Published var history = [Invocation]()
  @Published var current: UUID?
  @Published var expanded = false
  @Published var output = ""
  @Published var busy = false
  var currentRun: Invocation? { history.first { $0.id == current } }
  var cwd = FileManager.default.temporaryDirectory
  var refreshing = false
  var refreshAgain = false
  var workerActive: Bool { history.contains { $0.code == nil && $0.args.first == "worker" } }
  func select(_ run: Invocation) {
    current = run.id
    output = run.tail
    expanded = true
  }
  func tool(_ name: String, _ fields: [String: String] = [:]) {
    values = fields
    command = name
    screen = .tools
  }
  func perform(_ args: [String]) { Task { await call(args) } }
  @discardableResult func call(_ args: [String], visible: Bool = true) async -> Invocation {
    let run = Invocation(args, tmp)
    if visible {
      history.insert(run, at: 0)
      if history.count > 30, let old = history.last(where: { $0.code != nil }) {
        history.removeAll { $0.id == old.id }
        if let file = old.recipeFile { try? FileManager.default.removeItem(at: file) }
        try? FileManager.default.removeItem(at: old.dir)
      }
      select(run)
    }
    do {
      try run.launch(cwd: cwd)
      while run.process.isRunning {
        try? await Task.sleep(nanoseconds: 200_000_000)
        if current == run.id {
          let t = run.tail
          if output != t { output = t }
        }
      }
      run.code = run.process.terminationStatus
    } catch {
      run.code = -1
      failure = error.localizedDescription
    }
    if visible {
      if current == run.id { output = run.tail }
      objectWillChange.send()
      if ["worker", "cancel", "submit", "resume", "retry"].contains(args[0]) { await refresh() }
      if args[0] == "download" { await loadModels() }
      if ["add", "remove", "relocate"].contains(args[0]) && run.ok { await loadEpisodes() }
    }
    return run
  }
  func read<T: Decodable>(_ args: [String], _ type: T.Type) async -> T? {
    let run = await call(args, visible: false)
    defer { try? FileManager.default.removeItem(at: run.dir) }
    if !run.ok {
      failure = run.tail
      return nil
    }
    do { return try JSONDecoder().decode(type, from: Data(contentsOf: run.out)) } catch {
      failure = "\(preview(args)) · \(error)"
      return nil
    }
  }
  func reload() async {
    guard let result = await read(["commands"], CommandSchema.self) else { return }
    cwd = URL(fileURLWithPath: result.state)
    do { try FileManager.default.createDirectory(at: cwd, withIntermediateDirectories: true) } catch
    {
      failure = error.localizedDescription
      return
    }
    schema = result
    await refresh()
  }
  func refresh() async {
    if refreshing {
      refreshAgain = true
      return
    }
    refreshing = true
    defer {
      refreshing = false
      if refreshAgain {
        refreshAgain = false
        Task { await refresh() }
      }
    }
    if let list = await read(["status"], [QueueItem].self) {
      jobs = list
      if !jobs.contains(where: { $0.id == selected }) { selected = jobs.first?.id }
    }
  }
  func loadEpisodes() async {
    if let list = await read(["catalog"], [Episode].self) { episodes = list }
  }
  func loadModels() async {
    models = await read(["models", "--json"], Inventory.self)
  }
  func recipe(_ text: String, from url: URL? = nil) {
    draft = text
    origin = url
    approvedDraft = nil
  }
  func experiment(submit: Bool, runNow: Bool = false) async {
    guard !busy, !draft.isEmpty, !submit || approvedDraft == draft else { return }
    busy = true
    defer { busy = false }
    let text = draft
    let base = origin?.deletingLastPathComponent() ?? cwd
    let file = tmp.appendingPathComponent(UUID().uuidString + ".yaml")
    do { try text.write(to: file, atomically: true, encoding: .utf8) } catch {
      failure = error.localizedDescription
      return
    }
    // Preserve the exact submitted input for command replay during this session.
    let invocation = await call(
      [submit ? "submit" : "plan", file.path, "--base-dir", base.path]
        + (submit ? ["--queue-only"] : []))
    guard invocation.ok else {
      approvedDraft = nil
      return
    }
    if !submit {
      approvedDraft =
        text == draft && base == (origin?.deletingLastPathComponent() ?? cwd) ? text : nil
      return
    }
    let key = invocation.text.trimmingCharacters(in: .whitespacesAndNewlines)
    selected = key
    screen = .queue
    approvedDraft = nil
    if runNow { perform(["worker", "--id", key]) }
  }
  func confirm(_ title: String, _ message: String) -> Bool {
    let alert = NSAlert()
    alert.messageText = title
    alert.informativeText = message
    alert.addButton(withTitle: label("Continue", "계속"))
    alert.addButton(withTitle: label("Cancel", "취소"))
    alert.buttons[0].keyEquivalent = ""
    alert.buttons[1].keyEquivalent = "\r"
    return alert.runModal() == .alertFirstButtonReturn
  }
  func cleanup() {
    for run in history where run.process.isRunning && run.interruptible { run.process.interrupt() }
    try? FileManager.default.removeItem(at: tmp)
  }
}

// Use the property wrapper on Command Line Tools installations without the Xcode macro plugin.
typealias LocalState<Value> = SwiftUI.State<Value>
