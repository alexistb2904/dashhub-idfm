from collections import defaultdict
from dataclasses import dataclass
from math import ceil

DAY = 86400
SOFT_LIMIT = 960
NARROW_SECS = 300
GLOBAL_SECS = 120
MIN_GROUP = 4
STOP = "stop-monitoring"
LINE = "requete-ligne"
GLOBAL = "estimated-timetable"
TRAFFIC = "general-message"


def cadence(product, sources, nominal=NARROW_SECS):
    base = GLOBAL_SECS if product == GLOBAL else nominal
    return max(base, ceil(DAY * sources / SOFT_LIMIT))


def daily_calls(sources, seconds):
    return ceil(DAY * sources / seconds) if sources else 0


@dataclass
class Plan:
    stop_source: dict
    line_source: dict
    forecast: dict
    global_active: bool


def plan_departures(scopes, expected_lines, nominal=NARROW_SECS):
    stop_lines = defaultdict(set)
    unconstrained = set()
    boards = set()
    scopes = tuple(scopes)
    for _, stop, lines, _, whole, _ in scopes:
        if stop:
            stop_lines[stop].update(lines)
            if not lines:
                unconstrained.add(stop)
        if whole and lines:
            boards.add(lines[0])

    grouped = defaultdict(set)
    for stop, lines in stop_lines.items():
        if stop not in unconstrained and len(lines) == 1:
            grouped[next(iter(lines))].add(stop)
    shared = boards | {line for line, stops in grouped.items() if len(stops) >= MIN_GROUP}
    covered = {stop: line for line in shared for stop in grouped.get(line, ())}
    narrow_count = len(stop_lines) - len(covered)
    forecast = {STOP: daily_calls(narrow_count, nominal), LINE: daily_calls(len(shared), nominal)}
    overloaded = max(forecast.values()) > SOFT_LIMIT

    chosen = {}
    if overloaded:
        for stop, lines in stop_lines.items():
            wanted = set(expected_lines(stop)) if stop in unconstrained else lines
            if wanted:
                chosen[stop] = (GLOBAL, tuple(sorted(wanted)))
    else:
        chosen = {stop: (LINE, (line,)) for stop, line in covered.items()}

    board_source = {line: GLOBAL if overloaded else LINE for line in boards}
    global_active = overloaded and bool(chosen or boards)
    if global_active:
        forecast[GLOBAL] = daily_calls(1, GLOBAL_SECS)
    return Plan(chosen, board_source, forecast, global_active)
