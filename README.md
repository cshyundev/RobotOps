# RobotOps

**Inspect a robot recording, find the frame where something went wrong, and trace an experiment back to the exact data it used.**

RobotOps is a local workspace for robotics researchers. It brings camera footage, 3D motion and sensor readings together in a browser or Mac app. Your recordings can stay on your workstation or an SSH-connected GPU server.

[Open your first recording](#open-your-first-recording) · [Give your agent a task](#give-your-agent-a-task) · [한국어 안내](docs/guide.ko.md)

![RobotOps Viewer at frame 58 showing the camera, tool trajectory, signal traces and validation warning for a synthetic puck transfer](docs/viewer.png)

*Why did tracking confidence drop? In this synthetic transfer, the warning spans frames 57–59. Click the dip in the graph to see the camera frame, gripper width and tool position at that instant.*

## What can I do with it?

| When you need to… | RobotOps helps you… |
| --- | --- |
| Debug a teleoperated grasp or review a first-person demonstration | Step through cameras, overlay joints and trajectories on calibrated images, and compare signals on one timeline. Save a different panel layout for each review. |
| Screen recordings before training | Flag timing gaps and invalid signals, then check the affected frames with tracking, optical flow or segmentation. |
| Check a SLAM trajectory or 3D reconstruction | Inspect camera frustums, paths, point clouds, meshes and Gaussian splats together. Check alignment from several viewpoints. |
| Reuse a dataset across projects | Combine recordings, time windows and edited captions or subtasks into a versioned release. Share it across projects without copying the videos. |
| Explain an experiment weeks later | Follow a result to its run, code snapshot and input releases, even when several repositories contributed. Keep outputs and HTML reports with the project. |
| Work with a remote GPU | Browse remote recordings, inspect results and follow jobs locally over SSH. The server keeps the original data and does the processing. |

**A release preserves the selection and source hashes.** RobotOps checks the originals before reuse and flags changed or missing files. Keep the originals backed up separately.

## Open your first recording

- **Mac** · [Install or open RobotOps](macos/README.md) on Apple silicon and press **⌘O** to inspect a file or folder. Choose **Workspace → Datasets** to save layouts and track releases.
- **Linux** · Follow [workstation setup](docs/agent-setup.md) to open the local browser viewer. Add a [GPU server](docs/machines.md) when needed.
- **No recording handy?** Try the [CPU walkthrough](docs/quickstart.md) with the synthetic transfer shown above. It runs in an isolated queue without model weights.

Start with MP4, NPZ, HDF5, Zarr, Parquet or supported LeRobot layouts. [External loaders](docs/primitive-loaders.md) describe custom formats without changing the source dataset. Available views depend on the recorded streams and calibration.

## Give your agent a task

> Check the release linked to my grasp experiment. Find the frames flagged for low tracking confidence and compare them with gripper width. Give me the release ID, timestamps and rows so I can review them. Leave the data unchanged.

Codex, Claude Code, GitHub Copilot and Cursor can use the [same CLI or MCP tools](docs/agent-workflows.md). **AI usage** shows which calls repeat and how much text they return. No AI account is required to use the viewer.

[Connect an agent](docs/agent-connect.md) · [Viewer controls](docs/viewer.md) · [Development](docs/development.md) · [Security](docs/security.md) · [Benchmarks](benchmarks/README.md)
