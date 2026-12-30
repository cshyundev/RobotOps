import Foundation

@main
struct Integration {
  @MainActor static func main() async throws {
    let ops = Operations()
    defer { ops.cleanup() }
    await ops.reload()
    guard let schema = ops.schema, ops.failure.isEmpty else { fatalError(ops.failure) }
    precondition(
      schema.state == ProcessInfo.processInfo.environment["ROBOTOPS_HOME"])
    let commands = Dictionary(uniqueKeysWithValues: schema.commands.map { ($0.name, $0) })
    precondition(commands["_step"] == nil)
    for command in commands.values {
      var base = [String: String]()
      for f in command.fields where f.required { base[f.name] = f.choices.first ?? "test" }
      for group in command.required_groups {
        base[command.fields.first { $0.exclusive == group }!.name] = "test"
      }
      precondition(command.arguments(base) != nil, command.name)
      for f in command.fields {
        var fields = base
        if let id = f.exclusive {
          for v in command.fields where v.exclusive == id { fields.removeValue(forKey: v.name) }
        }
        fields[f.name] = f.choices.first ?? "value"
        guard let args = command.arguments(fields) else { fatalError(command.name + " " + f.name) }
        if let flag = f.option { precondition(args.contains(flag)) }
      }
    }
    precondition(commands["doctor"]!.arguments(["weights": "*"]) == ["doctor", "--weights"])
    precondition(
      commands["audit"]!.arguments(["out": "x", "ids": "a, b"]) == [
        "audit", "x", "--ids", "a", "b",
      ])
    precondition(commands["verify"]!.arguments(["id": "a", "folder": "b"]) == nil)
    precondition(commands["verify"]!.arguments(["id": "--help"]) == nil)
    precondition(ops.screen == .models)
    for key in ["plan", "submit", "worker", "status", "wait", "logs", "cancel", "resume", "retry", "remote"] {
      precondition(commands[key] == nil, key)
    }
    for action in ["jobs", "logs", "submit", "serve"] {
      precondition(commands["machine"]!.arguments(["action": action]) == nil)
    }
    precondition(commands["machine"]!.arguments(["action": "add"]) != nil)
    print("PASS forms", commands.count, schema.commands.flatMap(\.fields).count)
    @MainActor func run(_ args: [String]) async -> String {
      let r = await ops.call(args)
      if !r.ok { fatalError(r.title + " " + r.tail + " " + ops.failure) }
      return r.text.trimmingCharacters(in: .whitespacesAndNewlines)
    }
    let clip = ops.cwd.appendingPathComponent("합성 시연 (1) & test")
    _ = await run(["selftest", "--export-project", clip.path])
    _ = await run(
      commands["add"]!.arguments([
        "name": "puck", "path": clip.appendingPathComponent("puck.npz").path,
      ])!)
    precondition(ops.episodes.map(\.id) == ["puck"])
    let workspace = commands["workspace"]!
    precondition(workspace.arguments(["action":"unsupported"]) == nil)
    let created = await run(workspace.arguments([
      "action": "register", "json": #"{"dataset":"dev","title":"Example","catalog_ids":["puck"]}"#
    ])!)
    precondition(created.contains("dev@r1"))
    let match = await run(workspace.arguments([
      "action": "verify", "json": #"{"release":"dev@r1"}"#
    ])!)
    precondition(match.contains("match"))
    print("PASS workspace registration and verification")
    let artifact = commands["artifact"]!
    _ = await run(commands["workspace"]!.arguments([
      "action":"project", "json": #"{"project":"qa","title":"Check"}"#
    ])!)
    let result = await run(artifact.arguments([
      "action":"begin", "json": #"{"project":"qa","name":"Measurement","type":"metrics"}"#
    ])!)
    let item = try JSONSerialization.jsonObject(with: Data(result.utf8)) as! [String: Any]
    let stage = URL(fileURLWithPath: item["path"] as! String)
    try "a,b".write(to: stage.appendingPathComponent("test.csv"), atomically:true, encoding:.utf8)
    let ref = String(data:try JSONSerialization.data(withJSONObject:["artifact":item["artifact"]!]),encoding:.utf8)!
    _ = await run(artifact.arguments(["action":"commit","json":ref])!)
    let checkResult = await run(artifact.arguments(["action":"verify","json":ref])!)
    precondition(checkResult.contains("match"))
    print("PASS artifact begin, commit and verify")
    await ops.loadModels()
    guard let models = ops.models, models.missing.isEmpty else { fatalError(ops.failure) }
    _ = await run(["mcp", "--probe"])
    let bad = await ops.call(["verify", "missing"])
    precondition(!bad.ok && !bad.tail.isEmpty)
    print("PASS models, MCP and error output")
    if CommandLine.arguments.contains("--models") {
      for item in models.models {
        _ = await run(["download", item.task, item.tested, "--activate", "--offline"])
      }
      let result = await run(["selftest", "--models"])
      print("PASS neural", result)
    }
  }
}
