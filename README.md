# pirten-autopilot

Run isolated Codex CLI workers from a local Python process. The scheduler limits concurrent tasks, checks each workspace, optionally requests a read-only review, and polls workflow runs on the host. Python 3.12+ is the supported runtime. All runtime imports come from the standard library. The project is distributed under the MIT license.

## Start locally

From a source checkout on a POSIX host, run these offline checks.

```sh
export PYTHONPATH=src
python3 -m pirten_autopilot validate config.example.json
python3 -m pirten_autopilot audit .
python3 -m unittest discover -s tests -v
```

The example is a template. Before running tasks, copy it to a local configuration, create the workspace, and replace `codex-worker` with a trusted isolation wrapper implementing the interface below. Configuration validation permits directories that have yet to be created. Each workspace must exist at run time. The wrapper and any programs you configure are external tools.

```sh
python3 -m pirten_autopilot run local.json
python3 -m pirten_autopilot status local.json --json
python3 -m pirten_autopilot inspect-state .pirten-tmp/sample
```

Installation from this project also exposes the `pirten-autopilot` command. Use only trusted local configurations. Verification and upload commands run with the host user's permissions.

## Configuration

Paths in configuration fields resolve from the configuration file's directory. Use separate, nonoverlapping workspaces, state directories, and a log directory. Avoid symbolic links, parent path components, and reserved device names. Task names and container identities must be unique, including the generated reviewer identities.

| Field | Meaning |
| --- | --- |
| `runner` | Executable name, file path or nonempty argv array. Extra arguments in the array are passed through unchanged. Use absolute paths for wrapper scripts. |
| `default_flags` | Optional list drawn from `--no-ws`, `--mount-toolchains`, `--with-gha-mcp`, `--easytier`. |
| `max_concurrent_workers` | Integer from 1 to 32. The default is 1. A task alternates its two workers sequentially. |
| `log_dir` | Defaults to `.pirten-logs`. Each task gets a subdirectory containing `status.json` and `turns.jsonl`. |
| `tasks` | Nonempty list with `id`, `workspace`, `state_dir`, `container_id`, and exactly one of `goal` or `goal_file`. |
| `effort` | Optional per-task `low`, `medium` or `high`. Omit it to keep the runner default. |
| `local_verify_cmds` | Per-task list of argv arrays run in the workspace. A nonzero exit feeds a short diagnostic back to the coder. |
| `enable_reviewer`, `max_review_cycles` | Optional per-task review. Defaults are false and 4. |
| `min_turns`, `wrap_up_turns`, `hard_cap_turns` | Per-task defaults are 25, 72 and 100. |
| `turn_timeout_sec`, `max_retries` | Per-task defaults are 1800 seconds and 4 additional attempts. |

Keep secrets out of goals, command arguments, configuration values and workspace files. Only metadata goes into the scheduler logs. The wrapper controls its own state and rollout files. Use SIGINT or SIGTERM to cancel queued work and stop active children. On POSIX the launcher signals the child process group. On Windows it terminates the direct child. The wrapper must clean up its containers.

## Worker interface and acceptance

The runner receives the default flags followed by one of these argument lists. New sessions use `--exec`. Resumed sessions take the thread ID and the new prompt after `--resume`. Each prompt is one argument, including any spaces and line breaks.

```text
--workspace DIR --state-dir DIR --container-id ID --json [--effort LEVEL] --exec TEXT
--workspace DIR --state-dir DIR --container-id ID --json [--effort LEVEL] --resume THREAD TEXT
```

The wrapper must mount the coder workspace read-write, restrict access to the specified state directory, and implement `--readonly-workspace` for the reviewer. The reviewer gets a separate state directory and container with the suffix `-review`. The scheduler omits `--with-gha-mcp` for that role. The wrapper must deny the reviewer write-capable CI access. Never grant untrusted processes unrestricted access to the host.

Emit newline-delimited JSON on standard output. Each new worker must report a `thread_id`. A typical response looks like this.

```jsonl
{"type":"thread.started","thread_id":"sample-thread"}
{"type":"item.completed","item":{"type":"agent_message","text":"{\"accepted\":true,\"more_work\":false}"}}
{"type":"turn.completed"}
```

A successful coder exit defaults to acceptance subject to local checks, audit, CI and any required review. Return an agent message containing JSON with `accepted` set to false to request another turn. When acceptance passes with `more_work` set to true, the scheduler continues to the minimum budget. It can finish earlier with an empty queue. The reviewer returns a single strict JSON object as its final message.

```json
{"verdict":"revise","blockers":["Cover the empty input."],"warnings":[],"security_ok":true,"license_ok":true}
```

Approval requires `approve`, no blockers and both checks true. Revision resumes the original coder thread. Transient 502, 503, 429 and stream disconnect errors use exponential backoff with jitter and resume the reported thread. Each launch, including a retry, checks the combined budget first.

The guard reads `thread_history_1.sqlite` with SQLite URI read-only mode. It counts user and agent messages, command executions, file changes, MCP calls and turn statuses. It supports normalized turn and item tables and JSON-encoded turns. Add `--thread-id ID` to inspect a single thread. Scheduling counts both worker directories and keeps an in-memory minimum of one unit per launch when history is missing or delayed. The check controls launches. A single running worker may emit multiple events before the next check.

At the wrap threshold or after acceptance the coder receives one wrap-up request covering `VALIDATION.md`, `HANDOFF.md` and `ci_release_branch`. An unfinished task remains incomplete after wrap-up. No further worker starts once the cap is reached. The run command exits nonzero unless every task completes.

## Optional CI bridge

Set `ci_workflow` on the task to a workflow filename. Configure a top-level `ci` object with `endpoint` and one of `token_env` (an environment variable name) or `token_file` (a file outside all workspaces, logs and state). Prefer HTTPS. Plain HTTP is allowed for localhost, loopback addresses and literal private IP addresses, including local Docker bridges. Use it only on trusted networks. Omit embedded credentials, query strings and fragments. Optional `poll_sec` and `timeout_sec` default to 10 and 1800 seconds. The bridge must accept JSON-RPC `tools/call` requests. The watcher accepts plain JSON and server-sent events (SSE) over Streamable HTTP.

The watcher records the latest run before each coder attempt and waits for a newer run on the bridge's isolated branch. Configure the coder to cause a new run when CI is required. The host only lists runs, polls status, lists artifacts and fetches bounded failure logs. Polling consumes no worker calls. The scheduler passes a short scrubbed failure digest back to the coder.

## Audit and archive

Run `python3 -m pirten_autopilot audit WORKSPACE STATE` before a push, or use the command in a pre-push hook. The audit recursively checks files except Git metadata and Python bytecode caches. Findings identify a file ordinal in sorted traversal, a line and a rule. Matched content stays private. Detection is heuristic. Review sensitive data separately.

Stop workers before archiving. Supply a dedicated snapshot directory and the corresponding task logs.

```sh
python3 -m pirten_autopilot archive .pirten-tmp/sample \
  --logs .pirten-logs/sample --output snapshots
```

Archive creation audits selected files, excludes `.tmp`, `tmp`, `thread-writer-locks`, `lock`, `.lock`, `*.lock` and `*.lck` at every depth, checks the gzip trailer and tar entries, and compares per-file SHA-256 hashes. Each successful operation updates `INDEX.md` and `MANIFEST.json`. To upload, add `--upload-argv '["snapshot-uploader","{archive}"]'`. The optional `{sha256}` placeholder expands to the archive digest.

Use a trusted uploader that verifies the remote object, exits successfully and writes a JSON object with the remote SHA-256 in its `sha256` field. The receipt is the host's evidence of remote verification. **Only add `--prune` to remove the archived input files.** It requires a matching receipt and fresh checks of the archive and all inputs. The compressed archive, indices, excluded files and new files remain local.

## Offline CI

The workflow runs compilation, unit tests, validation and audit on Linux, macOS Intel and Windows with Python 3.11 and 3.12. Python 3.11 is an additional source compatibility check. The tests use synthetic subprocesses, temporary SQLite databases and a loopback HTTP server. They require no live Codex or CI service.
