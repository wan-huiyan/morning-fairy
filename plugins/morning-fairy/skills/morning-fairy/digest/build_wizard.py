#!/usr/bin/env python3
"""The setup wizard (1.31.0): one self-contained page where the mascot you pick walks you through connecting
morning-fairy. Claude runs this, publishes the page as a claude.ai Artifact and opens it.

  python3 -I build_wizard.py --doctor doctor.json --connectors connectors.json --out setup-wizard.html
      doctor.json: the output of `doctor.py --json`. connectors.json: {"calendar", "gmail", "slack", "atlassian"},
      each the display name of that claude.ai connector in your session, or null when you have none.
  python3 -I build_wizard.py save-look ticket|nib|pip
      Saves the mascot picked on the page as your look (look.json in the data folder), through serve.py's own rules.

Secrets are only ever shown as present or missing; no token value reaches the page.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
README = "https://github.com/wan-huiyan/morning-fairy#"

# (step id, title, doctor check name) for the steps checked on the Mac
MAC = {"folder": ("Your data folder", "Data folder"), "projects": ("Your projects (clients.json)", "clients.json")}
# (step id, title, connectors key, tool, input, skippable) for the steps checked live on the page
LIVE = {"calendar": ("Google Calendar", "calendar", "list_calendars", {"pageSize": 1}, False),
        "gmail": ("Gmail", "gmail", "list_labels", {}, False),
        "slack": ("Slack", "slack", "slack_read_user_profile", {"response_format": "concise"}, True)}
ORDER = ("folder", "calendar", "gmail", "slack", "projects")
# README anchors are derived from the real headings (GitHub drops the emoji but keeps the space before it,
# so an emoji heading starts with a hyphen).
OPTIONAL = (("tempo", "Tempo hours", "Tempo buttons", "-timesheet-hours-optional-off-by-default"),
            ("chrome", "Claude in Chrome", None, "-where-the-data-comes-from"),
            ("github", "GitHub", "GitHub CLI (gh)", "-where-the-data-comes-from"),
            ("scout", "Scout", None, "-scout-optional-off-by-default"),
            ("spend", "Cloud spend", "Cloud spend (gcloud, bq)", "-cloud-spend-optional-off-by-default"),
            ("start", "Start in Claude", "start.json", "-start-in-claude-optional-macos-off-by-default"))


def _check(doctor, name):
    c = next((c for c in (doctor or {}).get("checks") or [] if isinstance(c, dict) and c.get("name") == name), None)
    if c is None:
        return {"status": "missing", "detail": "not checked", "fix": "say \"recheck my setup\" to Claude"}
    return {"status": str(c.get("status") or "missing"), "detail": str(c.get("detail") or ""), "fix": str(c.get("fix") or "")}


def _mac(sid, title, doctor, name):
    return dict({"id": sid, "title": title, "kind": "mac", "server": None, "tool": None, "input": None,
                 "skippable": False}, **_check(doctor, name))


def _live(sid, title, server, tool, inp, skippable):
    return {"id": sid, "title": title, "kind": "connector", "status": "live", "detail": "", "fix": "",
            "server": server or None, "tool": tool, "input": inp, "skippable": skippable}


def wizard_steps(doctor, connectors):
    """The page's steps: the essentials in order, then the optional cards (Tempo hours in full)."""
    connectors = connectors or {}
    ess = []
    for sid in ORDER:
        if sid in MAC:
            ess.append(_mac(sid, MAC[sid][0], doctor, MAC[sid][1]))
        else:
            title, key, tool, inp, skip = LIVE[sid]
            ess.append(_live(sid, title, connectors.get(key), tool, inp, skip))
    cards = []
    for cid, title, check, anchor in OPTIONAL:
        c = _check(doctor, check) if check else {"status": "off", "detail": "", "fix": ""}
        card = dict({"id": cid, "title": title, "readme": README + anchor}, **c)
        if cid == "tempo":
            card["steps"] = [
                _mac("tempo-tokens", "Your Tempo and Jira tokens", doctor, "Tempo buttons"),
                _live("tempo-atlassian", "The Atlassian connector", connectors.get("atlassian"),
                      "getAccessibleAtlassianResources", {}, False),
                _mac("tempo-route", "Logging through Tempo's API", doctor, "Tempo buttons")]
        cards.append(card)
    return {"essentials": ess, "optional": cards}
