---
name: robotops-local
description: Use the local RobotOps project to inspect robot episodes, validate data, retrieve similar demonstration frames, run cached inference or review a RobotOps queue. Use for RobotOps workflows, not general robotics theory.
---

Locate the project root by resolving the real path of this skill and moving up from .agents/skills/robotops-local to the project. Run the root's robotctl wrapper so the local environment and state path agree with the desktop launcher. Read README.md for file formats, thresholds, and step semantics.

- Use doctor --gpu, sources and catalog to verify the active paths and exact episode IDs. Use plan FILE to check a local YAML recipe before submitting. Keep the original clock type and distinguish recorded joints from derived IK. Use issues --id ID to read saved findings and similar ID --frame N to find other episodes. Identify the indexed reference frame separately from the requested frame. For a visual comparison, use view or the local Search/index.html if present beside the project.
- A quick check reads video metadata. Use --deep for decoding and available checksums. Report expected and checked counts, warnings, failures and skipped checks separately. Never interpret skipped tests as task success. Compare complete audit directories using diff BEFORE AFTER --summary. Check gate_reasons and coverage changes before attributing new issues to a dataset change.
- For inference inspect gpu and models. Use the installed cache first. An explicit request for an experiment can use a local YAML job with audit or infer steps. Review step files and the result manifest, including model revision and cache status. Use verify ID to check a completed run. For stopped runs, resume validates recorded source and result hashes. Check the impact of repeating commands before using retry. For single-frame GrabCut experiments the viewer can export a CPU job JSON using the original image coordinates.
- Keep camera streams, source-specific metadata and release IDs intact. Use a temporary registry to test publishing. Only send artifacts to a remote host or registry if requested. Do not put tokens in command arguments or job YAML.
