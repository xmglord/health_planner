# Spike 6: a structured run on the watch

Increment 2, task 4b. Disposable. It checks that the backend can send a run with heart-rate
targets in bpm to the watch through the community client (`garminconnect==0.3.22`), that the
watch runs it and alerts on the targets, and that the activity can be read back against the
plan. Findings go to `docs/01-research.md` (task 9) and, if they change the design, to
`docs/02-architecture.md` §7.

**Passes when:**
1. `check`: an easy run and an interval run upload with custom bpm targets (on the main step,
   the work steps and the recovery steps), read back unchanged with their step notes, schedule,
   unschedule and delete.
2. On the watch, the scheduled easy run starts from the calendar, shows the bpm range of each
   step and alerts outside it.
3. `read`: the finished activity names the workout it ran, and its laps line up with the steps.

**Measured:** whether the watch alerts on the custom range, lap boundaries against step
boundaries, whether a treadmill activity keeps the link to the workout.

## Run

The image and the token volume are the ones of the Garmin write path (any image with
`garminconnect[workout]==0.3.22` and a token volume from a local login works). Values on the
command line are the prescription of the day; none are stored in the repository.

    docker run --rm -v garmin_tokens:/tokens -v "$PWD":/work:ro -w /work garmin-spike:0.3.22 \
        python spike.py check
    docker run --rm -v garmin_tokens:/tokens -v "$PWD":/work:ro -w /work garmin-spike:0.3.22 \
        python spike.py upload --warmup-min W --main-min M --cooldown-min C --easy LO HI --date YYYY-MM-DD --note "..."
    docker run --rm -v garmin_tokens:/tokens -v "$PWD":/work:ro -w /work garmin-spike:0.3.22 \
        python spike.py read ACTIVITY_ID

## Results

- 2026-12-16, `check`: passed. Both workouts read back unchanged: custom bpm on the main step,
  on the work steps and on the recovery steps inside a repeat group (the recovery helper takes
  no values, so the script sets them), step notes kept, schedule and unschedule worked, both
  deleted. Garmin stores a custom range as `heart.rate.zone` with `zoneNumber` empty.
- 2026-12-24: an easy run with warm-up, one bpm-targeted step and cool-down uploaded and
  scheduled (`--cooldown-min` added for it).
- 2026-12-24, steps 2 and 3: **passed**, on a treadmill. The scheduled run started from the watch,
  which showed the bpm range and alerted outside it (reported by the user). The activity names the
  workout it ran and brings its steps, targets and notes (`get_activity_workouts`).
- Laps line up with the steps to the second: every lap carries `wktStepIndex`. Automatic laps by
  distance also split a step, and what is recorded after the last step has no index, so a step is
  read by adding up the laps that share an index.
- `get_activity_details(maxchart=4000)` gives heart rate, speed and cadence once a second, enough to
  compute the time inside the prescribed range. Garmin's own zones do not answer that: their limits
  are the watch's, not the prescription's.
- On a treadmill, speed is the watch's estimate. When the distance is corrected after the run, the
  summary changes and the series does not.
- Not measured: an interval run on the watch.
