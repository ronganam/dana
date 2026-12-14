"""The jobs addon: something Dana takes care of over days, until it is done (docs/jobs.md).

- :mod:`.store` — jobs, their steps and their waits in the database (always for one user);
- :mod:`.payloads` — a job as the clients read it (JobCard, Job, Step; tests/fixtures/jobs_web.json);
- :mod:`.runner` — waking a job (one agent run in its session ``job-<id>``), the queue, the caps, the
  session owner (what core asks about ``job-`` sessions) and the tick;
- :mod:`.waits` — what a job waits for: a watch bound to it, and the ``job_wake`` answer to watches;
- :mod:`.service` — start / change / tell / close / reopen / delete, shared by the tools and the routes;
- :mod:`.context` — the job's own prompt and chat card;
- :mod:`.tools`, :mod:`.api`, :mod:`.hooks` — the tools, the routes, the tick, Now, the briefing, providers.
"""
