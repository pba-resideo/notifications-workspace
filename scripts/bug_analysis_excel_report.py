#!/usr/bin/env python3
"""A&N bug analysis report v2: fills the Excel workbook at reports/bug-analysis in place.

Table 1 counts ANW defects by month reported to ANW, table 2 measures active hours of triage tasks and
defects, table 3 assumes hours from the triage tasks and defects worked (2 story points = 12 hours each). A Charts sheet
is rebuilt from the tables. Details are in notes/26D/ANW-2689-bug-analysis-time-report. Self-contained.

Auth: JIRA_EMAIL and JIRA_API_TOKEN environment variables.

Usage: scripts/bug_analysis_excel_report.py [--since 2026-01-01]
           [--xlsx reports/bug-analysis/bug-analysis-time-report.xlsx]
"""
import argparse
import base64
import http.client
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from copy import copy
from datetime import datetime, timedelta

import openpyxl
from openpyxl.chart import BarChart, LineChart, Reference, Series

SITE = "https://resideo.atlassian.net"
TRIAGE_JQL = (
    'project = ANW AND issuetype = Task AND (summary ~ "Triage" OR summary ~ "Bug Triage") '
    'AND created >= "{since}" ORDER BY created ASC'
)
SPRINT_FIELD = "customfield_10021"
FIELDS = "summary,status,created,resolutiondate,issuelinks," + SPRINT_FIELD
TABLE1_FIELDS = FIELDS + ",description,labels"


def auth_header():
    email, token = os.environ.get("JIRA_EMAIL"), os.environ.get("JIRA_API_TOKEN")
    if not email or not token:
        sys.exit("Set JIRA_EMAIL and JIRA_API_TOKEN")
    return "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()


def fetch_json(req, attempts=5):
    """GET with retries; Jira occasionally truncates large responses or returns 429/5xx."""
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == attempts:
                raise
        except (http.client.IncompleteRead, urllib.error.URLError, TimeoutError):
            if attempt == attempts:
                raise
        time.sleep(2 ** attempt)


def search(jql, header, fields=FIELDS):
    issues, token = [], None
    while True:
        params = {"jql": jql, "fields": fields, "expand": "changelog", "maxResults": "100"}
        if token:
            params["nextPageToken"] = token
        req = urllib.request.Request(
            f"{SITE}/rest/api/3/search/jql?{urllib.parse.urlencode(params)}",
            headers={"Authorization": header, "Accept": "application/json"},
        )
        data = fetch_json(req)
        issues += data["issues"]
        token = data.get("nextPageToken")
        if data.get("isLast", True) or not token:
            return issues


def merged_pr_repos(issue_id, header):
    """Repository of each merged pull request in the Jira development panel of the issue."""
    def get(path, params):
        req = urllib.request.Request(
            f"{SITE}/rest/dev-status/latest/issue/{path}?{urllib.parse.urlencode(params)}",
            headers={"Authorization": header, "Accept": "application/json"},
        )
        return fetch_json(req)

    found = []
    summary = get("summary", {"issueId": issue_id})["summary"]["pullrequest"]
    for instance in summary["byInstanceType"]:
        detail = get("detail", {"issueId": issue_id, "applicationType": instance, "dataType": "pullrequest"})
        found += [pr.get("repositoryName", "")
                  for d in detail["detail"] for pr in d["pullRequests"] if pr["status"] == "MERGED"]
    return found


def ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%f%z") if s else None


ACTIVE = {"Dev In Progress", "In Progress"}
HOURS_PER_TRIAGE = 12  # 2 story points = 12 hours
POINTS_PER_TRIAGE = 2
TABLES_SHEET = "Bug Time Analysis"
CHARTS_SHEET = "Charts"
ANW_BOARD_ID = 420  # scrum board "Alarm & Notifications"
ANW_PROJECT = "Alarm & Notification Workstream"
# Numbered PI sprints of the ANW team, e.g. "PI 26-A.1", "A&N 25C.3", "26B.3 (40)", "26-D.3 (23pt)".
# Excludes holding sprints and other teams' sprints on the board (Core, [DS], PCS, FA_NPITeam).
NUMBERED_SPRINT_RE = r"^(?:PI\s+|A&N\s+(?:PI\s+)?|AN)?\d{2}-?[A-D]\.\d+\b"
# Table 1 defects: created in ANW or moved in later, so anything touched since the start of the year.
TABLE1_DEFECT_JQL = 'project = ANW AND issuetype = Defect AND updated >= "{since}" ORDER BY created ASC'


def adf_text(node):
    """Plain text of an Atlassian Document Format node."""
    if isinstance(node, dict):
        sep = "\n" if node.get("type") in ("paragraph", "heading", "listItem", "tableRow", "tableCell", "tableHeader", "hardBreak") else ""
        return node.get("text", "") + "".join(adf_text(c) for c in node.get("content", [])) + sep
    return ""


ENV_WORDS = r"(?:stage|staging|prod\w*|qa|uat|dev|f59\w*|ha stage|sandbox)"
ENV_LABEL = r"env(?:ironment)?(?: information| details)?"
DATETIME_LABEL = (r"(?:date|time|timestamp|date & time|date and time|issue observed on|issue observed time|"
                  r"occurrence time)[^:\n]*")
DATE_TIME_VALUE = re.compile(
    r"\d{1,4}[/\-. ]\d{1,2}[/\-. ]\d{2,4}|\d{1,2}[:.]\d{2}|\b\d{1,2}\s*(?:am|pm)\b|"
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2}\b|"
    r"\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", re.I)
# Title/labels hold no free text, so only unambiguous dates and times count (not versions like FA_2.25.0).
TITLE_DATE_TIME = re.compile(r"\b\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}\b|\b\d{1,2}\s*(?:am|pm)\b", re.I)
MAC_ADDRESS = re.compile(r"(?<![0-9A-Fa-f])(?:(?:[0-9A-Fa-f]{2}[:\-]){5}[0-9A-Fa-f]{2}|[0-9A-Fa-f]{12})(?![0-9A-Fa-f])")


def labelled_value(text, label_re):
    """First non-empty value on a `label: value` line, or ''."""
    for line in (l.strip() for l in text.split("\n")):
        m = re.match(rf"^\W*(?:{label_re})\b\W*[:\-]?\s*(.*)$", line, re.I)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return ""


def has_minimum_criteria(issue):
    """Environment, device (MAC address) and date/time are all given in the description, title or labels.

    Description: a filled-in `Environment:` / `Date & Time ...:` line and a MAC address. Title and labels: an
    environment word ([Stage], F59Next_...; ExistingInProd is ignored), a MAC address or a date/time.
    """
    f = issue["fields"]
    desc = adf_text(f.get("description"))
    title_labels = (f["summary"] or "") + " " + " ".join(l for l in f.get("labels") or [] if l != "ExistingInProd")
    everything = desc + "\n" + title_labels

    def has_mac(s):
        return any(re.search(r"[A-Fa-f]", m) and re.search(r"\d", m) for m in MAC_ADDRESS.findall(s))

    environment = (re.search(ENV_WORDS, labelled_value(desc, ENV_LABEL), re.I)
                   or re.search(r"\b(?:stage|staging|prod|production|qa|uat)\b|f59\w*", title_labels, re.I))
    date_time = (DATE_TIME_VALUE.search(labelled_value(desc, DATETIME_LABEL))
                 or TITLE_DATE_TIME.search(title_labels))
    return bool(environment and has_mac(everything) and date_time)


def history_items(issue, field):
    """Yield (datetime, item) for each changelog item of `field`, oldest first."""
    out = []
    for h in issue.get("changelog", {}).get("histories", []):
        for it in h["items"]:
            if it["field"] == field:
                out.append((ts(h["created"]), it))
    return sorted(out, key=lambda x: x[0])


def month_of(dt):
    return dt.month - 1 if dt else None


def in_year(dt, year):
    return dt is not None and dt.year == year


def moved_out_created_dates(header):
    """Created dates of defects originally created in ANW that left it and never came back.

    A moved issue gets a new key, so the ANW query cannot see it. Every ANW key number
    missing from the ANW query is resolved through Jira's old-key redirect; a key that
    resolves to a non-ANW Defect/Bug whose first project change was a move out of ANW is a
    defect that moved out and stayed out. The created date is its reported-to-ANW date.
    """
    anw = search('project = ANW AND created >= "2025-12-01" ORDER BY created ASC', header)
    nums = {int(i["key"].split("-")[1]) for i in anw}
    dates = []
    for n in range(min(nums), max(nums) + 1):
        if n in nums:
            continue
        req = urllib.request.Request(
            f"{SITE}/rest/api/3/issue/ANW-{n}?fields=issuetype,project,created&expand=changelog",
            headers={"Authorization": header, "Accept": "application/json"},
        )
        try:
            issue = fetch_json(req)
        except urllib.error.HTTPError as e:
            if e.code == 404:  # deleted or no access
                continue
            raise
        if issue["fields"]["project"]["key"] == "ANW" or issue["fields"]["issuetype"]["name"] not in ("Defect", "Bug"):
            continue
        moves = history_items(issue, "project")
        # Originally created in ANW: the first project change must be a move out of ANW.
        if not moves or moves[0][1]["fromString"] != ANW_PROJECT:
            continue
        if any(it["fromString"] == ANW_PROJECT for _, it in moves):
            dates.append(ts(issue["fields"]["created"]))
    return dates


def anw_sprint_ids(header, name_part=None, name_regex=None):
    """Ids (as strings) of sprints on the ANW scrum board, optionally filtered by name."""
    ids, start = set(), 0
    while True:
        req = urllib.request.Request(
            f"{SITE}/rest/agile/1.0/board/{ANW_BOARD_ID}/sprint?startAt={start}&maxResults=50",
            headers={"Authorization": header, "Accept": "application/json"},
        )
        data = fetch_json(req)
        ids |= {str(s["id"]) for s in data["values"]
                if (not name_part or name_part.lower() in s["name"].lower())
                and (not name_regex or re.match(name_regex, s["name"]))}
        if data.get("isLast", True):
            return ids
        start += len(data["values"])


def anw_sprint_add_dates(issue, sprint_ids):
    """Dates the issue was added to an ANW sprint. An issue with an ANW sprint but no changelog
    entry (created straight into it) falls back to its created date."""
    dates = []
    for when, it in history_items(issue, "Sprint"):
        added = set(filter(None, (it.get("to") or "").split(", "))) - set(filter(None, (it.get("from") or "").split(", ")))
        if added & sprint_ids:
            dates.append(when)
    current = {str(s["id"]) for s in (issue["fields"].get(SPRINT_FIELD) or [])}
    if not dates and current & sprint_ids:
        dates.append(ts(issue["fields"]["created"]))
    return dates


def active_intervals(issue):
    """Completed (start, end) periods the issue sat in an active status, as naive local datetimes.
    A period still open at the end of the changelog is ignored."""
    out, start = [], None
    for when, it in history_items(issue, "status"):
        w = when.replace(tzinfo=None)
        if it["toString"] in ACTIVE:
            if start is None:
                start = w
        elif start is not None:
            out.append((start, w))
            start = None
    return out


def hours_split(intervals):
    """(weekday, weekend) hours inside the intervals, Monday-Friday vs Saturday-Sunday. Overlaps are merged first."""
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    weekday = weekend = 0.0
    for a, b in merged:
        cur = a
        while cur < b:
            nxt = min(b, datetime.combine(cur.date() + timedelta(days=1), datetime.min.time()))
            hours = (nxt - cur).total_seconds() / 3600
            if cur.weekday() < 5:
                weekday += hours
            else:
                weekend += hours
            cur = nxt
    return weekday, weekend


def build_charts(wb, ws):
    """Rebuild the Charts sheet from the table ranges on the tables sheet (months in B, Jan = first data row)."""
    if CHARTS_SHEET in wb.sheetnames:
        del wb[CHARTS_SHEET]
    cs = wb.create_sheet(CHARTS_SHEET)

    def series(col, first_row, title):
        return Series(Reference(ws, min_col=col, min_row=first_row, max_row=first_row + 11), title=title)

    def place(chart, title, first_row, anchor, y_title=None, percent=False):
        chart.title = title
        chart.set_categories(Reference(ws, min_col=2, min_row=first_row, max_row=first_row + 11))
        chart.x_axis.delete = False
        chart.y_axis.delete = False
        if y_title:
            chart.y_axis.title = y_title
        if percent:
            chart.y_axis.number_format = "0%"
            chart.y_axis.scaling.min = 0
            chart.y_axis.scaling.max = 1
        chart.width, chart.height = 17, 8.5
        cs.add_chart(chart, anchor)

    # Table 1 (rows 3-14)
    c = BarChart()
    c.type, c.grouping = "col", "clustered"
    for col, name in ((3, "Reported to ANW"), (6, "Added to ANW sprint"), (7, "Closed/done")):
        c.series.append(series(col, 3, name))
    place(c, "Table 1 - Defects reported to ANW and what happened to them", 3, "A1", "Number of defects")

    c = LineChart()
    for col, name in ((11, "% moved out"), (12, "% not moved")):
        c.series.append(series(col, 3, name))
    place(c, "Table 1 - Moved out of ANW vs not moved (share of reported)", 3, "L1", percent=True)

    c = BarChart()
    c.type, c.grouping = "col", "clustered"
    for col, name in ((5, "Moved into ANW"), (10, "Moved out of ANW")):
        c.series.append(series(col, 3, name))
    place(c, "Table 1 - Moved into vs out of ANW", 3, "A19", "Number of defects")

    # Table 2 (rows 20-31)
    c = BarChart()
    c.type = "col"
    c.series.append(series(4, 20, "Total active hours"))
    c.y_axis.title = "Hours"
    line = LineChart()
    line.series.append(series(3, 20, "Triage tasks worked"))
    line.y_axis.axId = 200
    line.y_axis.title = "Tasks"
    line.y_axis.crosses = "max"
    line.y_axis.delete = False
    c += line
    place(c, "Table 2 - Total active hours and triage tasks worked", 20, "L19")

    # Table 3 (rows 42-53)
    c = BarChart()
    c.type = "col"
    c.series.append(series(6, 42, "Assumed hours"))
    place(c, "Table 3 - Assumed hours (triage tasks and defects worked x 12 h)", 42, "A37", "Hours")

    c = BarChart()
    c.type, c.grouping = "col", "clustered"
    c.series.append(series(6, 42, "Assumed hours (table 3)"))
    c.series.append(series(4, 20, "Measured total hours, triage tasks (table 2)"))
    c.series.append(series(7, 20, "Measured total hours, defects (table 2)"))
    place(c, "Assumed vs measured hours", 42, "L37", "Hours")

    # Table 2 combined (rows 20-31)
    c = LineChart()
    for col, name in ((9, "Average total hours per item"), (10, "Median total hours per item")):
        c.series.append(series(col, 20, name))
    place(c, "Table 2 - Average vs median total hours per item (triage tasks and defects combined)", 20, "A55", "Hours")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-01-01")
    ap.add_argument("--xlsx", default="reports/bug-analysis/bug-analysis-time-report.xlsx")
    args = ap.parse_args()
    year = int(args.since[:4])

    header = auth_header()
    table1_defects = search(TABLE1_DEFECT_JQL.format(since=args.since), header, TABLE1_FIELDS)
    triage = search(TRIAGE_JQL.format(since=args.since), header)

    reported = defaultdict(int)
    moved_in = defaultdict(int)
    minimum_criteria = defaultdict(int)
    moved_out = defaultdict(int)
    closed = defaultdict(int)
    code_change = defaultdict(int)
    sprint_defects = defaultdict(int)
    sprints = anw_sprint_ids(header, "triage") | anw_sprint_ids(header, name_regex=NUMBERED_SPRINT_RE)
    # Every table 1 column is counted in the month the defect was reported to ANW, so D-H are subsets of C
    # (J is the exception: moved-out defects are no longer in ANW, so they are not inside C).
    cohort = {}
    for d in table1_defects:
        f = d["fields"]
        moves = history_items(d, "project")
        entered = next((w for w, it in moves if it["toString"] == ANW_PROJECT), None)
        reported_at = entered or ts(f["created"])
        if not in_year(reported_at, year):
            continue
        rm = month_of(reported_at)
        cohort[d["key"]] = d
        reported[rm] += 1
        if has_minimum_criteria(d):
            minimum_criteria[rm] += 1
        # Originally created in another project: the first project change is a move into ANW.
        if moves and moves[0][1]["toString"] == ANW_PROJECT:
            moved_in[rm] += 1
        if f["resolutiondate"] and f["status"]["name"] == "Done":
            closed[rm] += 1
        if anw_sprint_add_dates(d, sprints):
            sprint_defects[rm] += 1
        if merged_pr_repos(d["id"], header):
            code_change[rm] += 1

    for when in moved_out_created_dates(header):
        if in_year(when, year):
            moved_out[month_of(when)] += 1

    # Table 2: an item is worked if it has at least one completed In Progress / Dev In Progress period; it is counted
    # once, in the month it first entered that status. Open periods are ignored. Defects count only if no worked
    # triage task links to them (Cause link or key in the task summary).
    def new_totals():
        return {"n": defaultdict(int), "weekday": defaultdict(float), "total": defaultdict(float),
                "each": defaultdict(list)}

    def add(stats, spans):
        weekday, weekend = hours_split(spans)
        m = month_of(spans[0][0])
        stats["n"][m] += 1
        stats["weekday"][m] += weekday
        stats["total"][m] += weekday + weekend
        stats["each"][m].append(weekday + weekend)

    task_stats, defect_stats = new_totals(), new_totals()
    linked_defects = set()
    for t in triage:
        spans = active_intervals(t)
        if not spans or not in_year(spans[0][0], year):
            continue
        add(task_stats, spans)
        linked_defects.update(re.findall(r"[A-Z][A-Z0-9]+-\d+", t["fields"]["summary"] or ""))
        for link in t["fields"].get("issuelinks") or []:
            other = link.get("outwardIssue") or link.get("inwardIssue")
            if other:
                linked_defects.add(other["key"])
    for key, d in cohort.items():
        spans = active_intervals(d)
        if key not in linked_defects and spans and in_year(spans[0][0], year):
            add(defect_stats, spans)

    wb = openpyxl.load_workbook(args.xlsx)
    ws = wb[TABLES_SHEET]
    # Table 1 columns: C reported, D minimum criteria met, E moved into ANW, F added to an ANW sprint
    # (triage or PI), G closed, H bugs with a merged PR in any repo, I % code change (H / C), J moved out,
    # K % moved out (J / C), L % not moved. Row 15 = totals.
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row in (1, 18):
            ws.unmerge_cells(str(rng))
    for col in range(4, 13):
        for row in range(1, 16):
            ws.cell(row, col)._style = copy(ws.cell(row, 3)._style)
            if row >= 2:
                ws.cell(row, col).value = None
    for row in range(1, 16):
        ws.cell(row, 13).value = None
        ws.cell(row, 13)._style = copy(ws.cell(row, 14)._style)
    ws["B15"]._style = copy(ws["B14"]._style)
    ws["B15"] = "Total"
    ws["C1"] = "number of bugs"
    ws.merge_cells("C1:L1")
    for col, title in zip("CDEFGHIJKL", [
        "reported to ANW",
        "minimum criteria met (environment, device, and date/time)",
        "moved into ANW from another project (originally created elsewhere)",
        "added to ANW sprint (triage or PI)",
        "moved to closed/done",
        "bugs resulting in a code change (merged pull request in any repo)",
        "% of bugs resulting in a code change",
        "moved out of ANW to another project's backlog (originally created in ANW)",
        "% moved out of ANW (moved out / reported to ANW)",
        "% not moved (stayed in ANW) = 100% - % moved out",
    ]):
        ws[f"{col}2"] = title
    for col in range(4, 11):
        for row in range(18, 32):
            ws.cell(row, col)._style = copy(ws.cell(row, 3)._style)
    ws["C18"] = "triage tasks"
    ws.merge_cells("C18:E18")
    ws["F18"] = "defects without a triage task"
    ws.merge_cells("F18:H18")
    ws["I18"] = "combined"
    ws.merge_cells("I18:J18")
    for col, title in zip("CDEFGHIJ", [
        "triage tasks worked [1]",
        "total hours [2]",
        "weekday hours [3]",
        "defects worked [4]",
        "total hours [2]",
        "weekday hours [3]",
        "average total hours per item [5]",
        "median total hours per item [6]",
    ]):
        ws[f"{col}19"] = title
    footnotes = [
        "[1] Worked = at least one completed In Progress / Dev In Progress period. Counted once, in the month it first moved to In Progress. Tasks still In Progress, never started or sent straight to Done are not counted.",
        "[2] Hours inside completed In Progress / Dev In Progress periods, Monday-Sunday, wall-clock (includes evenings and waiting). Open periods are not counted.",
        "[3] Part of the total hours that falls on Monday-Friday.",
        "[4] Worked = a table 1 defect (column C) with its own completed In Progress / Dev In Progress period that no worked triage task links to (no Cause link, key not in the task summary). Includes fix work, not only triage.",
        "[5] (Total hours of triage tasks + defects) / (column C + column F).",
        "[6] Median total hours across all triage tasks and defects worked in the month.",
    ]
    for n, text in enumerate(footnotes):
        ws.cell(33 + n, 3).value = text
    # Row 32 = table 2 total. Footnotes sit below it.
    for col in range(2, 11):
        ws.cell(32, col)._style = copy(ws.cell(31, col)._style)
        font = copy(ws.cell(32, col).font)
        font.b = True
        ws.cell(32, col).font = font
    ws["B32"] = "Total"
    for col in "CDEFGH":
        ws[f"{col}32"] = f"=SUM({col}20:{col}31)"
    ws["I32"] = "=(N(D32)+N(G32))/(N(C32)+N(F32))"
    all_hours = [h for stats in (task_stats, defect_stats) for month in stats["each"].values() for h in month]
    ws["J32"] = round(statistics.median(all_hours), 1) if all_hours else None
    for i in range(12):
        r1, r2, r3 = 3 + i, 20 + i, 42 + i
        ws.cell(r1, 3, reported[i])
        ws.cell(r1, 4, minimum_criteria[i])
        ws.cell(r1, 5, moved_in[i])
        ws.cell(r1, 6, sprint_defects[i])
        ws.cell(r1, 7, closed[i])
        ws.cell(r1, 8, code_change[i])
        ws.cell(r1, 9, f"=IF(C{r1}=0,\"\",H{r1}/C{r1})").number_format = "0%"
        ws.cell(r1, 10, moved_out[i])
        ws.cell(r1, 11, f"=IF(C{r1}=0,\"\",J{r1}/C{r1})").number_format = "0%"
        ws.cell(r1, 12, f"=IF(C{r1}=0,\"\",1-K{r1})").number_format = "0%"
        for first_col, stats in ((3, task_stats), (6, defect_stats)):
            if stats["n"][i]:
                ws.cell(r2, first_col).value = stats["n"][i]
                ws.cell(r2, first_col + 1).value = round(stats["total"][i], 1)
                ws.cell(r2, first_col + 2).value = round(stats["weekday"][i], 1)
            else:
                for offset in range(3):
                    ws.cell(r2, first_col + offset).value = None
        both = task_stats["each"][i] + defect_stats["each"][i]
        ws.cell(r2, 9).value = f"=(N(D{r2})+N(G{r2}))/(N(C{r2})+N(F{r2}))" if both else None
        ws.cell(r2, 10).value = round(statistics.median(both), 1) if both else None
        ws.cell(r3, 3, f"=N(C{r2})+N(F{r2})")
        ws.cell(r3, 4, POINTS_PER_TRIAGE)
        ws.cell(r3, 5, f"=C{r3}*D{r3}")
        ws.cell(r3, 6, f"=E{r3}*{HOURS_PER_TRIAGE // POINTS_PER_TRIAGE}")
    ws["C41"] = "triage tasks + defects worked"
    ws["D41"] = "story points per item"
    ws["E41"] = "total points"
    ws["F41"] = "assumed total hours"
    ws["B54"] = "Total"
    ws["C54"], ws["E54"], ws["F54"] = "=SUM(C42:C53)", "=SUM(E42:E53)", "=SUM(F42:F53)"
    for col in "CDEFGHJ":
        ws[f"{col}15"] = f"=SUM({col}3:{col}14)"
    ws["I15"] = '=IF(C15=0,"",H15/C15)'
    ws["K15"] = '=IF(C15=0,"",J15/C15)'
    ws["L15"] = '=IF(C15=0,"",1-K15)'
    for col in "IKL":
        ws[f"{col}15"].number_format = "0%"

    build_charts(wb, ws)
    wb.save(args.xlsx)
    print(f"Updated {args.xlsx}")


if __name__ == "__main__":
    main()
