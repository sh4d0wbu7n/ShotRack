# ShotRack

## Start and handoff
Read STATUS.md, then check git status, the current branch, recent commits and the associated GitHub issue or PR. Update STATUS.md with each milestone, outstanding work, tests and limitations. Preserve local changes. Keep this project self-contained. No changes to the host configuration, other repositories or live ShotRack projects during development. Pipeline integrations require a separate decision.

## Development
- Windows base Python is `C:\venv\python3_12_10\python.exe`. Create a project-local .venv before installing packages. Activate .venv for each session, tell the user which environment is in use, and invoke its interpreter explicitly. If activation scripts are missing, set VIRTUAL_ENV and prepend its Scripts directory to PATH for the process.
- Put temporary files and caches in .tmp under this repository. Use offscreen Qt and isolated test projects. Never open the user's last project from tests. Keep keys, tokens and project data out of Git.
- For Hyper-V project sharing read docs/VM-PROJEKTE.md. Keep the manager catalog (.local/shares.json) separate from the demo (.local/vm). Never enumerate NAS projects, start the real listener, populate a shared inbox or change active permissions during development. Test with temporary roots, synthetic credentials and loopback. The user performs the real VM checks.
- Run `.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v`. Keep 0.0.7 three-digit scenes and 0.0.8 four-digit scenes compatible. Keep the GUI independent of optional server dependencies.
- For GitHub use `C:\Program Files\GitHub CLI\gh.exe`, including gh api when needed. Inspect first. Use the Windows keyring outside the sandbox with scoped approval if authentication fails inside. Never print tokens. Track work in local Git and a draft PR. Ask before merging, deleting branches or repositories, publishing releases or changing repository settings.
- For AgentMail always load agentmail and mailen-wie-nico. Use German unless instructed otherwise. Look up contacts in Google Drive "ChatGPT Kontakte". Preview the full email, obtain explicit approval before sending and set the exact mandatory Reply-To from the user’s AgentMail policy. Never append a signature. Stop and inform the user if a requirement cannot be met.
