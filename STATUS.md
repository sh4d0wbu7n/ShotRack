# ShotRack

## In development · [PR #8](https://github.com/sh4d0wbu7n/ShotRack/pull/8) · Hyper-V project manager

- 2026-12-17 — Branch `codex/shotrack-project-manager` adds [host-side project selection](docs/VM-PROJEKTE.md) through `START_SHOTRACK_SERVER.cmd`. The user chooses each existing database, including newly created desktop projects. The manager starts offline. Each alias can be disabled or shared for reading, writing or writing with imports. Private settings under `.local` stay out of version control. The demo remains separate.
- The host reuses the established TLS and token credentials. The VM stages imports in a shared subfolder per alias. A repeat `import_take` call creates a new take. No pipeline automation or changes to the released archive.
- 2026-12-17 — Metadata, preview, original, editing and import access are now independent. Old grants are preserved without enabling media retrieval. The manager adds `get_thumbnail`, `get_media`, `get_workflow` and `get_video_frames`. Frames use host FFmpeg. Guest copies carry a SHA-256 digest and expire after 24 hours by default. Keep the private ledger under `.local`. Cleanup runs at manager startup and every minute while open, including when the server is stopped. Revoking a grant leaves previous copies on their original schedule.
- Validation on Windows in the project .venv — 47 tests passed. This includes Qt lifecycle and rights changes, TLS over loopback, project isolation, 3/4-digit scene imports, WAL and pending-work checks, escaped UNC strings and a native Windows extended local path. The Python windowed interpreter also opened and closed the manager and passed the loopback import test.
- Follow-up validation — all 57 tests passed on Windows in the project .venv, including independent access, all four retrieval tools via TLS loopback, JPEG and PNG frame checks, concurrent copies, expiry, retry and recovery. The windowed interpreter passed the updated TLS and restart tests. In a separate real-time check the open manager removed a one-minute copy after 60 seconds and preserved an unrelated file and the source.
- Pending manual test by the user — follow the [VM checklist](docs/VM-PROJEKTE.md#gemeinsamer-test-mit-einer-projektkopie) on a disposable project copy. Verify mapped NAS access separately. Windows UNC parsing tests do not establish SMB locking or durability. Prefer a local working copy. See the [SQLite network guidance](https://www.sqlite.org/useovernet.html).

## Released 0.2.0

[ShotRack v0.2.0](https://github.com/sh4d0wbu7n/ShotRack/releases/tag/v0.2.0) brings together the milestones below. It builds on v0.0.8 (f5bbcbc) through [PR #7](https://github.com/sh4d0wbu7n/ShotRack/pull/7) and implements [request #6](https://github.com/sh4d0wbu7n/ShotRack/issues/6).

| Planned milestone | Implemented |
| --- | --- |
| 0.0.9 | Compensating file operations, protected paths, grouped exports, isolated GUI state and drafts |
| 0.1.0 | Headless JSON commands, SQLite read-only access and diagnostics |
| 0.1.1 | Read-only MCP via stdio and restricted HTTPS |
| 0.1.2 | Project-scoped opt-in writes, import inbox, conflict detection, automatic refresh |
| 0.2.0 | Batch shots and media import, background export, thumbnail loading on demand, SQL improvements |

## Validation and handoff

- 2026-12-15 on Windows, repository .venv with Python 3.12. All 36 tests passed including 0.0.7 projects, actual Windows locks, concurrent writers, refused delete on concurrent import, Qt workers, SDK stdio and TLS loopback. Rating, asset refresh and full refresh needed 2, 1 and 11 SELECTs for a 500-take fixture.
- [CLI and project access](docs/CODEX.md). The GUI package is independent of the optional MCP installation. The VM demo is isolated under ignored `.local/vm` in the working checkout, with the service off by default. Keep the token and private key out of Git and logs.
- 2026-12-17 — the user confirmed the [Hyper-V guest read test](docs/HYPER-V.md) with Windows and Python 3.12.10. HTTPS and token authentication succeeded. The server advertised seven read tools. The guest ran list_projects, list_shots and diagnose. Project demo had writes and imports disabled, scene 1 contained shot 10, and integrity was OK with no missing or invalid media, foreign-key errors or pending changes.
- 2026-12-17 — the user also confirmed the Codex Desktop MCP read test in the Hyper-V guest. Desktop returned project demo, scene 1 and shot 10 with a clean diagnosis. Writes and imports were disabled. A separate host-side configuration check confirmed that only demo would be writable with the optional flag.
- 2026-12-17 — the guest created shot 25 (ID 2, VM-Test) in demo scene 1. The user confirmed automatic refresh in the host GUI. A read-only host check confirmed shots 10 and 25, no takes in shot 25, and clean diagnostics. On an isolated copy, local MCP calls rejected duplicate number 25 and imported sample.png as take 1 with matching file bytes, thumbnail and metadata.
- 2026-12-17 — Codex Desktop in the guest triggered an import of sample.png from the host inbox. Read-only host verification found exactly one take (ID 2, take 1) in shot 25 including the bin. The 128×72 PNG matched the source byte for byte, the 320×180 JPEG matched the reference preview, and metadata, media paths and diagnostics passed.
- 2026-12-17 — **Hyper-V demo checks passed.** The guest reported `Error executing tool create_shot: Duplicate number or invalid reference` for a second attempt at shot 25. A read-only host check confirmed exactly shots 10 and 25, the original shot description, one unchanged take with matching ID, timestamp, metadata, PNG digest and preview, and clean diagnostics.
- **Windows release** — extract the complete `ShotRack-0.2.0-windows-portable.zip` archive. Launch `ShotRack-0.2.0.exe` with its `_internal` folder beside it. The CLI and optional MCP server use the source checkout. The release tag identifies the merge commit of PR #7.
- **Handoff** — the user controls the foreground demo server. Stop it or restart it read-only after testing. Do not configure Hyper-V, global Codex settings or Windows Firewall on the user's behalf without a new instruction.
- On unexpected termination, inspect `.shotrack-work` and diagnostics before editing. Interrupted operations need manual reconciliation. Generation pipeline integrations remain out of scope.
