import AppKit
import SwiftUI

struct ToolPage: View {
  @ObservedObject var ops: Operations
  let schema: CommandSchema
  @LocalState var query = ""
  @LocalState var showHelp = false
  var body: some View {
    HStack(spacing: 0) {
      VStack {
        TextField(
          ops.label("Search \(schema.commands.count) tools", "도구 검색 · \(schema.commands.count)개"),
          text: $query
        ).padding(
          [.horizontal, .top], 12)
        List(
          selection: Binding(
            get: { ops.command },
            set: {
              ops.tool($0)
              showHelp = false
            })
        ) {
          ForEach(
            NSOrderedSet(array: schema.commands.map(\.group)).array as? [String] ?? [], id: \.self
          ) { group in
            let list = schema.commands.filter {
              $0.group == group
                && (query.isEmpty
                  || ($0.name + $0.group + $0.description).localizedCaseInsensitiveContains(query))
            }
            if !list.isEmpty {
              Section(group) {
                ForEach(list) { command in
                  VStack(alignment: .leading, spacing: 3) {
                    Text(command.name).font(.system(.headline, design: .monospaced))
                    Text(command.description).font(.caption).foregroundStyle(.secondary).lineLimit(
                      2)
                  }.padding(.vertical, 3).tag(command.name)
                }
              }
            }
          }
        }.listStyle(.inset)
      }.frame(width: 258)
      Divider()
      if let cmd = schema.commands.first(where: { $0.name == ops.command }) {
        VStack(alignment: .leading, spacing: 14) {
          HStack {
            Text(cmd.name).font(.title.bold())
            Text(cmd.group).foregroundStyle(.secondary)
            Spacer()
            Button(ops.label("Reset", "초기화")) { ops.values = [:] }
            Button(ops.label("Help", "도움말"), systemImage: "questionmark.circle") {
              showHelp.toggle()
            }
          }
          Text(cmd.description).font(.headline)
          Divider()
          ScrollView {
            VStack(alignment: .leading, spacing: 13) {
              if showHelp {
                Text(cmd.help).font(.system(.callout, design: .monospaced)).textSelection(.enabled)
                Divider()
              }
              if !cmd.required_groups.isEmpty {
                Text(
                  ops.label(
                    "Choose one verification target. Enter either an ID or one path.",
                    "검증 대상 하나를 선택하세요. ID 또는 경로 중 한 칸만 입력합니다.")
                ).foregroundStyle(.secondary)
              }
              if cmd.name == "mcp" {
                Text(
                  ops.label(
                    "Add these settings to your MCP client. The connection test lists tools from a temporary server and closes it.",
                    "MCP 클라이언트에 아래 설정을 추가하면 클라이언트가 서버를 시작합니다. 연결 시험은 임시 서버에서 도구 목록을 읽은 뒤 종료합니다."))
                Button(ops.label("Copy client settings", "클라이언트 설정 복사")) {
                  copyText(Runtime.mcpConfig)
                }
                Text(Runtime.mcpConfig).font(.system(.caption, design: .monospaced)).textSelection(
                  .enabled)
              }
              ForEach(cmd.fields) { field in control(field, cmd.name) }
              if cmd.name == "mcp" && ops.values["probe"] != "1" {
                Text(
                  ops.label(
                    "Save the client settings and load them in your connected app.",
                    "클라이언트 설정을 저장한 후 연결된 앱에서 불러오세요.")
                ).foregroundStyle(.secondary)
              }
              if cmd.fields.isEmpty {
                Text(ops.label("No additional inputs required.", "추가 입력이 필요하지 않습니다."))
                  .foregroundStyle(.secondary)
              }
            }.frame(maxWidth: .infinity, alignment: .leading).padding(.trailing, 8)
          }
          Divider()
          if let args = cmd.arguments(ops.values) {
            let call = args
            HStack {
              Text(preview(call)).font(.system(.callout, design: .monospaced)).textSelection(
                .enabled
              ).lineLimit(3)
              Spacer()
              if call == ["mcp"] {
                Button(ops.label("Save connection settings…", "연결 설정 저장…")) {
                  if let file = choosePath(save: "robotops-mcp.json") {
                    do {
                      try Runtime.mcpConfig.write(to: file, atomically: true, encoding: .utf8)
                    } catch { ops.failure = error.localizedDescription }
                  }
                }
              } else {
                Button(
                  cmd.name == "mcp"
                    ? ops.label("Test connection", "연결 시험") : ops.label("Run", "실행"),
                  systemImage: "play.fill"
                ) { run(call) }
                .buttonStyle(.borderedProminent).disabled(
                  ops.history.contains { $0.code == nil && $0.args == call })
              }
            }
          } else {
            Text(
              ops.label(
                "Check required fields (*), allowed values and mutually exclusive options.",
                "필수 항목(*)과 선택 가능한 값, 상호 배타적인 옵션을 확인하세요.")
            ).foregroundStyle(.secondary)
          }
          Text(ops.label("Relative paths start at · ", "상대 경로 기준 · ") + ops.cwd.path).font(.caption)
            .textSelection(.enabled).foregroundStyle(
              .secondary
            ).lineLimit(1).truncationMode(.middle)
        }.padding(20).id(cmd.name)
      }
    }
  }
  @ViewBuilder func control(_ f: Field, _ cmd: String) -> some View {
    let b = Binding<String>(get: { ops.values[f.name] ?? "" }, set: { ops.values[f.name] = $0 })
    let label = (f.option ?? f.name) + (f.required ? " *" : "")
    VStack(alignment: .leading, spacing: 4) {
      if f.flag {
        Toggle(
          label,
          isOn: Binding(get: { !b.wrappedValue.isEmpty }, set: { b.wrappedValue = $0 ? "1" : "" }))
      } else {
        Text(label).font(.system(.body, design: .monospaced).bold())
        HStack {
          if !f.choices.isEmpty && !f.many {
            Picker(label, selection: b) {
              Text(ops.label("Default ", "기본값 ") + f.default).tag("")
              ForEach(f.choices, id: \.self) { choice in
                if !(cmd == "machine" && f.name == "action" && choice == "serve") {
                  Text(choice).tag(choice)
                }
              }
            }.labelsHidden()
          } else {
            TextField(
              f.many
                ? ops.label("Separate with spaces or commas", "공백 또는 쉼표로 구분")
                : (f.default.isEmpty ? f.name : ops.label("Default ", "기본값 ") + f.default), text: b)
            if [
              "file", "path", "out", "before", "after", "audit", "index", "root", "folder",
              "search", "signals", "base_dir", "export_project", "export_signals", "html",
              "registry",
            ].contains(f.name) {
              Button(ops.label("Browse…", "찾기…")) {
                if let url = choosePath() { b.wrappedValue = url.path }
              }
              if ["out", "html", "export_project", "export_signals"].contains(f.name) {
                Button(ops.label("New path…", "새 경로…")) {
                  if let url = choosePath(save: defaultName(cmd, f.name)) {
                    b.wrappedValue = url.path
                  }
                }
              }
            }
            if f.name == "id"
              && [
                "worker", "wait", "logs", "status", "results", "verify", "export-job", "preview",
                "retry", "resume", "cancel", "lineage",
              ].contains(cmd)
            {
              Menu(ops.label("Select job", "작업 선택")) {
                ForEach(ops.jobs) { j in
                  Button(j.id + " · " + (j.title ?? "")) { b.wrappedValue = j.id }
                }
              }.fixedSize()
            }
            if (f.name == "id" || f.name == "ids")
              && ["similar", "check", "audit", "index", "issues", "export"].contains(cmd)
            {
              Menu(ops.label("Select recording", "시연 선택")) {
                ForEach(ops.episodes) { e in
                  Button(e.id + " · " + e.title) {
                    if f.many {
                      var ids = b.wrappedValue.split(whereSeparator: {
                        $0.isWhitespace || $0 == ","
                      }).map(String.init)
                      if ids.contains(e.id) {
                        ids.removeAll { $0 == e.id }
                      } else {
                        ids.append(e.id)
                      }
                      b.wrappedValue = ids.joined(separator: ", ")
                    } else {
                      b.wrappedValue = e.id
                    }
                  }
                }
              }.fixedSize().onAppear { Task { await ops.loadEpisodes() } }
            }
            if f.name == "task" && cmd == "download" {
              Menu(ops.label("Select model", "모델 선택")) {
                ForEach(ops.models?.models ?? []) { m in
                  Button(m.task) {
                    b.wrappedValue = m.task
                    ops.values["revision"] = m.tested
                  }
                }
              }.onAppear { Task { await ops.loadModels() } }.fixedSize()
            }
            if f.allow_empty { Button(ops.label("All", "전체")) { b.wrappedValue = "*" } }
          }
        }
        if f.many && !f.choices.isEmpty { Text(f.choices.joined(separator: ", ")).font(.caption) }
      }
      if !f.hint.isEmpty { Text(f.hint).font(.callout).foregroundStyle(.secondary) }
    }
  }
  func defaultName(_ command: String, _ name: String) -> String {
    if name == "html" || ["report", "preview"].contains(command) { return command + ".html" }
    return [
      "selftest": "RobotOps-fixture", "inspect": "index.json", "audit": "Validation",
      "index": "Search",
      "export-job": "result",
    ][command] ?? command
  }
  func run(_ args: [String]) {
    let cmd = args[0]
    var notice = ""
    switch cmd {
    case "usage":
      if args.contains("prune") && args.contains("--confirm") {
        notice = ops.label("Permanently delete older usage records?", "이전 사용량 기록을 영구 삭제하시겠습니까?")
      }
    case "release", "workspace":
      if ["delete", "delete-release"].contains(args.dropFirst().first ?? "") {
        notice = ops.label("Delete only the reviewed release and its managed file. Check the machine and project links.", "검토한 릴리스와 해당 관리 파일만 삭제합니다. 머신과 프로젝트 연결을 확인하세요.")
      }
    case "submit", "retry", "resume", "worker":
      notice =
        args.contains("--queue-only") || args.contains("--id")
        ? ops.label("An existing worker may run this job.", "기존 워커가 작업을 실행할 수 있습니다.")
        : ops.label("Other queued jobs may also run.", "선택하지 않은 대기 작업도 실행될 수 있습니다.")
      notice += ops.label(
        " Review any external programs in the recipe before running it.",
        " 외부 프로그램이 포함된 설정은 신뢰할 수 있는지 먼저 확인하세요.")
    case "loader":
      if args.contains("prepare") || args.contains("register") {
        notice = ops.label("Review this adapter. Python preparation runs code with your permissions.", "로더를 검토하세요. Python 준비 작업은 사용자 권한으로 코드를 실행합니다.")
      }
    case "agent":
      if args.contains("init") && !args.contains("--dry-run") {
        notice = ops.label("Update AI instructions in this project.", "이 프로젝트에 AI 지침을 추가하거나 갱신합니다.")
      }
    case "machine":
      if args.dropFirst().first == "serve" { return }
      if !["list", "schema", "cache", "inventory"].contains(args.dropFirst().first ?? "") {
        notice = ops.label(
          "This may affect SSH settings or remote jobs. Check the target and request.",
          "SSH 연결 설정 또는 원격 작업에 영향을 줄 수 있습니다. 대상 머신과 요청을 확인하세요.")
      }
    case "remote":
      if !args.contains("--dry-run") {
        notice = ops.label(
          "This transfers settings and code over SSH and executes a remote job.",
          "SSH로 설정과 코드를 전송하고 원격 작업을 실행합니다.")
      }
    case "lineage":
      if args.contains("--publish") {
        notice = ops.label(
          "This publishes the job history to the selected registry.", "지정한 레지스트리에 작업 이력을 게시합니다.")
      }
    case "remove", "relocate", "add":
      if !args.contains("--dry-run") {
        notice = ops.label("This changes the registered sources.", "저장된 데이터 등록 목록이 변경됩니다.")
      }
    case "download", "fetch":
      notice = ops.label(
        "This saves files and may use the network.", "선택한 파일을 저장합니다. 네트워크를 사용할 수 있습니다.")
    case "cancel":
      notice = ops.label("This requests cancellation of the selected job.", "선택한 작업에 취소를 요청합니다.")
    case "audit", "index", "watch":
      notice = ops.label(
        "This may process many files or update existing results.", "많은 파일을 처리하거나 기존 결과를 갱신할 수 있습니다."
      )
    default: break
    }
    if notice.isEmpty
      || ops.confirm(ops.label("Run this command?", "실행할까요?"), notice + "\n" + preview(args))
    {
      ops.perform(args)
    }
  }
}
