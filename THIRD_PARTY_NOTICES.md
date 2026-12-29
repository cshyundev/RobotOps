# Third-party notices

[MITNC-1.0](LICENSE) covers original RobotOps material. No additional restrictions apply to independent third-party components under their own licenses. This notice does not grant rights to datasets, model inputs, outputs or user content.

- The web viewer includes [Three.js r160](https://github.com/mrdoob/three.js/tree/r160). Keep [the MIT notice](robotops/web/THREE-LICENSE.txt) with the library. Source-only job snapshots omit the library.
- Python packages are resolved by `uv.lock`. The optional native extension uses `native/Cargo.lock`. The private web build uses `frontend/package-lock.json`. Installing from source obtains separate components from their suppliers.
- Optional model weights are fetched separately. The reviewed model cards for [Depth Anything V2 Small HF](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf/raw/5426e4f0f36572d16453bbda7a8389317b1bef99/README.md), [DINOv2 Base](https://huggingface.co/facebook/dinov2-base/raw/f9e44c814b77203eaa57a6bdbbd535f21ede1415/README.md) and [SigLIP 2 Base](https://huggingface.co/google/siglip2-base-patch16-224/raw/75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2/README.md) declare [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) at these revisions only. Check any other revision or variant separately.
- Before redistributing an environment, app, model, report or recording, review what it contains. Preserve upstream notices, corresponding source and replacement rights where required. A local installation does not clear a binary for redistribution.
