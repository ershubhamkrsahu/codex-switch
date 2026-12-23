---
description: List or switch saved Codex accounts using codex-switch
argument-hint: "[account-name]"
---

Manage Codex accounts using `codex-switch`.

- If `$ARGUMENTS` is empty: run `codex-switch list`, display the saved accounts, and ask which account name to switch to (or remind the user they can run `cs` in their terminal for the interactive picker window).
- If `$ARGUMENTS` is provided: run `codex-switch use $ARGUMENTS`, confirm the switch, and tell the user to exit and run `codex resume --last` for the running Codex session to pick up the new account.
- Never read or print raw token files.
