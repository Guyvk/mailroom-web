# Persona lab (slice 48)

Ten made-up people, each with made-up mailboxes, contacts, projects and a task list (`data.py`; example.* only).
`python -m tests.personas.run [--persona id,id] [--size desktop,phone]` plays them in Chromium and writes
`out/results.json` and screenshots (git-ignored). Scoring is done by one reviewer per persona reading that output;
`python -m tests.personas.report results.json scores.json` makes the tables. Results: `docs/personas/`.

Known limits (fix in round 1): generated mail pairs any topic with any person of the persona; `Lab.seed_projects` is not
called yet; sign-in failure aborts the run.

English only (slice 63): every persona writes its mail in English; starter packs hold English words only (a stored
pack run keeps working; packs carry no language field).
