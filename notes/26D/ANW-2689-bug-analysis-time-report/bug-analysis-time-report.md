# Bug analysis time report (v2, Excel)

Measures how much time the Alarm & Notification (A&N) team spends on bug triage, and is built to be re-run after triage automation ships so the results can be compared. This is the living document for the report: update it whenever the script or workbook changes.

- Script: `scripts/bug_analysis_excel_report.py` (Python 3.12, `openpyxl`; standalone)
- Output: `reports/bug-analysis/bug-analysis-time-report.xlsx`, filled in place. Sheets: `Bug Time Analysis` (five tables) and `Charts` (seven charts, rebuilt on each run).
- No capping is applied.

## Data model

| Concept | How it appears in Jira |
|---|---|
| Bug | ANW issue type **Defect** (id 10337). The `Bug` issue type is used by other projects (PCS, MW) and is not queried. |
| Triage task | ANW **Task** titled `Triage ANW-N: <defect summary>`, created by automation when a defect is moved into the `Triage` sprint. Older manual tasks are titled `Bug Triage: ...`. |
| Defect to triage link | `Cause` link ("defect is caused by triage task"), plus the key in the task summary. Manual tasks may link to MW or PCS bugs instead. |
| Working status | Triage tasks use **Dev In Progress**, not `In Progress`. |

Queries (`{since}` defaults to `2026-01-01`):

```
project = ANW AND issuetype = Defect AND updated >= "{since}"            (table 1; also catches older defects moved in this year)
project = ANW AND issuetype = Task AND (summary ~ "Triage" OR summary ~ "Bug Triage") AND created >= "{since}"   (tables 2 and 3)
```

## Workbook layout (`Bug Time Analysis`)

**Table 1 (rows 1-15): defects by month reported to ANW.** Column A holds hand-added labels ("Attribute" in A1, A22, "Description" in A2, A23, "Hours spent table" in A62) that the script leaves alone. Columns D-I are counted in the month the defect was reported, so they are subsets of the C cohort. K is a subset of C too: defects moved out of ANW join C in their created month. Footnotes [1]-[5] for table 1 are in rows 16-20 (blank row 21); the headers in row 2 carry the matching bracketed numbers. Each table has its own footnotes under it, kept to the less obvious points. Tables are separated by blank (unfilled) rows; each title row (1, 22, 41, 61, 78) is shaded across columns A-C (the merged title cell carries the same shade). The script does not touch these separators or the A/B shading.

| Col | Meaning |
|---|---|
| C | Reported to ANW: first move into ANW if the defect was created elsewhere, else created date. Includes the defects later moved out of ANW (in their created month) |
| D | Minimum criteria met: the defect gives an environment, a device and a date/time (rule below); a subset of C |
| E | % minimum criteria met = D / C |
| F | Moved into ANW from another project (originally created elsewhere); a subset of C |
| G | Added to ANW sprint (triage or PI): added at any time to the ANW `Triage` sprint or a numbered ANW PI sprint (e.g. `PI 26-A.1`, `A&N 25C.3`, `26B.3 (40)`). A defect in both counts once; a subset of C |
| H | Moved to closed/done (status Done with a resolution date); a subset of C |
| I | Bugs resulting in a code change: defects in C with at least one merged pull request in `ds-message-template-api` or `ds-notification-service` (Jira development panel, any date; set in `CODE_CHANGE_REPOS`); a subset of C |
| J | % of bugs resulting in a code change = I / C |
| K | Moved out of ANW to another project's backlog (originally created in ANW); a subset of C |
| L | % moved out of ANW (moved out / reported to ANW) = K / C |
| M | % not moved (stayed in ANW) = 100% - % moved out = 1 - L |

Row 15 is the total (SUM formulas; E, J, L and M recomputed from totals). I only sees pull requests that carry the ANW key (branch, title or commit), so it is a lower bound; fixes tracked under another key are not counted. Only merged PRs in those two repos count; PRs in other repos (integration-services, notification-definitions, deploy or config repos, mobile apps) are ignored, and a merged PR may be a test or doc change rather than a product fix.

**Minimum criteria met (D).** A defect counts only when all three are present, read from the description, title and labels (strict rule):

- Environment: a filled-in `Env:` / `Environment:` line in the description naming an environment (stage, prod, QA, UAT, dev, F59...), or an environment word in the title (e.g. `[FA][Stage]`) or labels (e.g. `F59Next_...`). The label `ExistingInProd` is ignored because it says where else the bug exists, not where it was seen.
- Device: a MAC address (12 hex characters, with or without separators) in the description, title or labels.
- Date/time: a filled-in `Date`, `Time`, `Timestamp`, `Date & Time of Issue Identified` (or similar) line in the description holding a date or time, or an unambiguous date/time in the title or labels (version strings such as `FA_2.25.0` do not count).

Blank template lines (`MAC ID:` with nothing after it) do not count. This is a text heuristic: a defect that states the information in a free-form sentence can be missed. Comments are not read.

**Tables 2 and 3: measured active days (12 hours = 1 day).** Two stacked tables share columns C-G, each with a title row, a header row, 12 month rows, a total row and its own footnotes, separated by blank rows: table 2 (items moved out of ANW, title row 22, header 23, months 24-35, total 36, footnotes 37-39, blank row 40) and table 3 (defects with code change, title row 41, header 42, months 43-54, total 55, footnotes 56-59, blank row 60). Counts are reported for the month the defect was opened (table 2) or the month work first started (table 3). The total row is the SUM of the count and day columns, the average recomputed from totals, and the median across every defect of the year (static value from the script). Measured, no assumed days. Headers carry a bracketed number that matches a footnote under their table. Total days cover all seven days of the week; weekday days are the Mon-Fri part.

- **Time rule (defects with code change):** a defect's days are the completed In Progress / Dev In Progress periods of the defect plus those of every triage task linked to it ("linked" = a Cause/issue link on the task, or its key named in the task summary). Overlaps count once and open periods are ignored. A defect that was never In Progress counts with 0 days, which lowers the average and median. Some defects show 0 days when their active period was only seconds long.
- **Columns (both parts):** C items [1], D total days [2], E weekday days [3], F average total days per item [4] = D / C, G median total days per item [5].
- **Table 3 - defects with code change (rows 41-55; column C header "defects worked on"):** title row 41, header row 42, month rows 43-54, total row 55, footnotes rows 56-59. It is exactly the set of defects counted in table 1 column I (in the table 1 cohort and with a merged PR in `ds-message-template-api` or `ds-notification-service`), so its total matches I (42). Each defect is counted once, in the month work first started: the earliest In Progress / Dev In Progress of the defect or its linked triage tasks. A defect never In Progress uses its resolved month, or its reported-to-ANW month when unresolved (2 defects, both unresolved at the time of the run). Its days move with it, so monthly counts can differ from column I, which stays on the reported month. Triage tasks are not separate items; their time is added to the defect they link to. The average and median include defects with no completed time (2 defects with 0 days); this is stated in footnote [4].
- **Table 2 - items moved out of ANW (subset of table 1 column K) (rows 22-36; column C header "number of defects"):** title row 22, header row 23, month rows 24-35, total row 36, footnotes rows 37-39. These are the defects counted in table 1 column K (originally created in ANW, moved out and stayed out), so the counts match column K. Unlike defects with code change, the days run from the moment the defect was opened (created) until it was moved out of ANW, all seven days, whether or not it was ever In Progress. A defect is counted in the month it was opened, as in column K. Triage tasks are not part of this table. Weekday days are the Mon-Fri part of that span.

**Table 4 (rows 61-76): assumed days.** Title row 61 ("Estimated effort for defects with code change", merged C61:F61), header row 62, month rows 63-74, total row 75, footnote "[1] 2 points = 1 day (12 hours)" in C76, blank row 77. Columns: defects with a code change (formula = table 3 "defects worked on" column C (rows 43-54) for the same month, so all 42 defects of table 1 column I, whether or not they were worked), story points per item (2), total points, assumed total days [1] (2 points = 1 day per item), with totals in row 75.

**Table 5 (rows 78-94): velocity.** Title row 78 ("Velocity (Stories and Tasks plus bug points)", merged C78:F78), header row 79, month rows 80-91, total row 92, footnotes rows 93-94, styled like table 4. Columns: velocity for the month [1] (Jira `Story Points`, field `customfield_10023`, of ANW Stories and Tasks resolved in the month by resolution date; unpointed counts as 0; Defects and any Task with "Triage" in the summary are excluded; fetched live with `VELOCITY_JQL`), bug points [2] (= table 4 total points, column E, so 2 points per defect with a code change in the month work started; Jira points on Defects are not used), total velocity (= velocity for the month + bug points), bug velocity % (= bug points / total velocity). The velocity for the month is counted by resolution month while bug points follow the start month. Velocity figures change as Jira changes (issues moved or re-resolved).

## How it works

1. Fetches defects and triage tasks through the Jira REST API with the changelog expanded, with retries on truncated responses, timeouts, 429 and 5xx.
2. Reported-to-ANW date comes from the project-change history. Sprint adds come from Sprint changelog entries on board 420; a defect created straight into a sprint falls back to its created date.
3. Moved-out defects are found by taking ANW key numbers missing from the ANW query and resolving each through Jira's old-key redirect. A key counts if it now lives in another project, is a Defect/Bug, and its first project change was out of ANW.
4. Rewrites table 1 (code-change lookup through the Jira dev-status API, one to two calls per defect), tables 2-5 data/headers and all footnotes on `Bug Time Analysis`, then deletes and rebuilds the `Charts` sheet. Assumed days (table 4) come only from the count of defects with a code change.

## Charts sheet

Rebuilt on every run from the table ranges (months in B3:B14, B24:B35 (table 2, moved out), B43:B54 (table 3, code change), B63:B74 (table 4)). Formula-based series (percentages, table 2 total days) show once Excel calculates the file.

| Chart | Series |
|---|---|
| Table 1 - defects reported and outcomes (clustered column) | C, G, H |
| Table 1 - % moved out vs not moved (line) | L, M |
| Table 1 - moved into vs out of ANW (column) | F, K |
| Tables 2 and 3 - total days and defects (stacked column plus line on a secondary axis) | table 3 D (rows 43-54) and table 2 D (rows 24-35) (total days), table 3 C and table 2 C (defects) |
| Table 4 - assumed days (column) | F |
| Assumed vs measured days (clustered column) | table 4 F, table 3 D (total days) |
| Tables 2 and 3 - average vs median total days per item, (line) | code change and moved out, F and G |

Note: table 4 and table 3 (defects with code change) both count the 42 defects by the month work first started, so the comparison chart lines up month by month. Table 1 column I counts the same defects by the reported month.

## Running it

Requires `JIRA_EMAIL` and `JIRA_API_TOKEN` environment variables (Atlassian API token). Never commit them. Close the workbook in Excel first (otherwise a PermissionError is raised). A run takes a few minutes.

```powershell
python scripts\bug_analysis_excel_report.py
python scripts\bug_analysis_excel_report.py --since 2026-01-01 --xlsx reports\bug-analysis\bug-analysis-time-report.xlsx
```

The script hardcodes the row positions above; if rows are inserted or deleted in the workbook, update the script (the layout was last shifted when per-table footnotes were added).

## Findings and caveats

These are the things that most affect how the numbers should be read.

- **Jira has no effort data.** Logged work and estimates are empty, so days are an assumption: each defect with a code change = 2 points = 1 day (12 h). Measured days in tables 2 and 3 are wall-clock (include nights, weekends and waiting) and overstate effort.
- **Tables 2 and 3 are measured, not assumed.** Completed periods only; holidays are not excluded; empty cells mean no qualifying items that month. Sprints come from board 420 (`Triage` and numbered PI sprints).
- **Closed/done is not "fixed".** G means status Done with a resolution date; the Jira resolution name is empty, so fixes cannot be told apart from other outcomes.
- **Closed can exceed the sprint column.** Some defects are worked from the ANW backlog with no sprint, so G can be larger than F in a month.
- **% moved out is K / C and K is a subset of C**: the moved-out defects are added to C in their created month (and evaluated for D, G, H), so C no longer matches the Confluence page.
- **Code change (I) covers only defects still in ANW.** The Jira development panel returns 403 for moved-out defects (they now live in other projects), so they are not evaluated for I. Closed (H) for them uses status "Done" in their new project, which is approximate.
- **Moved-out count may be slightly low.** Keys that return 404 are skipped and defects from before the scanned key range are missed.
- **Open work is not counted.** Table 3 omits open In Progress periods (including those of linked triage tasks), so defects still being worked show less time.
- **Results change as Jira changes.** Re-running later includes new defects and closures, so compare like-for-like periods with `--since`.

## Re-measuring after automation

1. Re-run the script over a comparable period after automation is in place, keeping the same assumptions (2 points = 1 day).
2. Compare: defects with a code change per month, assumed days, % moved out of ANW, closed vs reported, and table 2 and 3 cycle times.
3. If automation changes the triage workflow, sprint names or status names, update the script constants, otherwise the numbers are not comparable.
