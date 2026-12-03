# Demo 1 — Install-to-output (30 seconds, HR schema)

Target: **enterprise engineering + security teams on LinkedIn.**
Hook: "Realistic HR test data from your schema in one command.
       No network calls. Signed manifest. No real PII."

## Pre-recording setup

### Terminal appearance (do this once; it stays set)

Terminal.app → Settings → Profiles:

1. **Pick a readable theme**: "Pro" or "Homebrew" (dark) read best on LinkedIn's dark/light mixed feed.
2. **Font**: Menlo or Monaco, **18pt minimum** (people watch LinkedIn on phones).
3. **Window size**: Settings → Window tab → Columns: 100, Rows: 30. Keep it close to 16:9 so LinkedIn's crop doesn't chop you.
4. **Simplify the prompt** so the path doesn't distract. In Terminal, run once:
   ```bash
   export PS1='$ '
   ```
   That gives you just `$ ` instead of `luigiruiz@Luigis-MacBook-Pro synthgen-community %`. Only for this Terminal window.
5. **Clear the scrollback**: `clear && printf '\e[3J'`

### Make sure the demo files are where we expect

From this folder:

```bash
cd ~/Documents/Synthetic\ translator/synthgen-community
ls demo/
# Should show: DEMO_SCRIPT.md  LINKEDIN_POST.md  hr_schema.sql  overrides.yaml  out/
```

### Install schema-to-synth once if you haven't already

```bash
pipx install schema-to-synth
# or in a venv:
pip install schema-to-synth
```

Pre-generate the output once, so you know the exact rows that'll appear on camera:

```bash
rm -rf /tmp/demo_out
synthgen generate --schema demo/hr_schema.sql --overrides demo/overrides.yaml \
    --rows 100 --out /tmp/demo_out --format json --seed 42
```

With `--seed 42`, you get identical output every time. The employee you'll show on camera is "Amy Davenport" / salary $193,426.

## Recording (QuickTime)

1. QuickTime → File → New Screen Recording.
2. Click the record button, drag a tight box around your Terminal window. Don't record the whole screen.
3. **Click once in the Terminal window** before hitting record so keyboard focus is there.
4. Record one single take. If you flub, delete and restart — it's 30 seconds.
5. Save as `demo1.mov` to Desktop.

## The script (exactly what to type, in order)

Keep your typing deliberate — not fast. Let each line finish before the next. Short pauses between commands make it readable.

### Beat 1 (0–4s) — show the schema

```bash
clear
cat demo/hr_schema.sql | head -25
```

Viewer sees: a real HR schema with `employee_id`, `email`, `phone`,
`employee_number`, `salary`, `dept_id`, FK relationships. The word
`REFERENCES` is on screen. Hold on this for 3 beats.

### Beat 2 (4–8s) — the magic command

```bash
synthgen generate --schema demo/hr_schema.sql --overrides demo/overrides.yaml --rows 100 --out /tmp/demo_out --format json --seed 42
```

Viewer sees the policy banner (`api_calls=False`), the 3 tables parsed,
the row counts, and "Done. 300 rows total."

### Beat 3 (8–15s) — show a sample row

```bash
cat /tmp/demo_out/employees.json | python3 -m json.tool | head -15
```

Viewer sees Amy Davenport with:
- `email: russellwilliams@example.com` ← reserved domain
- `phone: +1-724-555-0114` ← 555 range
- `salary: 193426.76` ← realistic
- `status: active`

Let it sit for 3 beats so viewers can read.

### Beat 4 (15–22s) — prove FK integrity

```bash
python3 -c "
import json
emp_ids = {e['employee_id'] for e in json.load(open('/tmp/demo_out/employees.json'))}
events = json.load(open('/tmp/demo_out/payroll_events.json'))
orphans = sum(1 for e in events if e['employee_id'] not in emp_ids)
print(f'payroll events: {len(events)}, FK orphans: {orphans}')
"
```

Viewer sees: `payroll events: 100, FK orphans: 0`

### Beat 5 (22–30s) — the manifest (the enterprise hook)

```bash
cat /tmp/demo_out/.synthgen_manifest.json | python3 -m json.tool | grep -E '"(classification|source_sha256|policy)"' -A 2 | head -20
```

Viewer sees:
- `"classification": "SYNTHETIC — not personal data"`
- `"source_sha256": "..."` ← provenance
- `"policy": { "allow_api_calls": false, ... }` ← no network path at all

End recording.

## Post-production (iMovie or CapCut, 5–10 minutes)

Keep this minimal. Just four text overlays; don't over-edit:

| Time | Overlay text | Position |
|---|---|---|
| 0–4s | **"An HR schema with sensitive columns."** | Top-center |
| 4–8s | **"One command → 300 rows across 3 tables."** | Top-center |
| 8–15s | **"Emails @example.com. Phones 555 range. Salaries realistic."** | Bottom-center |
| 15–22s | **"Every foreign key resolves. Zero orphans."** | Top-center |
| 22–30s | **"No network calls. SHA-256 of your schema. Tagged synthetic."** | Top-center |

End card (last 2 seconds, static text on black background):

```
pip install schema-to-synth
```

Export at 1080p (or higher), keep under 100MB so LinkedIn doesn't re-compress it badly.

## Common things that'll trip you up on first take

- **Prompt shows your full path** → forgot `export PS1='$ '`
- **Text is too small** → bump Terminal font to 20pt+ before recording
- **Window cuts off the command** → make Terminal wider, re-run `clear`
- **`synthgen: command not found`** → use `pipx run` or activate your venv first
- **Salary shows as $73 million** → you forgot `--overrides demo/overrides.yaml`

## If you want a shorter version (15 seconds for LinkedIn Stories)

Drop Beats 1 and 4. Just: run the command → show a sample row → show the manifest classification line. The FK integrity + schema detail become "learn more → link in bio".
