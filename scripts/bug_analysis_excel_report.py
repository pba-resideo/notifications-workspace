#!/usr/bin/env python3
"""A&N bug analysis report v2: fills the Excel workbook at reports/bug-analysis in place.

Table 1 counts ANW defects by month reported to ANW, tables 2 and 3 measure days (12 hours = 1 day) for defects moved
out of ANW and defects with a code change, table 4 assumes days for the defects with a code change (2 story points =
1 day each), table 5 shows velocity. A Charts sheet is rebuilt from the tables. Details are in
notes/26D/ANW-2689-bug-analysis-time-report. Self-contained.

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
HOURS_PER_DAY = 12  # 1 day = 12 hours, used for tables 2 and 3
CODE_CHANGE_REPOS = {"resideo/ds-message-template-api", "resideo/ds-notification-service"}
POINTS_PER_TRIAGE = 2  # 2 story points = 1 day per item
DAYS_PER_TRIAGE = 1
TABLES_SHEET = "Bug Time Analysis"
CHARTS_SHEET = "Charts"
ANW_BOARD_ID = 420  # scrum board "Alarm & Notifications"
ANW_PROJECT = "Alarm & Notification Workstream"
# Numbered PI sprints of the ANW team, e.g. "PI 26-A.1", "A&N 25C.3", "26B.3 (40)", "26-D.3 (23pt)".
# Excludes holding sprints and other teams' sprints on the board (Core, [DS], PCS, FA_NPITeam).
NUMBERED_SPRINT_RE = r"^(?:PI\s+|A&N\s+(?:PI\s+)?|AN)?\d{2}-?[A-D]\.\d+\b"
# Table 1 defects: created in ANW or moved in later, so anything touched since the start of the year.
TABLE1_DEFECT_JQL = 'project = ANW AND issuetype = Defect AND updated >= "{since}" ORDER BY created ASC'
VELOCITY_JQL = ('project = ANW AND issuetype in (Story, Task) AND statusCategory = Done AND resolutiondate >= "{since}" '
                'ORDER BY resolutiondate ASC')
STORY_POINTS_FIELD = "customfield_10023"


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


def moved_out_defects(header):
    """Defects originally created in ANW that left it and never came back, with their changelog.

    A moved issue gets a new key, so the ANW query cannot see it. Every ANW key number
    missing from the ANW query is resolved through Jira's old-key redirect; a key that
    resolves to a non-ANW Defect/Bug whose first project change was a move out of ANW is a
    defect that moved out and stayed out. Its created date is its reported-to-ANW date.
    """
    anw = search('project = ANW AND created >= "2025-12-01" ORDER BY created ASC', header)
    nums = {int(i["key"].split("-")[1]) for i in anw}
    found = []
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
            issue["old_key"] = f"ANW-{n}"
            found.append(issue)
    return found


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
    for col, name in ((3, "Reported to ANW"), (7, "Added to ANW sprint"), (8, "Closed/done")):
        c.series.append(series(col, 3, name))
    place(c, "Table 1 - Defects reported to ANW and what happened to them", 3, "A1", "Number of defects")

    c = LineChart()
    for col, name in ((12, "% moved out"), (13, "% not moved")):
        c.series.append(series(col, 3, name))
    place(c, "Table 1 - Moved out of ANW vs not moved (share of reported)", 3, "L1", percent=True)

    c = BarChart()
    c.type, c.grouping = "col", "clustered"
    for col, name in ((6, "Moved into ANW"), (11, "Moved out of ANW")):
        c.series.append(series(col, 3, name))
    place(c, "Table 1 - Moved into vs out of ANW", 3, "A19", "Number of defects")

    # Table 2 (moved out rows 24-35), table 3 (code change rows 43-54)
    c = BarChart()
    c.type, c.grouping, c.overlap = "col", "stacked", 100
    c.series.append(series(4, 43, "Total active days, with code change"))
    c.series.append(series(4, 24, "Total active days, moved out of ANW"))
    c.y_axis.title = "Days"
    line = LineChart()
    line.series.append(series(3, 43, "Defects with code change"))
    line.series.append(series(3, 24, "Moved-out defects"))
    line.y_axis.axId = 200
    line.y_axis.title = "Items"
    line.y_axis.crosses = "max"
    line.y_axis.delete = False
    c += line
    place(c, "Tables 2 and 3 - Total days and defects", 24, "L19")

    # Table 4 (rows 63-74)
    c = BarChart()
    c.type = "col"
    c.series.append(series(6, 63, "Assumed days"))
    place(c, "Table 4 - Assumed days (defects with a code change x 1 day)", 63, "A37", "Days")

    c = BarChart()
    c.type, c.grouping = "col", "clustered"
    c.series.append(series(6, 63, "Assumed days (table 4)"))
    c.series.append(series(4, 43, "Measured total days, defects with a code change (table 3)"))
    place(c, "Assumed vs measured days", 63, "L37", "Days")

    c = LineChart()
    for col, first, name in (
        (6, 43, "Average, with code change"), (7, 43, "Median, with code change"),
        (6, 24, "Average, moved out of ANW"), (7, 24, "Median, moved out of ANW"),
    ):
        c.series.append(series(col, first, name))
    place(c, "Tables 2 and 3 - Average vs median total days per item", 24, "A55", "Days")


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
    # Every table 1 column is counted in the month the defect was reported to ANW, so D-I are subsets of C
    # (moved-out defects join C in their created month, so K is a subset of C too; code change I covers only defects still in ANW).
    cohort = {}
    code_change_keys = set()
    cc_month = {}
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
        if CODE_CHANGE_REPOS & set(merged_pr_repos(d["id"], header)):
            code_change[rm] += 1
            code_change_keys.add(d["key"])
            cc_month[d["key"]] = rm

    moved_out_items = moved_out_defects(header)
    for d in moved_out_items:
        when = ts(d["fields"]["created"])
        if in_year(when, year):
            moved_out[month_of(when)] += 1
            # Moved-out defects were reported to ANW too, so they join C (in their created month) and are evaluated for D, G and H.
            # Code change (I) is not evaluated: the dev-status API is forbidden for issues that now live in other projects.
            full = fetch_json(urllib.request.Request(
                f"{SITE}/rest/api/3/issue/{d['key']}?fields={TABLE1_FIELDS}&expand=changelog",
                headers={"Authorization": header, "Accept": "application/json"}))
            rm = month_of(when)
            reported[rm] += 1
            if has_minimum_criteria(full):
                minimum_criteria[rm] += 1
            if full["fields"]["resolutiondate"] and full["fields"]["status"]["name"] == "Done":
                closed[rm] += 1
            if anw_sprint_add_dates(full, sprints):
                sprint_defects[rm] += 1

    # Table 3 (defects with code change) holds the defects in code_change_keys (table 1 column I).
    # Table 2 (moved out of ANW) holds the moved-out defects, measured from the day they were opened until they left ANW.
    def new_totals():
        return {"n": defaultdict(int), "weekday": defaultdict(float), "total": defaultdict(float),
                "each": defaultdict(list)}

    def add(stats, spans, m=None):
        weekday, weekend = hours_split(spans)
        m = month_of(spans[0][0]) if m is None else m
        stats["n"][m] += 1
        stats["weekday"][m] += weekday / HOURS_PER_DAY
        stats["total"][m] += (weekday + weekend) / HOURS_PER_DAY
        stats["each"][m].append((weekday + weekend) / HOURS_PER_DAY)

    with_cc, moved_out_stats = new_totals(), new_totals()
    # Defects with code change: every defect counted in table 1 column I, in the month work first started (earliest In Progress of the defect or its
    # linked triage tasks); never In Progress uses the resolved month, else the reported month. Its time = its own In Progress periods
    # plus those of the triage tasks that link to it (overlaps merged); a defect never In Progress counts with 0 days.
    cc_spans = defaultdict(list)
    for key in code_change_keys:
        cc_spans[key] += active_intervals(cohort[key])
    for t in triage:
        keys = set(re.findall(r"[A-Z][A-Z0-9]+-\d+", t["fields"]["summary"] or ""))
        for link in t["fields"].get("issuelinks") or []:
            other = link.get("outwardIssue") or link.get("inwardIssue")
            if other:
                keys.add(other["key"])
        for key in keys & code_change_keys:
            cc_spans[key] += active_intervals(t)

    def work_month(key):
        if cc_spans[key]:
            started = min(a for a, _ in cc_spans[key])
            return month_of(started) if in_year(started, year) else cc_month[key]
        resolved = cohort[key]["fields"]["resolutiondate"]
        if resolved and in_year(ts(resolved), year):
            return month_of(ts(resolved))
        return cc_month[key]

    for key in code_change_keys:
        add(with_cc, cc_spans[key], work_month(key))
    for d in moved_out_items:
        opened = ts(d["fields"]["created"]).replace(tzinfo=None)
        left = [w for w, it in history_items(d, "project") if it["fromString"] == ANW_PROJECT][-1].replace(tzinfo=None)
        if in_year(opened, year):
            add(moved_out_stats, [(opened, left)])

    # Velocity for the month: Jira Story Points of Stories and Tasks resolved in the month (triage tasks and defects excluded).
    velocity = defaultdict(float)
    for i in search(VELOCITY_JQL.format(since=args.since), header, "summary,issuetype,resolutiondate," + STORY_POINTS_FIELD):
        f = i["fields"]
        resolved = ts(f["resolutiondate"])
        if "Triage" not in (f["summary"] or "") and in_year(resolved, year):
            velocity[month_of(resolved)] += f.get(STORY_POINTS_FIELD) or 0

    wb = openpyxl.load_workbook(args.xlsx)
    ws = wb[TABLES_SHEET]
    # Table 1 columns: C reported, D minimum criteria met, E % minimum criteria met (D / C), F moved into ANW,
    # G added to an ANW sprint (triage or PI), H closed, I bugs with a merged PR in the code change repos,
    # J % code change (I / C), K moved out, L % moved out (K / C), M % not moved. Row 15 = totals.
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row in (1, 22):
            ws.unmerge_cells(str(rng))
    for col in range(4, 14):
        for row in range(1, 16):
            ws.cell(row, col)._style = copy(ws.cell(row, 3)._style)
            if row >= 2:
                ws.cell(row, col).value = None
    for row in range(1, 16):
        ws.cell(row, 14).value = None
        ws.cell(row, 14)._style = copy(ws.cell(row, 15)._style)
    ws["B15"]._style = copy(ws["B14"]._style)
    ws["B15"] = "Total"
    ws["C1"] = "number of bugs"
    ws.merge_cells("C1:M1")
    for col, title in zip("CDEFGHIJKLM", [
        "reported to ANW [1]",
        "minimum criteria met (environment, device, and date/time) [2]",
        "% minimum criteria met (minimum criteria met / reported to ANW)",
        "moved into ANW from another project (originally created elsewhere)",
        "added to ANW sprint (triage or PI) [3]",
        "moved to closed/done",
        "bugs resulting in a code change (merged pull request in ds-message-template-api or ds-notification-service) [4]",
        "% of bugs resulting in a code change",
        "moved out of ANW to another project's backlog (originally created in ANW) [5]",
        "% moved out of ANW (moved out / reported to ANW)",
        "% not moved (stayed in ANW) = 100% - % moved out",
    ]):
        ws[f"{col}2"] = title
    table1_footnotes = [
        "[1] Month the defect entered ANW (moved in) or was created. Includes defects later moved out of ANW.",
        "[2] Found in the description, title or labels.",
        "[3] Added at any time to the Triage sprint or a numbered PI sprint.",
        "[4] Only defects still in ANW; code change data is not available for moved-out defects.",
        "[5] Moved out and stayed out; counted in the month created and a subset of reported to ANW.",
    ]
    for n, text in enumerate(table1_footnotes):
        ws.cell(16 + n, 3).value = text
    # Tables 2 and 3 share columns C-G and are stacked: items moved out of ANW (title row 22) and defects with a
    # code change (title row 41). Each is title row, header row, 12 months, a total row and its own footnotes.
    stat_headers = ["total days [2]", "weekday days [3]", "average total days per item", "median total days per item"]
    parts = (
        (22, "items moved out of ANW (subset of table 1 column K)", [moved_out_stats],
         ["number of defects [1]"] + stat_headers, 37, [
             "[1] Counted in the month opened, as in table 1 column K.",
             "[2] Days from opened until moved out of ANW; 12 hours = 1 day; all seven days.",
             "[3] Part of the total days on Monday-Friday.",
         ]),
        (41, "defects with code change", [with_cc],
         ["defects worked on [1]"] + stat_headers[:2] + ["average total days per item [4]", "median total days per item"], 56, [
             "[1] The defects counted in table 1 column I, in the month work first started (earliest In Progress of the defect or its linked triage tasks). Never In Progress: month resolved, else month reported to ANW.",
             "[2] Completed In Progress / Dev In Progress periods of the defect and its linked triage tasks; 12 hours = 1 day; overlaps counted once; open periods are ignored.",
             "[3] Part of the total days on Monday-Friday.",
             "[4] Average and median include defects with no completed time.",
         ]),
    )
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row in (22, 41, 61):
            ws.unmerge_cells(str(rng))
    for title_row, label, stats, headers, note_row, notes in parts:
        for n, text in enumerate(notes):
            ws.cell(note_row + n, 3).value = text
        first, last, total = title_row + 2, title_row + 13, title_row + 14
        ws.cell(title_row, 3).value = label
        for col in range(4, 8):
            ws.cell(title_row, col).value = None
        ws.merge_cells(start_row=title_row, start_column=3, end_row=title_row, end_column=7)
        for col, title in zip(range(3, 8), headers):
            ws.cell(title_row + 1, col).value = title
        ws.cell(title_row + 1, 2).value = "n/a"
        for i in range(12):
            r = first + i
            ws.cell(r, 2).value = ws.cell(3 + i, 2).value
            n = sum(st["n"][i] for st in stats)
            pool = [h for st in stats for h in st["each"][i]]
            if n:
                ws.cell(r, 3).value = n
                ws.cell(r, 4).value = round(sum(st["total"][i] for st in stats), 1)
                ws.cell(r, 5).value = round(sum(st["weekday"][i] for st in stats), 1)
                ws.cell(r, 6).value = f"=D{r}/C{r}"
                ws.cell(r, 7).value = round(statistics.median(pool), 1)
            else:
                for col in range(3, 8):
                    ws.cell(r, col).value = None
        ws.cell(total, 2).value = "Total"
        for col in "CDE":
            ws[f"{col}{total}"] = f"=SUM({col}{first}:{col}{last})"
        ws[f"F{total}"] = f'=IF(C{total}=0,"",D{total}/C{total})'
        year_pool = [h for st in stats for month in st["each"].values() for h in month]
        ws[f"G{total}"] = round(statistics.median(year_pool), 1) if year_pool else None
        for col in range(2, 8):
            font = copy(ws.cell(total, col).font)
            font.b = True
            ws.cell(total, col).font = font
    for i in range(12):
        r1, r3 = 3 + i, 63 + i
        ws.cell(r1, 3, reported[i])
        ws.cell(r1, 4, minimum_criteria[i])
        ws.cell(r1, 5, f"=IF(C{r1}=0,\"\",D{r1}/C{r1})").number_format = "0%"
        ws.cell(r1, 6, moved_in[i])
        ws.cell(r1, 7, sprint_defects[i])
        ws.cell(r1, 8, closed[i])
        ws.cell(r1, 9, code_change[i])
        ws.cell(r1, 10, f"=IF(C{r1}=0,\"\",I{r1}/C{r1})").number_format = "0%"
        ws.cell(r1, 11, moved_out[i])
        ws.cell(r1, 12, f"=IF(C{r1}=0,\"\",K{r1}/C{r1})").number_format = "0%"
        ws.cell(r1, 13, f"=IF(C{r1}=0,\"\",1-L{r1})").number_format = "0%"
        ws.cell(r3, 3, f"=N(C{43 + i})")
        ws.cell(r3, 4, POINTS_PER_TRIAGE)
        ws.cell(r3, 5, f"=C{r3}*D{r3}")
        ws.cell(r3, 6, f"=E{r3}/{POINTS_PER_TRIAGE}*{DAYS_PER_TRIAGE}")
    # Table 4 block: row 61 title, row 62 headers, rows 63-74 months, row 75 total, row 76 footnote
    for col in range(3, 7):
        ws.cell(61, col)._style = copy(ws["C41"]._style)
    ws["C61"] = "Estimated effort for defects with code change"
    ws.merge_cells("C61:F61")
    ws["C62"] = "defects with a code change"
    ws["D62"] = "story points per item"
    ws["E62"] = "total points"
    ws["F62"] = "assumed total days [1]"
    ws["B75"] = "Total"
    ws["C75"], ws["E75"], ws["F75"] = "=SUM(C63:C74)", "=SUM(E63:E74)", "=SUM(F63:F74)"
    ws["C76"] = "[1] 2 points = 1 day (12 hours)"
    # Table 5 (velocity): row 78 title, row 79 headers, rows 80-91 months, row 92 total, rows 93-94 footnotes, styled like table 4
    for src, dst in [(61, 78), (62, 79), *[(63 + i, 80 + i) for i in range(12)], (75, 92), (76, 93), (76, 94)]:
        for col in range(1, 8):
            ws.cell(dst, col)._style = copy(ws.cell(src, col)._style)
            ws.cell(dst, col).value = None
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row == 78:
            ws.unmerge_cells(str(rng))
    ws["C78"] = "Velocity (Stories and Tasks plus bug points)"
    ws.merge_cells("C78:F78")
    ws["C79"], ws["D79"], ws["E79"], ws["F79"] = "velocity for the month [1]", "bug points [2]", "total velocity", "bug velocity %"
    for i in range(12):
        r = 80 + i
        ws.cell(r, 2, ws.cell(3 + i, 2).value)
        ws.cell(r, 3, velocity[i])
        ws.cell(r, 4, f"=E{63 + i}")
        ws.cell(r, 5, f"=C{r}+D{r}")
        ws.cell(r, 6, f'=IF(E{r}=0,"",D{r}/E{r})').number_format = "0%"
    ws["B92"] = "Total"
    ws["C92"], ws["D92"], ws["E92"] = "=SUM(C80:C91)", "=SUM(D80:D91)", "=SUM(E80:E91)"
    ws["F92"] = '=IF(E92=0,"",D92/E92)'
    ws["F92"].number_format = "0%"
    ws["C93"] = "[1] Jira Story Points of Stories and Tasks resolved in the month; unpointed counts as 0; defects and triage tasks excluded."
    ws["C94"] = "[2] Table 4 total points (assumed 2 points per defect with a code change), counted in the month work started."

    for col in "CDFGHIK":
        ws[f"{col}15"] = f"=SUM({col}3:{col}14)"
    ws["E15"] = '=IF(C15=0,"",D15/C15)'
    ws["J15"] = '=IF(C15=0,"",I15/C15)'
    ws["L15"] = '=IF(C15=0,"",K15/C15)'
    ws["M15"] = '=IF(C15=0,"",1-L15)'
    for col in "EJLM":
        ws[f"{col}15"].number_format = "0%"

    build_charts(wb, ws)
    wb.save(args.xlsx)
    print(f"Updated {args.xlsx}")


if __name__ == "__main__":
    main()
