# Spike 5: Garmin from Fly

Increment 2, task 2. Disposable. It checks whether the backend on Fly can call Garmin through
the community client (`garminconnect==0.3.22`) with tokens from a login made elsewhere, so the
chat can plan a session onto the watch and read its sets back without a local step. Findings go
to ADR 0008.

**Passes when**, from Fly and with no new login, `spike.py` reads a strength activity's sets,
uploads, schedules, reads back, unschedules and deletes a workout, and does it again at least a
day later, after the access token (about 22 hours) has expired, so the refresh runs on Fly.
**Measured:** the token's expiry before and after each run, whether any step asks for MFA or a
password, and any HTTP 429 or challenge page.
**Fails when** a run from Fly needs a new login, or Garmin blocks or challenges the requests; the
fallback is a local command (ADR 0008).

## Run

The tokens come from their own login, not from a copy of a workstation's: if refresh tokens
rotate, two holders of one copy would invalidate each other.

1. Log in locally into a separate volume (needs a TTY for the password and MFA; do not retry
   repeatedly on failure, failed logins trigger blocks of 48 h or more). Any image with
   `garminconnect[workout]==0.3.22` and a one-line login works; the private data repository
   keeps one.
2. Create the app and volume, seed the tokens once as a secret through stdin (never on a
   command line or on disk), deploy:

       scripts/fly.sh apps create xmglord-health-garmin-spike
       scripts/fly.sh volumes create garmin_spike_data -a xmglord-health-garmin-spike -r iad -s 1 -y
       { printf 'GARMIN_TOKENS_SEED='; <print tokens.json from the login volume>; } \
         | scripts/fly.sh secrets import -a xmglord-health-garmin-spike --stage
       scripts/fly.sh deploy -c spikes/garmin_fly/fly.toml spikes/garmin_fly

3. Run now and again a day later:

       scripts/fly.sh ssh console -a xmglord-health-garmin-spike -C "python /app/spike.py"

4. Destroy the app, which removes the volume and the secret.

Cost: one 256 MB machine and a 1 GB volume for a few days, under 0.50 USD in total.
