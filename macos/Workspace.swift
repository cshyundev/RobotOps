import AppKit
import Combine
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
            Label(page.rawValue, systemImage: page.icon).font(.headline).padding(.horizontal, 12)
              .padding(.vertical, 8)
              .background(
                ops.screen == page ? Color.teal.opacity(0.18) : .clear,
                in: RoundedRectangle(cornerRadius: 9))
          }.buttonStyle(.plain).foregroundStyle(ops.screen == page ? Color.accentColor : .primary)
        }
        Spacer()
        Button("뷰어", systemImage: "rectangle.on.rectangle", action: viewer)
      }.padding(.horizontal, 20).padding(.vertical, 12)
      Divider()
      if !ops.failure.isEmpty {
        HStack {
          Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
          Text(ops.failure).lineLimit(3).textSelection(.enabled)
          Spacer()
          Button("닫기") { ops.failure = "" }
        }.padding(10)
      }
      Group {
        if let schema = ops.schema {
          switch ops.screen {
          case .queue: QueuePage(ops: ops)
          case .experiment: ExperimentPage(ops: ops)
          case .models: ModelPage(ops: ops)
          case .tools: ToolPage(ops: ops, schema: schema)
          }
        } else if ops.failure.isEmpty {
          ProgressView("명령 목록을 읽고 있습니다…")
        } else {
          Button("다시 시도") { Task { await ops.reload() } }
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
        }.accessibilityLabel("출력 펼치기")
        if let code = run.code {
          Text(code == 0 ? "완료" : "종료 코드 \(code)").foregroundStyle(
            code == 0 ? Color.green : .orange
          ).bold()
        } else {
          ProgressView().controlSize(.small)
          Text("실행 중")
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
          Button("중단") { if run.process.isRunning { run.process.interrupt() } }
        }
        Menu("복사 및 저장") {
          Button("실행 명령 복사") { copyText(preview(run.args)) }
          if let file = run.recipeFile {
            Button("실행한 설정 저장…") { save(file) }
          }
          Button("표시된 출력 복사") { copyText(ops.output) }
          Button("표준 출력 저장…") { save(run.out) }
          Button("진행 및 오류 저장…") { save(run.err) }
        }.fixedSize()
      } else {
        Label("로컬 작업 공간", systemImage: "externaldrive")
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
          Text(ops.output.isEmpty ? (run.code == nil ? "처리 중…" : "출력 없음") : ops.output)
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

struct QueuePage: View {
  @ObservedObject var ops: Operations
  @LocalState var filter = ""
  @LocalState var search = ""
  let clock = Timer.publish(every: 4, on: .main, in: .common).autoconnect()
  var rows: [QueueItem] {
    ops.jobs.filter {
      (filter.isEmpty || filter == $0.status)
        && (search.isEmpty || ($0.id + ($0.title ?? "")).localizedCaseInsensitiveContains(search))
    }
  }
  var body: some View {
    VStack(spacing: 0) {
      HStack {
        Text("작업 큐").font(.title.bold())
        Text("\(ops.jobs.count)건").foregroundStyle(.secondary)
        Spacer()
        Button("새로고침", systemImage: "arrow.clockwise") { Task { await ops.refresh() } }
        Button("전체 대기 작업 실행") {
          if ops.confirm(
            "대기 작업을 모두 실행할까요?", "새로 들어오는 작업과 외부 프로그램 실행 단계도 처리할 수 있습니다. 대기 목록과 설정을 확인하세요.")
          {
            ops.perform(["worker"])
          }
        }.disabled(ops.workerActive)
        Button("새 실험", systemImage: "plus") { ops.screen = .experiment }.buttonStyle(
          .borderedProminent)
      }.padding(18)
      Divider()
      HStack(spacing: 0) {
        VStack {
          HStack {
            TextField("이름 또는 ID 찾기", text: $search)
            Picker("", selection: $filter) {
              Text("전체").tag("")
              ForEach(Set(ops.jobs.map(\.status)).sorted(), id: \.self) { Text($0).tag($0) }
            }.labelsHidden().frame(width: 120)
          }.padding([.horizontal, .top], 12)
          List(rows, selection: $ops.selected) { item in
            HStack {
              Circle().fill(color(item.status)).frame(width: 9, height: 9)
              VStack(alignment: .leading, spacing: 4) {
                Text(item.title ?? item.id).font(.headline).lineLimit(1)
                Text(item.id).font(.system(.caption, design: .monospaced)).foregroundStyle(
                  .secondary)
              }
              Spacer()
              Text(item.status).font(.caption)
            }.padding(.vertical, 7).tag(item.id)
          }.listStyle(.inset)
        }.frame(width: 365)
        Divider()
        if let item = rows.first(where: { $0.id == ops.selected }) {
          ScrollView { detail(item).padding(24) }
        } else {
          VStack(spacing: 12) {
            Image(systemName: "tray").font(.largeTitle).foregroundStyle(.secondary)
            Text(ops.jobs.isEmpty ? "등록된 작업이 없습니다" : "목록에서 작업을 선택하세요").font(.title3)
            Button("녹화 파일 등록") { ops.tool("add") }
          }.frame(maxWidth: .infinity, maxHeight: .infinity)
        }
      }
    }.onReceive(clock) { _ in
      if NSApp.isActive && NSApp.keyWindow?.identifier?.rawValue == "Operations" {
        Task { await ops.refresh() }
      }
    }.onAppear { Task { await ops.refresh() } }
  }
  func color(_ status: String) -> Color {
    switch status {
    case "completed": return .green
    case "running": return .teal
    case "failed", "unreadable": return .red
    case "queued": return .orange
    default: return .gray
    }
  }
  func detail(_ item: QueueItem) -> some View {
    VStack(alignment: .leading, spacing: 16) {
      Text(item.title ?? item.id).font(.title2.bold()).textSelection(.enabled)
      Text(item.id + "   ·   " + (item.created ?? "")).font(.system(.caption, design: .monospaced))
        .textSelection(.enabled)
      HStack {
        Text(item.status.uppercased()).foregroundStyle(color(item.status)).bold()
        Spacer()
        Text("\(item.step ?? 0) / \(item.total ?? 0) 단계")
      }
      ProgressView(value: Double(item.step ?? 0), total: Double(item.total ?? 1))
      if let e = item.error { Text(e).foregroundStyle(.orange).textSelection(.enabled) }
      HStack {
        if ["queued", "running"].contains(item.status) {
          if item.status == "queued" {
            Button("이 작업만 실행") { action("worker", item.id) }.buttonStyle(.borderedProminent)
              .disabled(ops.workerActive)
          }
          Button("취소 요청", role: .destructive) { action("cancel", item.id) }
        }
        if ["failed", "cancelled", "interrupted"].contains(item.status) {
          Button("이어서 대기") { action("resume", item.id) }
        }
        if item.status != "unreadable" {
          Button("새 ID로 재시도") { action("retry", item.id) }
        }
      }
      Divider()
      HStack {
        Button("상태") { ops.perform(["status", item.id]) }
        Button("로그") { ops.perform(["logs", item.id]) }
        Button("결과 목록") { ops.perform(["results", item.id]) }
        Button("검증") { ops.perform(["verify", item.id]) }
        Button("내보내기…") { ops.tool("export-job", ["id": item.id]) }
      }
      if item.id.range(of: "^[a-f0-9]{16}$", options: .regularExpression) != nil {
        HStack {
          Button("Finder에서 보기", systemImage: "folder") {
            NSWorkspace.shared.selectFile(
              nil, inFileViewerRootedAtPath: ops.cwd.appendingPathComponent("jobs/" + item.id).path)
          }
          Button("추론 미리보기…") { ops.tool("preview", ["id": item.id]) }
        }
      }
      Text("재시도와 이어서 대기는 큐에만 추가합니다. 기존 워커가 실행 중이면 자동으로 시작될 수 있습니다.").font(.callout).foregroundStyle(
        .secondary)
    }.frame(maxWidth: .infinity, alignment: .leading)
  }
  func action(_ name: String, _ id: String) {
    let args =
      name == "worker"
      ? ["worker", "--id", id] : [name, id] + (name == "cancel" ? [] : ["--queue-only"])
    if ops.confirm(
      name == "cancel" ? "작업을 취소할까요?" : "선택한 작업을 처리할까요?",
      preview(args) + "\n작업 설정에 외부 프로그램이 포함될 수 있습니다.")
    {
      ops.perform(args)
    }
  }
}
