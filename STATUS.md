# ShotRack 0.2.0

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
