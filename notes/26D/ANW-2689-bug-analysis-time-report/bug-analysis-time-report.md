# Bug analysis time report (v2, Excel)

Measures how much time the Alarm & Notification (A&N) team spends on bug triage, and is built to be re-run after triage automation ships so the results can be compared. This is the living document for the report: update it whenever the script or workbook changes.

- Script: `scripts/bug_analysis_excel_report.py` (Python 3.12, `openpyxl`; standalone)
- Output: `reports/bug-analysis/bug-analysis-time-report.xlsx`, filled in place. Sheets: `Bug Time Analysis` (three tables) and `Charts` (seven charts, rebuilt on each run).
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

**Table 1 (rows 1-15): defects by month reported to ANW.** Columns D-H are counted in the month the defect was reported, so they are subsets of the C cohort (J is the exception).

| Col | Meaning |
|---|---|
| C | Reported to ANW: first move into ANW if the defect was created elsewhere, else created date |
| D | Minimum criteria met: the defect gives an environment, a device and a date/time (rule below); a subset of C |
| E | Moved into ANW from another project (originally created elsewhere); a subset of C |
| F | Added to ANW sprint (triage or PI): added at any time to the ANW `Triage` sprint or a numbered ANW PI sprint (e.g. `PI 26-A.1`, `A&N 25C.3`, `26B.3 (40)`). A defect in both counts once; a subset of C |
| G | Moved to closed/done (status Done with a resolution date); a subset of C |
| H | Bugs resulting in a code change: defects in C with at least one merged pull request in any repository (Jira development panel, any date); a subset of C |
| I | % of bugs resulting in a code change = H / C |
| J | Moved out of ANW to another project's backlog (originally created in ANW) |
| K | % moved out of ANW (moved out / reported to ANW) = J / C |
| L | % not moved (stayed in ANW) = 100% - % moved out = 1 - K |

Row 15 is the total (SUM formulas; I, K and L recomputed from totals). H only sees pull requests that carry the ANW key (branch, title or commit), so it is a lower bound; fixes tracked under another key are not counted. Any merged PR counts, including deploy or config repos, and a merged PR may be a test or doc change rather than a product fix.

**Minimum criteria met (D).** A defect counts only when all three are present, read from the description, title and labels (strict rule):

- Environment: a filled-in `Env:` / `Environment:` line in the description naming an environment (stage, prod, QA, UAT, dev, F59...), or an environment word in the title (e.g. `[FA][Stage]`) or labels (e.g. `F59Next_...`). The label `ExistingInProd` is ignored because it says where else the bug exists, not where it was seen.
- Device: a MAC address (12 hex characters, with or without separators) in the description, title or labels.
- Date/time: a filled-in `Date`, `Time`, `Timestamp`, `Date & Time of Issue Identified` (or similar) line in the description holding a date or time, or an unambiguous date/time in the title or labels (version strings such as `FA_2.25.0` do not count).

Blank template lines (`MAC ID:` with nothing after it) do not count. This is a text heuristic: a defect that states the information in a free-form sentence can be missed. Comments are not read.

**Table 2 (rows 18-32, footnotes rows 33-38): measured active hours, three blocks side by side.** Row 32 is the total: SUM of the count and hour columns, the combined average recomputed from totals ((D + G) / (C + F)), and the combined median across every item worked in the year (static value from the script). Measured, no assumed hours. Headers are short and carry a bracketed number that matches a footnote under the table. Hours are wall-clock, inside completed In Progress / Dev In Progress periods only. Total hours cover all seven days; weekday hours are the Mon-Fri part (the weekend part is not shown separately). Open periods are ignored. Each item counts once, in the month it first entered an active status.

- **Triage tasks block (C-E):** C "triage tasks worked [1]", D "total hours [2]", E "weekday hours [3]". A task is worked if it has at least one completed active period. Tasks that went straight to Done or have no completed period are left out.
- **Defects block (F-H):** F "defects worked [4]", G total, H weekday. A defect from the table 1 reported cohort (column C) counts if it is not linked to a worked triage task and has a completed active period of its own. "Linked" = a Cause/issue link on a worked triage task to it, or its key named in that task's summary. Tasks that were never worked do not exclude their defect. This block is work on the defect itself, so it includes fix work, not only triage. Some counted defects show 0 hours when their active period was only seconds long.
- **Combined block (I-J):** I "average total hours per item [5]" = (D + G) / (C + F); J "median total hours per item [6]" = median of the total hours of every triage task and defect worked that month (static value from the script).

Open active periods (task still In Progress) are not counted, so recent months can look low.

**Table 3 (rows 40-54): assumed hours.** Columns: triage tasks + defects worked (formula = table 2 column C + column F for the same month, so it uses the same "worked" rule and month of first active status), story points per item (2), total points, assumed total hours (6 h per point = 12 h per item), with totals in row 54.

## How it works

1. Fetches defects and triage tasks through the Jira REST API with the changelog expanded, with retries on truncated responses, timeouts, 429 and 5xx.
2. Reported-to-ANW date comes from the project-change history. Sprint adds come from Sprint changelog entries on board 420; a defect created straight into a sprint falls back to its created date.
3. Moved-out defects are found by taking ANW key numbers missing from the ANW query and resolving each through Jira's old-key redirect. A key counts if it now lives in another project, is a Defect/Bug, and its first project change was out of ANW.
4. Assumed hours come only from the counts of triage tasks and defects worked (2 points = 12 h). Measured active hours in table 2 are for reference.
5. Rewrites table 1 (code-change lookup through the Jira dev-status API, one to two calls per defect), table 2 data/headers and table 3 on `Bug Time Analysis`, then deletes and rebuilds the `Charts` sheet.

## Charts sheet

Rebuilt on every run from the table ranges (months in B3:B14, B20:B31, B42:B53). Formula-based series (percentages, table 2 total hours) show once Excel calculates the file.

| Chart | Series |
|---|---|
| Table 1 - defects reported and outcomes (clustered column) | C, F, G |
| Table 1 - % moved out vs not moved (line) | K, L |
| Table 1 - moved into vs out of ANW (column) | E, J |
| Table 2 - total hours and tasks worked (column plus line on a secondary axis) | D (total hours), C (tasks) |
| Table 3 - assumed hours (column) | F |
| Assumed vs measured hours (clustered column) | table 3 F, table 2 D (triage tasks), table 2 G (defects) |
| Table 2 - average vs median total hours per item, triage and defects combined (line) | I, J |

Note: table 3 and table 2 now both count by the month an item was first worked, so the comparison chart lines up month by month.

## Running it

Requires `JIRA_EMAIL` and `JIRA_API_TOKEN` environment variables (Atlassian API token). Never commit them. Close the workbook in Excel first (otherwise a PermissionError is raised). A run takes a few minutes.

```powershell
python scripts\bug_analysis_excel_report.py
python scripts\bug_analysis_excel_report.py --since 2026-01-01 --xlsx reports\bug-analysis\bug-analysis-time-report.xlsx
```

The script hardcodes the row positions above; if rows are inserted in the workbook, update the script.

## Findings and caveats

These are the things that most affect how the numbers should be read.

- **Jira has no effort data.** Logged work and estimates are empty, so hours are an assumption: each triage task or defect worked = 2 points = 12 h (6 h per point). Measured active hours in table 2 are wall-clock (include nights, weekends and waiting) and overstate effort.
- **Table 2 is measured, not assumed.** Completed periods only; holidays are not excluded; empty cells mean no qualifying items that month. Sprints come from board 420 (`Triage` and numbered PI sprints).
- **Closed/done is not "fixed".** G means status Done with a resolution date; the Jira resolution name is empty, so fixes cannot be told apart from other outcomes.
- **Closed can exceed the sprint column.** Some defects are worked from the ANW backlog with no sprint, so G can be larger than F in a month.
- **% moved out uses C as the denominator**, but moved-out defects are no longer in ANW and so are not inside C. Using C + H would give a slightly lower figure (about 9% vs 10% overall at the time of the run).
- **Moved-out count may be slightly low.** Keys that return 404 are skipped and defects from before the scanned key range are missed.
- **About half of triage tasks are still open**, so table 2 omits their open active time and recent months look low. Tables 2 and 3 count by the month work first started, so table 3 also omits items that were never worked.
- **Results change as Jira changes.** Re-running later includes new defects and closures, so compare like-for-like periods with `--since`.

## Re-measuring after automation

1. Re-run the script over a comparable period after automation is in place, keeping the same assumptions (2 points = 12 h).
2. Compare: triage tasks and defects worked per month, assumed hours, % moved out of ANW, closed vs reported, and table 2 cycle times.
3. If automation changes the triage workflow, sprint names or status names, update the script constants, otherwise the numbers are not comparable.
