# Verified job lineage

RobotOps owns the job receipt, workspace runs, release pins, repository snapshots and artifact references. It works offline with the base install. No external lineage package, service or checkout is loaded.

- `robotctl lineage JOB_ID` checks a completed job and creates `lineage/receipt.json`, `refs.json` and `target.json` under that job if absent. Repeat calls compare the stored data against freshly verified evidence. A conflicting or incomplete receipt is an error. Keep the original records for investigation.
- `robotctl workspace job-lineage --json '{"job":"JOB_ID"}'` verifies without creating a receipt. Add `--machine gpu` to check the selected owner. The result lists linked project runs, their input release digests, input artifact pins and output artifact IDs and digests. Verify releases and artifacts separately for current availability and integrity.
- Set `job` on `workspace run` or enter the ID in the Projects form. A completed job with output evidence is pinned at registration. The workspace checks that pin on later lineage reads. Older runs or jobs still running at registration are marked unpinned. A manual link records the researcher's association, not proof of which files a process opened.
- Receipts use canonical JSON and SHA-256. They detect drift relative to trusted records. They do not authenticate a writer who can replace all the records. The v1 receipt identifies Python source files, configuration, external model revisions and output hashes. Verification also checks the local job plan and full source snapshot when recorded.

## Optional v1 metadata export

Existing v1 receipts remain in place. The original `robotctl lineage JOB_ID REGISTRY_URL` form pins a destination without contacting it. A local receipt can be pinned later. Once pinned, the exact target cannot be silently switched.

Only `robotctl lineage JOB_ID REGISTRY_URL --publish` sends data. Set `ROBOTOPS_REGISTRY_URL` to the same trusted URL and inject `ROBOTOPS_REGISTRY_TOKEN` through the publishing process's environment. Legacy client configuration and token variables are no longer read. Use HTTPS outside loopback. Credentials in URLs, redirects and unverified response IDs are rejected. No job, UI or MCP request publishes automatically.

The v1 endpoints receive file names, sizes and hashes, job metadata, provider identifiers and model revisions. Review the receipt and references for sensitive metadata before publishing. File contents, local workspace links and datasets are not uploaded. A network failure can occur after partial registration. Retry only the same verified receipt against the same trusted registry.
