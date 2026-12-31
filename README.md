# RobotOps

**AI-native operations for robotics research.**

Let your AI agent write code, process recordings and run experiments. Use RobotOps to explore the data, interpret results and decide what to try next.

RobotOps links dataset releases, code revisions, experiment runs and artifacts. You and your agent can trace a result back to its inputs and reuse verified work across projects.

[Open your first recording](#open-your-first-recording) · [Give your agent a task](#give-your-agent-a-task) · [한국어 안내](docs/guide.ko.md)

![RobotOps Viewer at frame 58 showing the camera, tool trajectory, signal traces and validation warning for a synthetic puck transfer](docs/viewer.png)

*Your agent flags a drop in tracking confidence at frames 57–59 of this synthetic transfer. Click the dip to compare the video, gripper width and tool position, then decide whether to keep the recording for training.*

## What can I do with it?

| When you need to… | RobotOps helps you… |
| --- | --- |
| Debug a teleoperated grasp or review a first-person demonstration | Step through cameras, overlay joints and trajectories on calibrated images, and compare signals on one timeline. Have an agent prepare different layouts for each review. |
| Compare runs against their inputs | Open a [saved view](docs/view-spec.md) to inspect camera recordings, SLAM paths and measured signals. Read the run summary in **Project → Reports**. |
| Screen recordings before training | Flag timing gaps and invalid signals, then check the affected frames with tracking, optical flow or segmentation. |
| Check a SLAM trajectory or 3D reconstruction | Inspect camera frustums, paths, point clouds, meshes and Gaussian splats together. Check alignment from several viewpoints. |
| Reuse a dataset across projects | Combine recordings, time windows and edited captions or subtasks into a versioned release. Share it across projects without copying the videos. |
| Start a project | Choose **Projects → New project**. Pick a working folder to suggest a name or enter a name and link folders later. Your agent can find the project from a connected folder. |
| Explain an experiment weeks later | Follow a result to its run, code snapshot and input releases, even when several repositories contributed. Keep outputs and HTML reports with the project. |
| Work with a remote GPU | Find local and remote projects and datasets in one list. Open a result or recording over SSH while the source stays on its server. |

**A release preserves the selection and source hashes.** RobotOps checks the originals before reuse and flags changed or missing files. Keep the originals backed up separately.

## Open your first recording

Review recordings in a browser or the Mac app. The original files can stay on your workstation or an SSH-connected GPU server.

- **Mac** · [Install or open RobotOps](macos/README.md) on Apple silicon. Open **Datasets** to review a recording, or ask your agent to register a source first.
- **Linux** · Follow [workstation setup](docs/agent-setup.md) to open the local browser viewer. Add a [GPU server](docs/machines.md) when needed.
- **No recording handy?** Try the [CPU walkthrough](docs/quickstart.md) with the synthetic transfer shown above. It runs in an isolated queue without model weights.

Start with MP4, NPZ, HDF5, Zarr, Parquet or supported LeRobot layouts. [External loaders](docs/primitive-loaders.md) describe custom formats without changing the source dataset. Available views depend on the recorded streams and calibration.

## Give your agent a task

> Check the release linked to my grasp experiment. Find the frames flagged for low tracking confidence and compare them with gripper width. Give me the release ID, timestamps and rows so I can review them. Leave the data unchanged.

Codex, Claude Code, GitHub Copilot and Cursor can use the [same CLI or MCP tools](docs/agent-workflows.md). Ask your agent to [adjust the open Viewer](docs/live-viewer.md), loop a difficult segment or overlay two traces. Use **Undo** to return to the previous view.

Open a recording and click the chat bubble. Try “Show depth beside the head camera for frames 14–16,” then “Overlay it.” RobotOps can clarify the camera, show the compute plan and [reuse results](docs/operators.md) when you change the view.

Ask Codex, Claude Code or Ollama to register recordings or prepare a release. [Review the inputs and cost](docs/agent-plans.md) before you start it in the background. A release can reference just the seconds you need without copying the videos. ZIP storage is a separate decision.

**AI usage** shows which calls repeat and how much text they return. No AI account is required to use the viewer.

[Connect an agent](docs/agent-connect.md) · [Viewer controls](docs/viewer.md) · [Development](docs/development.md) · [Security](docs/security.md) · [Benchmarks](benchmarks/README.md)

## License

RobotOps is source-available under [MITNC-1.0](LICENSE). Section 2 restricts Anthropic and related parties. Independent users can choose their own tools for their own non-Anthropic purposes under Section 2(c). Preserve the notice and exclusion when sharing copies or derivatives.

[Third-party software and models](THIRD_PARTY_NOTICES.md) retain their own terms. Using RobotOps grants no rights to someone else's recordings, weights or results.
