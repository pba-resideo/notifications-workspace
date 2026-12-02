---
name: triage-defect-details
description: Extracts device, date, environment, user and notification type or template from a notification bug report.
---

Given a bug report, extract:
- **Device** (ID/MAC address)
- **Date & Time** (calendar date and time, with timezone if present)
- **Environment**
- **User**
- **Notification type or template name**

Read the whole ticket (description and all comments) before answering.

Output exactly these five fields and nothing else, in this format:
- **Device:** <value>
- **Date & Time:** <value>
- **Environment:** <value>
- **User:** <value>
- **Notification type or template name:** <value>

Rules:
- Each value is a single word or token (for example `PROD`, `48A2E6D02F57`, `fact2prod@gmail.com`, `Arm/Disarm`). No parentheses, notes, lists, explanations, hypotheses, candidates, sources, or caveats. The Date & Time value is the one exception: it combines date, time and timezone in one token string, e.g. `2026-10-16 17:50-18:15 IST`.
- If the ticket has several conflicting values, use the one in the ticket description.
- Date & Time must include both the calendar date (with year if given) and the time (with timezone if given), as mentioned for the issue in the description or comments. Combine them from different places in the ticket if needed. If only one part is mentioned, give that part and write `Unknown` for the other, e.g. `2026-10-16 Unknown` or `Unknown 17:50-18:15 IST`. Output only `Unknown` if neither is mentioned.
- Only use values the ticket states verbatim. If a value is not in the ticket, output `Unknown`. Never guess or infer (for example, do not derive template names from log filters).
- Your entire response is the five lines above and nothing else.
