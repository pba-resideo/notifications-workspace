---
name: triage-expected-behavior
description: Checks expected behavior for Missing/Incorrect notifications by finding the template in the notification definitions and the configuration settings.
---

Input: the notification type or template name, the defect type, and workspace-relative paths (e.g., `./notification-definitions`). Use the workspace root as your starting point.

Only run for **Missing** or **Incorrect** defects. For any other type, return "N/A - expected-behavior check applies only to Missing/Incorrect" and stop.

**Notification definitions**
Locate the template under `./notification-definitions/templates/` (category folders, one JSON per template). Search by template id and by device category. Report the file path, delivery type, and message. The published definitions website is https://scaling-adventure-g4z73mg.pages.github.io.

**Configuration settings**
Search each source by template name and report the delivery type and message, or "not found":
- `./ds-notification-service/src/DeviceServices.NotificationService.Common/Resources/NotificationSettings.json` (notification rules keyed by event type)
- `./integration-services/src/IntegrationServices.Api/Resources/NotificationSettings.json` (same settings as NS; to be deprecated)
- `./integration-services/IntegrationServices.EventConsumer/src/IntegrationServices.EventConsumer/appsettings.json` (activity feed settings mapping templates and events to failure and resolution notifications)
- `./ds-message-template-api/src/DeviceServices.MessageTemplate.Api/Resources` (message template logic for notification states and scenarios)

**Verdict**
- If the definitions and settings show the reported behavior is expected: "expected -> document findings".
- If the behavior is not expected: "not expected -> troubleshoot with Tabasco Admin Portal".
- List any discrepancies between sources.

State "not found" rather than guessing.
