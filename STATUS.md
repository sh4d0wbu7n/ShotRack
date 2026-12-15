# ShotRack status

Branch `codex/shotrack-0.2.0` starts from v0.0.8 (f5bbcbc). The Codex request is [#6](https://github.com/sh4d0wbu7n/ShotRack/issues/6). No merge or release authorized.

- Baseline saved. Old packages, disposable media fixtures and build outputs removed. Local .venv and user preferences preserved.
- [Draft PR #7](https://github.com/sh4d0wbu7n/ShotRack/pull/7). File compensation, protected paths, grouped exports, UI isolation, optimistic edits, change polling and batch import implemented. 24 tests passing including real Windows file locks. With 500 takes rating, asset refresh and full refresh needed 2, 1 and 11 SELECTs.
- CLI, MCP stdio and restricted HTTPS implemented. Eight automation tests pass, including the real SDK, TLS loopback and concurrent writers. VM demo under ignored .local/vm, server off. Guest not yet tested.
- Next: finish thumbnail loading, packaging, operational docs and final validation.
- The user will run the guest-side Hyper-V check. Do not configure Hyper-V or Windows Firewall. Generation pipelines are out of scope.
