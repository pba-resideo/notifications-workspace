# notifications-workspace

Notifications workspace.

## Sibling repos

The repos listed in `scripts/sync_repos.py` are cloned as top-level directories and gitignored here; each remains an independent git repo.

```sh
scripts/sync_repos.py                          # clone missing, fast-forward all to primary branch
scripts/sync_repos.py ds-notification-service  # just one
```

Existing repos with local changes are stashed (`git stash list`) and switched to their primary branch before fast-forwarding.

## Bug triage

An orchestrator agent runs a 3-step triage using sub-agents: defect details and defect type run in parallel, then the template/settings check runs only for Missing or Incorrect defects. Agents live in `.github/agents/`:

| Agent | Role |
|---|---|
| `triage-orchestrator` | Fetches the Jira bug, dispatches sub-agents, writes findings and next steps |
| `triage-defect-details` | Extracts device, date & time, environment, user, notification type or template name |
| `triage-defect-type` | Classifies the defect as Missing, Incorrect, Duplicate, Delayed or Other |
| `triage-expected-behavior` | Checks expected behavior: finds the template in `notification-definitions` and compares it with NS, RIS and message-template API settings; returns an expected / not expected verdict. Skipped for Duplicate, Delayed and Other |

**Prerequisites**
- GitHub Copilot CLI with the Atlassian MCP server connected (to read Jira tickets).
- Local clones of `notification-definitions`, `ds-notification-service`, `integration-services` and `ds-message-template-api` at the workspace root (run `scripts/sync_repos.py`). The definitions website is login-protected and not readable by agents.
- A Jira ticket that states the device, date and notification type; the agents have no other source for them. Missing values are reported as `Unknown` and listed under Open questions.

**Run** (from the repository root, in Copilot CLI)

```
/agent triage-orchestrator
```

Then give it a Jira bug key, for example: `Triage ANW-1234`.

**Output:** a markdown file in `triage-output/` named `triage-<bug-id>-<yyyyMMdd-HHmm>.md` (the folder is gitignored), with sections for Defect details, Defect type, Expected behavior (definitions and settings), Next steps, Open questions, plus a findings table (Tabasco, Mobile Log Analyzer and Elastic left blank).