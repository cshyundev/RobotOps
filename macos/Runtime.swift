import AppKit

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
}
