import AppKit
import SwiftUI

struct ModelPage: View {
  @ObservedObject var ops: Operations
  @LocalState var revisions = [String: String]()
  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 16) {
        HStack {
          Text(ops.label("Models", "모델 관리")).font(.title.bold())
          Spacer()
          Button(ops.label("Check devices", "장치 확인")) { ops.perform(["gpu"]) }
          Button(ops.label("Verify weights", "가중치 검증")) { ops.perform(["doctor", "--weights"]) }
          Button(ops.label("Refresh", "새로고침"), systemImage: "arrow.clockwise") {
            Task { await ops.loadModels() }
          }
        }
        Text(
          ops.label(
            "Built-in CPU tasks include flow, track and segment. Select a revision below to install a neural model.",
            "flow · track · segment는 내장 CPU 기능입니다. 신경망은 아래 리비전을 선택해 설치하세요.")
        ).foregroundStyle(
          .secondary)
        if let inventory = ops.models {
          if !inventory.missing.isEmpty {
            Text(
              ops.label("Missing runtime packages · ", "실행 패키지 누락 · ")
                + inventory.missing.joined(separator: ", ")
            ).foregroundStyle(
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
              ByteCountFormatter.string(fromByteCount: size, countStyle: .file)
                + ops.label(" · Available", " · 사용 가능"),
              systemImage: "checkmark.circle.fill"
            ).foregroundStyle(.green)
          } else {
            Text(ops.label("Installation required", "설치 필요")).foregroundStyle(.orange)
          }
        }
        if let path = m.path {
          Button(ops.label("Current revision · ", "현재 리비전 · ") + (m.revision ?? "")) {
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
          }.buttonStyle(.link).help(path)
        }
        if let reason = m.error {
          Text(reason).font(.caption).lineLimit(2).foregroundStyle(.secondary).help(reason)
        }
        HStack {
          TextField(ops.label("40-character revision", "리비전 · 40자리"), text: rev).font(
            .system(.body, design: .monospaced))
          Button(ops.label("Tested version", "검증한 버전")) { rev.wrappedValue = m.tested }
          Group {
            Button(ops.label("Use cached model", "캐시에서 적용")) { install(m, rev.wrappedValue, true) }
            Button(ops.label("Install and use", "설치 및 적용")) { install(m, rev.wrappedValue, false) }
              .buttonStyle(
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
      (offline
        ? ops.label("Only local cache files will be checked.", "로컬 캐시만 검사합니다.")
        : ops.label(
          "This may download files larger than 1 GB from Hugging Face.",
          "Hugging Face에서 파일을 받을 수 있습니다. 모델에 따라 1GB를 넘을 수 있습니다.")) + "\n"
      + model.repo + "\n" + revision
      + ops.label(
        "\nAfter verification this becomes the default in this workspace.",
        "\n검증 후 현재 작업 공간의 기본값으로 지정합니다.")
    if ops.confirm(ops.label("Use this model?", "모델을 적용할까요?"), msg) {
      ops.perform(
        ["download", model.task, revision, "--activate"] + (offline ? ["--offline"] : []))
    }
  }
}
