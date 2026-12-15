"""Spike 5: can the backend on Fly call Garmin with tokens from a local login?

Each run, without logging in again: load the tokens from the volume (seeding them once from the
GARMIN_TOKENS_SEED secret), read the latest strength activity's set count, upload a one-step
workout, schedule it a week ahead, read it back, then unschedule and delete it. It prints and
appends one JSON line per run to /data/spike_log.jsonl with each step's outcome and the access
token's expiry before and after, so a second run a day later shows whether the refresh happened
on its own. It prints counts and outcomes only, never activity data or tokens.
"""
import base64
import datetime as dt
import json
import os
import sys
import time
import traceback

from garminconnect import Garmin
from garminconnect.workout import StrengthWorkout, WorkoutSegment, create_strength_timed_step

TOKENS = "/data/garmin_tokens.json"
LOG = "/data/spike_log.jsonl"


def token_exp() -> str | None:
    try:
        tok = json.load(open(TOKENS))["di_token"]
        claims = json.loads(base64.urlsafe_b64decode(tok.split(".")[1] + "=="))
        return dt.datetime.fromtimestamp(claims["exp"], dt.UTC).isoformat(timespec="minutes")
    except Exception as e:  # noqa: BLE001 - spike: report, do not stop
        return f"unreadable: {type(e).__name__}"


def main() -> int:
    if not os.path.exists(TOKENS):
        seed = os.environ.get("GARMIN_TOKENS_SEED")
        if not seed:
            print("no tokens on the volume and no GARMIN_TOKENS_SEED")
            return 2
        with open(TOKENS, "w") as f:
            f.write(seed)
        os.chmod(TOKENS, 0o600)
    out: dict = {"at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                 "token_exp_before": token_exp(), "steps": {}}

    def step(name, fn):
        t0 = time.monotonic()
        try:
            res = fn()
            out["steps"][name] = {"ok": True, "s": round(time.monotonic() - t0, 2)}
            return res
        except Exception as e:  # noqa: BLE001
            out["steps"][name] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
            traceback.print_exc()
            return None

    api = Garmin()
    step("login_with_tokens", lambda: api.login(TOKENS))
    since = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    acts = step("list_activities", lambda: api.get_activities_by_date(since)) or []
    strength = [a for a in acts if a.get("activityType", {}).get("typeKey") == "strength_training"]
    if strength:
        sets = step("read_sets", lambda: api.get_activity_exercise_sets(strength[0]["activityId"]))
        out["active_sets_read"] = sum(1 for s in (sets or {}).get("exerciseSets") or []
                                      if s.get("setType") == "ACTIVE")
    wk = StrengthWorkout(
        workoutName="spike 5 test",
        estimatedDurationInSecs=0,
        workoutSegments=[WorkoutSegment(
            segmentOrder=1, sportType={"sportTypeId": 5, "sportTypeKey": "strength_training"},
            workoutSteps=[create_strength_timed_step("PLANK", 1, 30, exercise_name="PLANK")])],
    )
    up = step("upload_workout", lambda: api.upload_strength_workout(wk))
    wid = (up or {}).get("workoutId")
    if wid:
        day = (dt.date.today() + dt.timedelta(days=7)).isoformat()
        sch = step("schedule_workout", lambda: api.schedule_workout(wid, day))
        step("read_back", lambda: api.get_workout_by_id(wid))
        sid = (sch or {}).get("workoutScheduleId")
        if sid:
            step("unschedule", lambda: api.unschedule_workout(sid))
        step("delete_workout", lambda: api.delete_workout(wid))
    out["token_exp_after"] = token_exp()
    out["passed"] = all(s["ok"] for s in out["steps"].values())
    line = json.dumps(out)
    print(line)
    with open(LOG, "a") as f:
        f.write(line + "\n")
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
