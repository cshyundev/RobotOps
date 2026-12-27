import AppKit
import SwiftUI

struct ExperimentPage: View {
  @ObservedObject var ops: Operations
  @LocalState var episode = ""
  @LocalState var query = ""
  @LocalState var frames = "0, 1, 2"
  @LocalState var camera = ""
  @LocalState var title = ""
  @LocalState var audit = true
  @LocalState var device = "auto"
  @LocalState var tasks: Set<String> = ["track", "flow"]
  @LocalState var box = ""
  @LocalState var deep = false
  var filtered: [Episode] {
    ops.episodes.filter {
      query.isEmpty || ($0.id + $0.title + $0.family).localizedCaseInsensitiveContains(query)
    }
  }
  var body: some View {
    HStack(spacing: 0) {
      ScrollView {
        VStack(alignment: .leading, spacing: 12) {
          Text("실험 만들기").font(.title2.bold())
          TextField("실험 이름", text: $title)
          HStack {
            TextField("시연 검색", text: $query)
            Button("등록…") { ops.tool("add") }
          }
          Picker("시연", selection: $episode) {
            Text("시연 선택 · \(filtered.count)개").tag("")
            ForEach(filtered) { e in Text(e.id + " · " + e.title).tag(e.id) }
          }.labelsHidden().onChange(of: query) { _, _ in episode = "" }
          Toggle("데이터 검사", isOn: $audit)
          if audit { Toggle("영상 전체 디코딩", isOn: $deep).padding(.leading, 18) }
          Divider()
          Text("추론").font(.headline)
          LazyVGrid(columns: [
            GridItem(.flexible(), alignment: .leading), GridItem(.flexible(), alignment: .leading),
          ]) {
            ForEach(["flow", "track", "segment", "depth", "embedding", "siglip"], id: \.self) {
              task in
              Toggle(
                task,
                isOn: Binding(
                  get: { tasks.contains(task) },
                  set: { if $0 { tasks.insert(task) } else { tasks.remove(task) } }))
            }
          }
          if !tasks.isEmpty {
            TextField("프레임 번호 · 0, 1, 2", text: $frames)
            TextField("카메라 · 비우면 첫 번째", text: $camera)
            if tasks.contains("segment") { TextField("영역 · x, y, 너비, 높이", text: $box) }
            Picker("장치", selection: $device) {
              ForEach(["auto", "cpu", "mps", "cuda"], id: \.self) { Text($0).tag($0) }
            }
          }
          Button("설정에 반영", systemImage: "arrow.right") { generate() }.disabled(
            episode.isEmpty || (!audit && tasks.isEmpty))
          Text("설정에 반영한 뒤 오른쪽에서 단계를 편집할 수 있습니다.").foregroundStyle(.secondary).font(.callout)
        }.frame(maxWidth: .infinity, alignment: .leading).padding(18)
      }.frame(width: 310)
      Divider()
      VStack(alignment: .leading, spacing: 12) {
        HStack {
          Text("작업 설정").font(.title2.bold())
          Spacer()
          Button("열기…", systemImage: "doc") { load() }
          Button("저장…", systemImage: "square.and.arrow.down") { save() }.disabled(ops.draft.isEmpty)
        }
        Text(ops.origin?.path ?? "YAML 또는 JSON · 검사, 추론, 자료 조사, 외부 프로그램").font(.caption)
          .foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
        TextEditor(text: $ops.draft).font(.system(size: 13, design: .monospaced))
          .autocorrectionDisabled()
          .border(Color.secondary.opacity(0.25)).onChange(of: ops.draft) { _, _ in
            ops.approvedDraft = nil
          }
        Text(
          ops.approvedDraft == ops.draft
            ? "계획 확인 완료 · 실행 전 설정과 외부 프로그램 단계를 검토하세요." : "계획 확인으로 입력과 모델을 검사하세요. 설정을 변경하면 다시 확인합니다."
        ).foregroundStyle(.secondary)
        HStack {
          Button("계획 확인") { Task { await ops.experiment(submit: false) } }.disabled(
            ops.draft.isEmpty)
          Spacer()
          Group {
            Button("큐에만 추가") { submit(false) }
            Button("이 작업만 실행") { submit(true) }.buttonStyle(.borderedProminent)
          }.disabled(ops.approvedDraft != ops.draft)
        }
      }.padding(20)
    }.disabled(ops.busy).onAppear { Task { await ops.loadEpisodes() } }
  }
  func submit(_ run: Bool) {
    guard
      ops.confirm(
        run ? "실험을 제출하고 실행할까요?" : "실험을 큐에 추가할까요?",
        "설정에 포함된 외부 프로그램도 실행될 수 있습니다. 이미 실행 중인 워커가 대기 작업을 가져갈 수 있습니다.")
    else { return }
    Task { await ops.experiment(submit: true, runNow: run) }
  }
  func replace() -> Bool {
    ops.draft.isEmpty || ops.confirm("현재 설정을 바꿀까요?", "편집 중인 내용을 보관하려면 먼저 저장하세요.")
  }
  func load() {
    guard let url = choosePath(folders: false), replace() else { return }
    do { ops.recipe(try String(contentsOf: url, encoding: .utf8), from: url) } catch {
      ops.failure = error.localizedDescription
    }
  }
  func save() {
    guard let url = choosePath(save: "job.yaml") else { return }
    do {
      try ops.draft.write(to: url, atomically: true, encoding: .utf8)
      ops.recipe(ops.draft, from: url)
    } catch { ops.failure = error.localizedDescription }
  }
  func generate() {
    var steps = [[String: Any]]()
    if audit { steps.append(["task": "audit", "ids": [episode], "deep": deep]) }
    if !tasks.isEmpty {
      func numbers(_ text: String) -> [Any] {
        text.split(whereSeparator: { $0 == "," || $0.isWhitespace }).map { part in
          if let n = Int(part) { return n }
          return String(part)
        }
      }
      var infer: [String: Any] = [
        "task": "infer", "id": episode, "models": tasks.sorted(), "frames": numbers(frames),
        "device": device,
      ]
      if !camera.isEmpty { infer["camera"] = camera }
      if tasks.contains("segment") { infer["box"] = numbers(box) }
      steps.append(infer)
    }
    guard replace() else { return }
    do {
      let data = try JSONSerialization.data(
        withJSONObject: ["title": title.isEmpty ? episode : title, "steps": steps] as [String: Any],
        options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
      ops.recipe(String(decoding: data, as: UTF8.self))
    } catch { ops.failure = error.localizedDescription }
  }
}

struct ModelPage: View {
  @ObservedObject var ops: Operations
  @LocalState var revisions = [String: String]()
  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 16) {
        HStack {
          Text("모델 관리").font(.title.bold())
          Spacer()
          Button("장치 확인") { ops.perform(["gpu"]) }
          Button("가중치 검증") { ops.perform(["doctor", "--weights"]) }
          Button("새로고침", systemImage: "arrow.clockwise") { Task { await ops.loadModels() } }
        }
        Text("flow · track · segment는 내장 CPU 기능입니다. 신경망은 아래 리비전을 선택해 설치하세요.").foregroundStyle(
          .secondary)
        if let inventory = ops.models {
          if !inventory.missing.isEmpty {
            Text("실행 패키지 누락 · " + inventory.missing.joined(separator: ", ")).foregroundStyle(
              .orange)
          }
          ForEach(inventory.models) { model in card(model) }
        } else {
          ProgressView()
        }
      }.padding(22)
    }.onAppear { Task { await ops.loadModels() } }
  }
  func card(_ m: Inventory.Model) -> some View {
    let rev = Binding(
      get: { revisions[m.task] ?? m.revision ?? m.tested }, set: { revisions[m.task] = $0 })
    return GroupBox {
      VStack(alignment: .leading, spacing: 10) {
        HStack {
          Text(m.task).font(.title3.bold())
          Text(m.repo).textSelection(.enabled)
          Spacer()
          if let size = m.bytes {
            Label(
              ByteCountFormatter.string(fromByteCount: size, countStyle: .file) + " · 사용 가능",
              systemImage: "checkmark.circle.fill"
            ).foregroundStyle(.green)
          } else {
            Text("설치 필요").foregroundStyle(.orange)
          }
        }
        if let path = m.path {
          Button("현재 리비전 · " + (m.revision ?? "")) {
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
          }.buttonStyle(.link).help(path)
        }
        if let reason = m.error {
          Text(reason).font(.caption).lineLimit(2).foregroundStyle(.secondary).help(reason)
        }
        HStack {
          TextField("리비전 · 40자리", text: rev).font(.system(.body, design: .monospaced))
          Button("검증한 버전") { rev.wrappedValue = m.tested }
          Group {
            Button("캐시에서 적용") { install(m, rev.wrappedValue, true) }
            Button("설치 및 적용") { install(m, rev.wrappedValue, false) }.buttonStyle(
              .borderedProminent)
          }.disabled(
            rev.wrappedValue.range(of: "^[a-f0-9]{40}$", options: .regularExpression) == nil
              || ops.history.contains {
                $0.code == nil && $0.args.starts(with: ["download", m.task])
              })
        }
      }.padding(10)
    }
  }
  func install(_ model: Inventory.Model, _ revision: String, _ offline: Bool) {
    let msg =
      (offline ? "로컬 캐시만 검사합니다." : "Hugging Face에서 파일을 받을 수 있습니다. 모델에 따라 1GB를 넘을 수 있습니다.") + "\n"
      + model.repo + "\n" + revision + "\n검증 후 현재 작업 공간의 기본값으로 지정합니다."
    if ops.confirm("모델을 적용할까요?", msg) {
      ops.perform(
        ["download", model.task, revision, "--activate"] + (offline ? ["--offline"] : []))
    }
  }
}
