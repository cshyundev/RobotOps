import AppKit
import SwiftUI

@MainActor func choosePath(save: String? = nil, folders: Bool = true) -> URL? {
  if let save {
    let p = NSSavePanel()
    p.nameFieldStringValue = save
    return p.runModal() == .OK ? p.url : nil
  }
  let p = NSOpenPanel()
  p.canChooseDirectories = folders
  return p.runModal() == .OK ? p.url : nil
}

@MainActor func copyText(_ value: String) {
  NSPasteboard.general.clearContents()
  NSPasteboard.general.setString(value, forType: .string)
}

struct Workspace: View {
  @ObservedObject var ops: Operations
  let viewer: () -> Void
  var body: some View {
    VStack(spacing: 0) {
      HStack(spacing: 16) {
        Image(systemName: "point.3.connected.trianglepath.dotted").font(.title).foregroundStyle(
          .teal)
        Text("RobotOps").font(.title2.bold())
        Spacer()
        ForEach(Screen.allCases, id: \.self) { page in
          Button {
            ops.screen = page
          } label: {
            Label(ops.label(page.rawValue, page.korean), systemImage: page.icon).font(.headline)
              .padding(.horizontal, 12)
              .padding(.vertical, 8)
              .background(
                ops.screen == page ? Color.teal.opacity(0.18) : .clear,
                in: RoundedRectangle(cornerRadius: 9))
          }.buttonStyle(.plain).foregroundStyle(ops.screen == page ? Color.accentColor : .primary)
        }
        Spacer()
        Button(ops.label("Viewer", "뷰어"), systemImage: "rectangle.on.rectangle", action: viewer)
      }.padding(.horizontal, 20).padding(.vertical, 12)
      Divider()
      if !ops.failure.isEmpty {
        HStack {
          Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
          Text(ops.failure).lineLimit(3).textSelection(.enabled)
          Spacer()
          Button(ops.label("Close", "닫기")) { ops.failure = "" }
        }.padding(10)
      }
      Group {
        if let schema = ops.schema {
          switch ops.screen {
          case .models: ModelPage(ops: ops)
          case .tools: ToolPage(ops: ops, schema: schema)
          }
        } else if ops.failure.isEmpty {
          ProgressView(ops.label("Loading commands…", "명령 목록을 읽고 있습니다…"))
        } else {
          Button(ops.label("Try again", "다시 시도")) { Task { await ops.reload() } }
        }
      }.frame(maxWidth: .infinity, maxHeight: .infinity)
      Divider()
      OutputPanel(ops: ops)
    }.tint(Color(red: 0.03, green: 0.53, blue: 0.51)).accentColor(
      Color(red: 0.03, green: 0.53, blue: 0.51)
    )
    .frame(minWidth: 920, minHeight: 670)
    .onAppear { if ops.schema == nil { Task { await ops.reload() } } }
  }
}

struct OutputPanel: View {
  @ObservedObject var ops: Operations
  var body: some View {
    HStack {
      if let run = ops.currentRun {
        Button {
          ops.expanded.toggle()
        } label: {
          Image(systemName: ops.expanded ? "chevron.down" : "chevron.up")
        }.accessibilityLabel(ops.label("Expand output", "출력 펼치기"))
        if let code = run.code {
          Text(
            code == 0
              ? ops.label("Completed", "완료") : ops.label("Exit code \(code)", "종료 코드 \(code)")
          ).foregroundStyle(
            code == 0 ? Color.green : .orange
          ).bold()
        } else {
          ProgressView().controlSize(.small)
          Text(ops.label("Running", "실행 중"))
        }
        Menu {
          ForEach(ops.history) { r in
            Button((r.code == nil ? "● " : "") + String(r.title.prefix(90))) { ops.select(r) }
          }
        } label: {
          Text(run.title).truncationMode(.middle).lineLimit(1)
        }.frame(maxWidth: 440)
        Spacer()
        if run.interruptible && run.process.isRunning {
          Button(ops.label("Interrupt", "중단")) {
            if run.process.isRunning { run.process.interrupt() }
          }
        }
        Menu(ops.label("Copy and save", "복사 및 저장")) {
          Button(ops.label("Copy command", "실행 명령 복사")) { copyText(preview(run.args)) }
          Button(ops.label("Copy visible output", "표시된 출력 복사")) { copyText(ops.output) }
          Button(ops.label("Save standard output…", "표준 출력 저장…")) { save(run.out) }
          Button(ops.label("Save progress and errors…", "진행 및 오류 저장…")) { save(run.err) }
        }.fixedSize()
      } else {
        Label(ops.label("Local workspace", "로컬 작업 공간"), systemImage: "externaldrive")
        Text(ops.cwd.path).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
          .textSelection(.enabled)
        Spacer()
        Text("RobotOps \(ops.schema?.version ?? "")")
      }
    }.padding(.horizontal, 18).frame(height: 42)
    if ops.expanded, let run = ops.currentRun {
      ScrollView {
        VStack(alignment: .leading, spacing: 6) {
          Text(preview(run.args)).foregroundStyle(.mint)
          Text(
            ops.output.isEmpty
              ? (run.code == nil
                ? ops.label("Processing…", "처리 중…") : ops.label("No output", "출력 없음")) : ops.output
          )
          .foregroundStyle(.white)
        }.frame(maxWidth: .infinity, alignment: .leading).font(
          .system(size: 12, design: .monospaced)
        ).textSelection(.enabled).padding(14)
      }.frame(height: 165).background(Color(red: 0.06, green: 0.11, blue: 0.14))
    }
  }
  func save(_ file: URL) {
    guard let target = choosePath(save: file.lastPathComponent) else { return }
    do {
      try Data(contentsOf: file, options: .mappedIfSafe).write(to: target, options: .atomic)
    } catch { ops.failure = error.localizedDescription }
  }
}
