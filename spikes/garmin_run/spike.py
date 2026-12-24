"""Spike 6: a structured running workout with heart-rate targets, uploaded through the client.

Modes (all values come from the command line; none are stored here):

  check   Upload an easy run and an interval run with custom bpm targets, read them back,
          schedule and unschedule one, delete both. Proves the format; touches no real day.
  upload  Upload the easy run and schedule it for a date, to be run on the watch.
  read    Read an activity back: the workout it ran, its laps and the time per heart-rate zone.

Examples (fictional values):

  python spike.py check --warmup-min 5 --main-min 30 --easy 110 130 \
      --reps 4 --work-min 4 --work 160 170 --recovery-min 3 --recovery 115 125
  python spike.py upload --warmup-min 5 --main-min 30 --easy 110 130 --date 2030-01-01
  python spike.py read 123456789
"""
import argparse
import json
import sys

from garminconnect import Garmin
from garminconnect.workout import (
    CustomHeartRateTarget,
    RunningWorkout,
    WorkoutSegment,
    create_cooldown_step,
    create_recovery_step,
    create_repeat_group,
    create_targeted_interval_step,
    create_warmup_step,
)

RUNNING = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}
HR_TYPE = {"workoutTargetTypeId": 4, "workoutTargetTypeKey": "heart.rate.zone", "displayOrder": 1}


def hr_step(step, lo, hi):
    """Give a warmup, recovery or cooldown step a custom bpm range (the helpers take no values)."""
    step.targetType = HR_TYPE
    step.targetValueOne = float(lo)
    step.targetValueTwo = float(hi)
    return step


def easy_run(a, name):
    steps = [
        create_warmup_step(a.warmup_min * 60, step_order=1),
        create_targeted_interval_step(
            a.main_min * 60, 2, target=CustomHeartRateTarget(lower_limit=a.easy[0], upper_limit=a.easy[1])
        ),
    ]
    steps[1].description = a.note or None
    if a.cooldown_min:
        steps.append(create_cooldown_step(a.cooldown_min * 60, step_order=3))
    total = (a.warmup_min + a.main_min + a.cooldown_min) * 60
    return RunningWorkout(
        workoutName=name,
        estimatedDurationInSecs=total,
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING, workoutSteps=steps)],
    )


def interval_run(a, name):
    work = create_targeted_interval_step(
        a.work_min * 60, 3, target=CustomHeartRateTarget(lower_limit=a.work[0], upper_limit=a.work[1])
    )
    rec = hr_step(create_recovery_step(a.recovery_min * 60, 4), *a.recovery)
    steps = [
        create_warmup_step(10 * 60, step_order=1),
        create_repeat_group(a.reps, [work, rec], step_order=2),
        create_cooldown_step(5 * 60, step_order=5),
    ]
    total = (15 + a.reps * (a.work_min + a.recovery_min)) * 60
    return RunningWorkout(
        workoutName=name,
        estimatedDurationInSecs=total,
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING, workoutSteps=steps)],
    )


def flat_steps(steps):
    for s in steps:
        if s.get("workoutSteps"):
            yield {"repeat": s.get("numberOfIterations")}
            yield from flat_steps(s["workoutSteps"])
        else:
            yield s


def summary(w):
    out = []
    for s in flat_steps(w["workoutSegments"][0]["workoutSteps"]):
        if "repeat" in s:
            out.append(f"repeat x{s['repeat']}")
            continue
        tt = (s.get("targetType") or {}).get("workoutTargetTypeKey")
        out.append(
            f"{s['stepType']['stepTypeKey']} {s.get('endConditionValue')}s {tt}"
            f" {s.get('targetValueOne')}-{s.get('targetValueTwo')} zone={s.get('zoneNumber')}"
            + (f" note={s['description']!r}" if s.get("description") else "")
        )
    return out


def expected(w):
    return summary(w.to_dict() | {"workoutSegments": [ws.model_dump(exclude_none=True, mode="json") for ws in w.workoutSegments]})


def cmd_check(api, a):
    ok = True
    for build, name in ((easy_run, "spike6 check easy"), (interval_run, "spike6 check intervals")):
        w = build(a, name)
        up = api.upload_running_workout(w)
        wid = up["workoutId"]
        back = api.get_workout_by_id(wid)
        want, got = expected(w), summary(back)
        same = want == got
        ok &= same
        print(f"\n== {name} id={wid} readback {'OK' if same else 'MISMATCH'}")
        for line in got:
            print("  ", line)
        if not same:
            print("  want:", *want, sep="\n   ")
        if build is easy_run:
            sch = api.schedule_workout(wid, a.date)
            sid = sch.get("workoutScheduleId") or sch.get("id")
            print(f"   scheduled {a.date} id={sid}; unscheduling")
            api.unschedule_workout(sid)
        api.delete_workout(wid)
        print("   deleted")
    sys.exit(0 if ok else 1)


def cmd_upload(api, a):
    w = easy_run(a, a.name)
    up = api.upload_running_workout(w)
    wid = up["workoutId"]
    back = api.get_workout_by_id(wid)
    print(f"uploaded id={wid}")
    for line in summary(back):
        print("  ", line)
    sch = api.schedule_workout(wid, a.date)
    print(f"scheduled {a.date}: {json.dumps(sch)[:200]}")


def cmd_read(api, a):
    act = api.get_activity(a.activity_id)
    s = act.get("summaryDTO", {})
    print(f"{act.get('activityName')} type={act.get('activityTypeDTO', {}).get('typeKey')}"
          f" dur={s.get('duration')} avgHR={s.get('averageHR')} maxHR={s.get('maxHR')}")
    wk = api.get_activity_workouts(a.activity_id)
    print(f"workout attached: {'yes' if wk else 'no'}")
    for w in wk or []:
        print("  ", w.get("workoutName"), w.get("workoutId"))
    laps = api.get_activity_splits(a.activity_id).get("lapDTOs", [])
    print(f"laps: {len(laps)}")
    for lap in laps:
        print(f"   lap {lap.get('lapIndex')}: {round(lap.get('duration') or 0)}s"
              f" avgHR={lap.get('averageHR')} maxHR={lap.get('maxHR')}"
              f" step={lap.get('wktStepIndex')} intensity={lap.get('intensityType')}")
    zones = api.get_activity_hr_in_timezones(a.activity_id)
    for z in zones or []:
        print(f"   zone {z.get('zoneNumber')} (from {z.get('zoneLowBoundary')}): {round(z.get('secsInZone') or 0)}s")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["check", "upload", "read"])
    p.add_argument("activity_id", nargs="?")
    p.add_argument("--warmup-min", type=float, default=5)
    p.add_argument("--main-min", type=float, default=30)
    p.add_argument("--cooldown-min", type=float, default=0)
    p.add_argument("--easy", type=int, nargs=2, default=[110, 130])
    p.add_argument("--reps", type=int, default=4)
    p.add_argument("--work-min", type=float, default=4)
    p.add_argument("--work", type=int, nargs=2, default=[160, 170])
    p.add_argument("--recovery-min", type=float, default=3)
    p.add_argument("--recovery", type=int, nargs=2, default=[115, 125])
    p.add_argument("--date", default="2030-01-01")
    p.add_argument("--name", default="Easy run")
    p.add_argument("--note", default="")
    a = p.parse_args()
    api = Garmin()
    api.login("/tokens")
    {"check": cmd_check, "upload": cmd_upload, "read": cmd_read}[a.mode](api, a)


if __name__ == "__main__":
    main()
