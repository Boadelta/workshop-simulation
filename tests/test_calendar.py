from datetime import datetime
from conftest import seed
from workshop_sim.workcalendar import WorkCalendar, build_segments

START = datetime(2026, 11, 25, 8, 0)  # Wednesday


def cal():
    return WorkCalendar(seed.default_config()["calendar"], START)


def test_segments_exclude_breaks():
    cfg = seed.default_config()["calendar"]
    assert build_segments(cfg["shifts"], cfg["breaks"]) == [(480, 540), (555, 720), (810, 1020)]


def test_activity_pauses_for_tea():
    # 45 min from 08:16 -> 44 min before 09:00, 1 min after 09:15 -> 09:16
    c = cal()
    t = c.finish_time(16, 45)
    assert c.to_dt(t) == datetime(2026, 11, 25, 9, 16)


def test_activity_spans_lunch():
    c = cal()
    t = c.finish_time(4 * 60 + 30, 60)  # 12:30 start is inside lunch -> starts 13:30
    assert c.to_dt(t) == datetime(2026, 11, 25, 14, 30)


def test_rolls_to_next_day_and_skips_weekend():
    c = WorkCalendar(seed.default_config()["calendar"], datetime(2026, 11, 27, 16, 30))  # Friday
    end = c.finish_time(0, 60)  # 30 min Friday, 30 min Monday
    assert c.to_dt(end) == datetime(2026, 11, 30, 8, 30)


def test_working_minutes_between():
    c = cal()
    assert c.working_minutes_between(0, 24 * 60) == 60 + 165 + 210  # one full day
    assert c.working_minutes_between(0, 7 * 24 * 60) == 5 * 435  # Wed, Thu, Fri, Mon, Tue
