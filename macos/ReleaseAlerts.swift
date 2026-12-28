import AppKit
import UserNotifications

/// Optional reminders while the local workspace is running. No paths or dataset
/// names are sent to Notification Center or saved in application preferences.
@MainActor
final class ReleaseAlerts: NSObject {
  private struct Inbox: Decodable {
    struct Item: Decodable { let id: String; let read: Bool }
    let items: [Item]
  }
  private let enabled = "releaseAlerts"
  private let lastBatch = "releaseAlertBatch"
  private let defaults = UserDefaults.standard
  private var timer: Timer?
  private var endpoint: URL?
  private var task: Task<Void, Never>?

  func install(in menu: NSMenu) {
    let item = menu.addItem(withTitle: "Local Release Notifications", action: #selector(toggle(_:)), keyEquivalent: "")
    item.target = self
    item.state = defaults.bool(forKey: enabled) ? .on : .off
  }

  @objc private func toggle(_ item: NSMenuItem) {
    if item.state == .on {
      item.state = .off
      defaults.set(false, forKey: enabled)
      defaults.removeObject(forKey: lastBatch)
      restart()
      return
    }
    Task {
      do {
        guard try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert]) else {
          let alert = NSAlert()
          alert.messageText = "Allow RobotOps notifications in System Settings to enable reminders."
          alert.runModal()
          return
        }
        defaults.set(true, forKey: enabled)
        item.state = .on
        restart()
      } catch { NSAlert(error: error).runModal() }
    }
  }

  func use(_ url: URL?) {
    endpoint = url
    restart()
  }

  private func restart() {
    timer?.invalidate()
    task?.cancel()
    guard endpoint != nil, defaults.bool(forKey: enabled) else { return }
    poll()
    timer = Timer.scheduledTimer(withTimeInterval: 900, repeats: true) { [weak self] _ in
      Task { @MainActor in self?.poll() }
    }
  }

  private func poll() {
    guard let endpoint, let port = endpoint.port, endpoint.host == "127.0.0.1" else { return }
    var request = URLRequest(url: endpoint.appendingPathComponent("workspace/notifications"))
    request.httpMethod = "POST"
    request.httpBody = Data("{}".utf8)
    request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    request.setValue("http://127.0.0.1:\(port)", forHTTPHeaderField: "Origin")
    request.setValue("1", forHTTPHeaderField: "X-RobotOps-Workspace")
    task = Task {
      do {
        let (data, _) = try await URLSession.shared.data(for: request)
        let batch = try JSONDecoder().decode(Inbox.self, from: data).items.filter { !$0.read }.map(\.id).sorted()
        try Task.checkCancellation()
        let previous = Set(defaults.stringArray(forKey: lastBatch) ?? [])
        if !Set(batch).isSubset(of: previous) {
          let content = UNMutableNotificationContent()
          content.title = "RobotOps"
          content.body = "Review local release and storage alerts (\(batch.count)) in Workspace."
          try await UNUserNotificationCenter.current().add(
            UNNotificationRequest(identifier: "robotops.release", content: content, trigger: nil))
        }
        defaults.set(batch, forKey: lastBatch)
      } catch {
        // The loopback session may have closed. Wait for the next poll.
      }
    }
  }
}
