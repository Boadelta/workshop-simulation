"""Working-time calendar.

Simulation time is a float number of minutes since ``start_datetime``.
Activities consume *working* minutes: they pause at breaks, at the end of a
shift and on non-working days, and resume afterwards (resources stay held).
"""
from datetime import datetime, timedelta

EPS = 1e-9


def hm(text):
    """'08:30' -> 510 (minutes after midnight)."""
    h, m = str(text).split(":")
    return int(h) * 60 + int(m)


def build_segments(shifts, breaks):
    """Shifts minus breaks, merged and sorted, as (start, end) minutes of day."""
    pieces = [(hm(s["start"]), hm(s["end"])) for s in shifts]
    for b in breaks:
        bs, be = hm(b["start"]), hm(b["end"])
        cut = []
        for a, z in pieces:
            if be <= a or bs >= z:
                cut.append((a, z))
                continue
            if bs > a:
                cut.append((a, bs))
            if be < z:
                cut.append((be, z))
        pieces = cut
    pieces.sort()
    merged = []
    for a, z in pieces:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], z))
        else:
            merged.append((a, z))
    return merged


class WorkCalendar:
    def __init__(self, cfg, start_dt):
        self.start = start_dt
        self.days = set(cfg.get("working_days", [0, 1, 2, 3, 4]))
        self.holidays = set(cfg.get("non_working_dates", []))
        self.segments = build_segments(cfg.get("shifts", []), cfg.get("breaks", []))
        if not self.segments or not self.days:
            raise ValueError("Calendar needs at least one shift and one working day.")

    def to_dt(self, t):
        return self.start + timedelta(minutes=t)

    def _is_workday(self, d):
        return d.weekday() in self.days and d.isoformat() not in self.holidays

    def _locate(self, t):
        """(start, end) of the working segment containing t, or the next one."""
        dt = self.to_dt(t)
        minute_of_day = dt.hour * 60 + dt.minute + dt.second / 60 + dt.microsecond / 6e7
        midnight_t = t - minute_of_day
        for offset in range(0, 800):
            day = dt.date() + timedelta(days=offset)
            if not self._is_workday(day):
                continue
            for s, e in self.segments:
                seg_start = midnight_t + offset * 1440 + s
                seg_end = midnight_t + offset * 1440 + e
                if seg_end > t + EPS:
                    return seg_start, seg_end
        raise ValueError("No working time found in the next two years; check the calendar.")

    def next_work_time(self, t):
        s, _ = self._locate(t)
        return max(s, t)

    def finish_time(self, t, duration):
        """Clock time at which `duration` working minutes, begun at t, are done."""
        t = self.next_work_time(t)
        remaining = float(duration)
        while True:
            _, e = self._locate(t)
            available = e - t
            if remaining <= available + EPS:
                return t + remaining
            remaining -= available
            t = self.next_work_time(e)

    def working_minutes_between(self, a, b):
        total, t = 0.0, a
        while t < b - EPS:
            t = self.next_work_time(t)
            if t >= b - EPS:
                break
            _, e = self._locate(t)
            total += min(e, b) - t
            t = e
        return total
