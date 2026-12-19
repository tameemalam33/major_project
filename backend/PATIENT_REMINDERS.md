# Patient reminder worker

Run `python manage.py process_patient_reminders` from the backend directory once per minute in the application environment. Apply the corresponding Django schema before enabling the schedule. Use the same Django settings and PostgreSQL connection as the application. A managed scheduled job, cron or a Windows Scheduled Task can invoke the command. The job uses the database only.

The defaults are 100 due rows per reminder type in each pass and at most 10 passes. `--batch-size` accepts 1–500 and `--max-batches` accepts 1–100. Log the aggregate processed and notification counts, monitor last successful execution and alert on repeated failures. Keep one regular schedule. Overlap during a slow or retried execution is supported.

Medication schedules store an IANA time zone with explicit local times and inclusive treatment dates. Each valid scheduled occurrence stores a UTC instant. Ambiguous and nonexistent wall times require the patient to select a different time before saving. Follow-up reminders require explicit timestamps with offsets. Patient snoozing creates a new alert version while retaining the prescribed and scheduled times.

Each medication transaction locks the plan before claiming its occurrences. Follow-up processing locks rows and skips rows claimed by another worker. Writes use the unique recipient, kind, subject and alert version, and commit the notification with its processed marker. A database error rolls back the affected transaction. The next run retries outstanding eligible work and retains already committed rows.

Missed runs recover due medication alerts from the prior 24 hours and follow-up alerts from the prior seven days. Older alerts are marked processed without notifying. Processing leaves adherence states unchanged. Disabled plans suppress alerts due through the time of re-enabling. A closed follow-up leaves the queue. The worker honors current notification preferences, and a disabled preference consumes an eligible alert without publishing it. Inbox entries contain an event type and internal reference.
