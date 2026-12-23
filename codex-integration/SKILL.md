---
name: switch
description: Switch or list saved Codex CLI accounts via codex-switch. Use when the user asks to switch accounts, check saved accounts, or save the current account.
---

# Codex Account Switcher (`codex-switch`)

Use the `codex-switch` CLI to manage saved Codex accounts in `~/.codex/accounts/`.

## Workflow

1. To list saved accounts and see which is active, run:
   `codex-switch list`
2. To show the current active account, run:
   `codex-switch current`
3. To save the current account under a label, run:
   `codex-switch save <name>`
4. To switch to a saved account `<name>`, run:
   `codex-switch use <name>`
   Then tell the user to exit Codex (`/quit` or `Ctrl+C`) and run `codex resume --last` (or run `cs` in terminal for the interactive `fzf` picker window) so the running Codex process loads the new `auth.json`.

Never read or print raw tokens from `~/.codex/auth.json` or `~/.codex/accounts/*.json`.
