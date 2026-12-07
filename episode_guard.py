#!/usr/bin/env python3
"""Guards and shared helpers for the daily publish step.

Concept selection: the concept for a publish date is the entry in daily-concepts/state.json history
whose "date" equals that date (day number = its 1-based position in history). It is NOT simply the
latest history entry, which is yesterday's concept when state.json hasn't been advanced yet.

Guards (raise GuardError, which aborts the publish before anything is rendered or written):
  1. state.json has no history entry for the publish date  -> state not advanced/selected yet.
  2. The new episode's title doesn't match the concept chosen for that date.
  3. The new episode's day number doesn't match that entry's position.
  4. The new episode's title/concept matches the previous episode's (earlier date).
  5. The spoken script's opening ("This is day N of 77, and today we're talking about X") names
     another concept from state.json instead of the one chosen for that date.
  6. episodes.json already has a different episode for the same date (would create a stray duplicate)."""
import json, os, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = Path(os.environ.get("TB_STATE", "/workspace/daily-concepts/state.json"))
REDIRECTS = ROOT / "redirects.json"

class GuardError(SystemExit):
    def __init__(self, msg):
        super().__init__(f"PUBLISH ABORTED: {msg}")

def slug(s): return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

def load_state(path=None):
    return json.loads(Path(path or STATE).read_text())

def concept_for_date(state, date):
    """Return (concept, day) chosen for `date`, or abort if state.json hasn't been advanced for it."""
    hist = state.get("history", [])
    hits = [(i, h) for i, h in enumerate(hist) if h.get("date") == date]
    if not hits:
        last = hist[-1] if hist else {}
        raise GuardError(f"daily-concepts/state.json has no concept for {date} (latest entry: {last.get('date')} "
                         f"{last.get('concept')!r}). Advance/select today's concept in state.json before publishing.")
    if len(hits) > 1:
        raise GuardError(f"state.json has {len(hits)} history entries for {date}; fix state.json first.")
    i, h = hits[0]
    return h["concept"], i + 1

def _title_concept(title):
    return re.sub(r"^\s*day\s+\d+\s*:\s*", "", title, flags=re.I)

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
def _words_to_int(s):
    if s.isdigit(): return int(s)
    parts = s.lower().replace("-", " ").split()
    n = 0
    for p in parts:
        if p in ONES: n += ONES.index(p)
        elif p in TENS: n += TENS.index(p) * 10
        else: return None
    return n

OPENING = re.compile(r"This is day ([\d]+|[a-z]+(?:[- ][a-z]+)?) of [\w\s]+?,? and today we'?re talking about ([^.\n]*)", re.I)

def check_script(text, concept, day, state):
    m = OPENING.search(text[:600])
    if not m:
        return  # no recognizable opening; title/day guards still apply
    spoken_day = _words_to_int(m.group(1))
    phrase = " " + slug(m.group(2)).replace("-", " ") + " "
    want = slug(concept).replace("-", " ")
    if f" {want} " in phrase:
        if spoken_day is not None and spoken_day != day:
            raise GuardError(f"script says day {spoken_day}, but {concept!r} is day {day} in state.json.")
        return
    others = [c for c in state.get("concepts", []) if slug(c) != slug(concept) and f" {slug(c).replace('-', ' ')} " in phrase]
    # ignore concepts that are substrings of the chosen one (e.g. "indexing" inside "secondary indexes")
    others = [c for c in others if slug(c).replace("-", " ") not in want]
    if others:
        raise GuardError(f"script opening talks about {others[0]!r}, but the concept chosen for this date is {concept!r}.")

def check_episode(date, title, day, script_text=None, episodes=None, state=None):
    """Resolve and validate the episode for `date`. Returns (concept, day)."""
    state = state or load_state()
    concept, sday = concept_for_date(state, date)
    if title is not None and slug(_title_concept(title)) != slug(concept):
        raise GuardError(f"title {title!r} doesn't match the concept chosen for {date} in state.json: {concept!r}.")
    if day is not None and int(day) != sday:
        raise GuardError(f"day {day} doesn't match state.json, where {concept!r} on {date} is day {sday}.")
    episodes = episodes or []
    prev = [e for e in episodes if e["date"] < date]
    if prev:
        p = max(prev, key=lambda e: e["date"])
        if slug(_title_concept(p["title"])) == slug(concept):
            raise GuardError(f"concept {concept!r} for {date} is the same as the previous episode ({p['date']}: {p['title']!r}).")
    same = [e for e in episodes if e["date"] == date and slug(_title_concept(e["title"])) != slug(concept)]
    if same:
        raise GuardError(f"episodes.json already has a different episode for {date}: {[e['file'] for e in same]}. "
                         "Remove the stray entry before publishing.")
    if script_text is not None:
        check_script(script_text, concept, sday, state)
    return concept, sday

def vercel_config():
    """site/vercel.json contents: fixed headers plus the permanent redirects from redirects.json."""
    cfg = {"headers": [{"source": "/feed.xml", "headers": [{"key": "Content-Type", "value": "application/rss+xml; charset=utf-8"}]},
                       {"source": "/episodes/(.*)", "headers": [{"key": "Content-Type", "value": "audio/mpeg"}]}]}
    if REDIRECTS.exists():
        r = json.loads(REDIRECTS.read_text()).get("redirects", [])
        if r: cfg["redirects"] = r
    return cfg
