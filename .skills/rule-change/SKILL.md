---
name: rule-change
description: How to change a booking or cancellation rule in Sdacha Queue — from a REG-QUEUE-2 clause to code, contract and tests.
triggers:
  - the task changes a booking, cancellation or attendance rule
  - the task changes whether a window accepts bookings
  - a threshold, refusal code or check order changes in backend/app/rules.py
  - a change to api/openapi.yaml that follows from a reglament clause
checks:
  - python3 tools/check_refs.py
  - npx -y @fission-ai/openspec@2.2.0 validate --all --strict
  - npx -y @redocly/cli@2.85.0 lint api/openapi.yaml
  - cd backend && uv run pytest -q
  - docker run --rm -v "$PWD:/w" -w /w tufin/oasdiff breaking base-openapi.yaml api/openapi.yaml --fail-on ERR
---

# Skill: change a booking rule

## Input

- A clause of the reglament edition in force (`docs/reglament/REG-QUEUE-2.md`, §N.M) or an owner
  decision D-NN from `docs/product/owner-decisions.md`.
- The change spec in `openspec/changes/<id>/`: proposal, spec delta, tasks.
- Check that the source covers the proposed action. List questions under `Open decisions`
  or add `Owner decision required` to an existing issue. If the reglament needs an amendment,
  also mark it `requires a reglament change`. Wait for the owner's answer before proceeding.

## Changes to window availability

For temporary closure, check questions 6–10 in `docs/product/PRD.md`, section 7. Clause §2.4
covers publication. Applying §2.5 would cancel the window and its active bookings. Wait for the
owner's answers and any required reglament update before writing requirements or assigning work.

1. In one OpenSpec change, cover the teacher's action in `windows` and the student's attempt in
   `booking`. Give the same example to the designer and the API author. Check both schedules in
   `design/state-map.md` before agreeing on the fields and refusal codes in `api/openapi.yaml`.
2. In `tasks.md`, assign the shared contract to one author. After regeneration, split the work
   into closing and reopening from the day schedule, and enforcing and showing the restriction.
   Link each scenario to a test. Run the tests before implementing each part.
3. Use two windows A and B. A student selects a free slot in A, then the teacher closes A with
   a reason. Check that GET shows A with that reason and its slots as unavailable. A direct POST
   using the old selection must fail without creating a booking. Check that B is unaffected and
   the teacher can find A to reopen it.
4. After reopening, run separate cases with a free slot, zero no-shows and an unbooked assignment.
   With the same server time for GET and POST, expect success at 7200 seconds and `TOO_LATE` at
   7199 (§3.4). Check the expected result independently of `booking_block`.

## Change

- `backend/app/rules.py` — pure rule functions, no database and no clock;
- `backend/tests/test_boundaries.py` — threshold boundaries;
- `api/openapi.yaml` — response shape, refusal code, contract version;
- `frontend/src/view.ts` — a state row per `design/state-map.md`.

## Do not change

- `backend/app/generated/models.py` and `frontend/src/api/schema.d.ts` — generated from the
  contract: `sh backend/scripts/gen.sh` and `npm run gen` in `frontend/`.
- `docs/reglament/**` — the owner changes the reglament.
- Expectations of already written tests.

## Steps

1. Take the reglament edition in force by metadata (`status: active`, `effective_from`), not by the
   highest number: `REG-QUEUE-3` is a draft.
2. Write a given → when → then scenario into the OpenSpec change and cite the reglament clause or
   the D-NN.
3. A new refusal code appeared — add it to the contract's `ErrorCode` with the clause it rests on.
   Order of edits: spec → contract → code.
4. Fix the rule in `backend/app/rules.py`. One function decides, and both the POST and the
   availability flags call it (see `booking_block`), so the flag in GET and the POST response never
   disagree at the same moment.
5. Put the threshold boundary in `backend/tests/test_boundaries.py`: three cases — a second before
   the threshold, exactly at it, a second after. Example: `LEAD_CASES = [(7201, 201), (7200, 201),
   (7199, 409)]`.
6. If the visible slot state changes, fix the state row in `frontend/src/view.ts` per
   `design/state-map.md`.

## Never

- Edit a test expectation to get a green run.
- Change the reglament to fit the code.
- Interpret a disputable rule yourself: stop and ask the owner.
- Hand-edit generated files.
- Say «done» until every command in `checks` has passed.
