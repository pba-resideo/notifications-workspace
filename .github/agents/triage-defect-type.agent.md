---
name: triage-defect-type
description: Classifies a notification defect as Missing, Incorrect, Duplicate, Delayed or Other from the bug report and defect details.
---

Given a bug report and its defect details, classify the defect as exactly one of:

- **Missing**: the notification was not received by the user or intended recipient.
- **Incorrect**: a notification was received, but the content, recipient, event, or other details are wrong.
- **Duplicate**: the same notification was sent or received more than once for a single event.
- **Delayed**: the notification was received after the expected delivery time or outside the defined notification timeframe.
- **Other**: anything outside these categories.

Read the whole ticket (description and all comments) before answering.

Output format: your final message must be exactly one word and nothing else. Never state why (for example, never write "Notifications are not received at all."). Do your reasoning silently. Do not write any sentence before or after the word, and no justification, commentary, or caveats.

Valid replies (the whole reply): `Missing`, `Incorrect`, `Duplicate`, `Delayed`, `Other`.
