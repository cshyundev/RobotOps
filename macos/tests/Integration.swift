import Foundation

@main
struct Integration {
  @MainActor static func main() async throws {
    let ops = Operations()
    defer { ops.cleanup() }
    await ops.reload()
    guard let schema = ops.schema, ops.failure.isEmpty else { fatalError(ops.failure) }
    precondition(
      schema.state == ProcessInfo.processInfo.environment["ROBOTOPS_HOME"] && ops.jobs.isEmpty)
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
    precondition(commands["worker"]!.arguments(["id": "--help"]) == nil)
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
    let recipe = clip.appendingPathComponent("job.yaml")
    ops.recipe(try String(contentsOf: recipe, encoding: .utf8), from: recipe)
    await ops.experiment(submit: false)
    precondition(ops.approvedDraft == ops.draft, ops.output)
    ops.draft += "\n"
    await ops.experiment(submit: true)
    precondition(ops.jobs.isEmpty)
    await ops.experiment(submit: false)
    await ops.experiment(submit: true)
    guard let key = ops.selected, ops.jobs.first?.status == "queued" else {
      fatalError(ops.failure + ops.output)
    }
    _ = await run(["cancel", key])
    precondition(ops.jobs.first?.status == "cancelled")
    _ = await run(["resume", key, "--queue-only"])
    _ = await run(["worker", "--id", key])
    precondition(ops.jobs.first?.status == "completed")
    _ = await run(["logs", key])
    _ = await run(["results", key])
    _ = await run(["verify", key, "--sources", "--inputs"])
    _ = await run(["export-job", key, ops.cwd.appendingPathComponent("export").path])
    let retry = await run(["retry", key, "--queue-only"])
    precondition(retry != key && ops.jobs.count == 2)
    _ = await run(["cancel", retry])
    print("PASS queue", key, retry)
    await ops.loadModels()
    guard let models = ops.models, models.missing.isEmpty else { fatalError(ops.failure) }
    _ = await run(["remote", "example", recipe.path, "--dry-run"])
    _ = await run(["mcp", "--probe"])
    let bad = await ops.call(["worker", "--id", "missing"])
    precondition(!bad.ok && bad.tail.contains("Invalid job id"))
    print("PASS models, remote dry run, MCP and error output")
    if CommandLine.arguments.contains("--models") {
      for item in models.models {
        _ = await run(["download", item.task, item.tested, "--activate", "--offline"])
      }
      let result = await run(["selftest", "--models"])
      print("PASS neural", result)
    }
  }
}
