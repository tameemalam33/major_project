# Supabase recovery runbook

## Backup and approval gate

The restored Mediqo project was confirmed to be a development project with
synthetic data. A verified backup is still required before live migrations.
Live database migrations, Storage configuration and live synthetic-account
creation each require explicit approval.

1. Open the existing project in Supabase and go to **Database → Backups**.
   Confirm the available recovery point covers the current database after
   restoration. Record its timestamp and timezone. Verify the restore path on
   an authorized isolated destination before relying on it.
2. If there is no usable managed recovery point, make a logical backup with the
   [Supabase CLI backup procedure](https://supabase.com/docs/guides/platform/migrating-within-supabase/backup-restore).
   Use **Connect → Session pooler** from the intended project. Set
   `MEDIQO_BACKUP_DB_URL` securely in the local PowerShell session with the
   password filled in. Keep the URL and backup files outside the repository and
   out of chat and logs. Run these commands from a private, encrypted backup
   directory with the current CLI and a working Docker runtime.

   ```powershell
   supabase db dump --remote="$env:MEDIQO_BACKUP_DB_URL" -f mediqo-roles.sql --role-only
   supabase db dump --remote="$env:MEDIQO_BACKUP_DB_URL" -f mediqo-schema.sql
   supabase db dump --remote="$env:MEDIQO_BACKUP_DB_URL" -f mediqo-data.sql --data-only --use-copy -x storage.buckets_vectors -x storage.vector_indexes
   Remove-Item Env:MEDIQO_BACKUP_DB_URL
   ```

   Check the target and exit status of every command before proceeding. Follow
   the provider restore procedure against an authorized isolated database.
   Verify that data was restored, the Django migration history ends at the
   expected migration, and the existing Mediqo tables and constraints are
   present. Capture the restore timestamp and evidence of the checks. Supabase
   database backups and logical exports do not copy the bytes of Storage
   objects. Retain any required Storage data and project-level settings
   separately using the approved procedure.
3. Request explicit approval for the existing project's migration plan after
   verifying recovery. Run `python manage.py check` and
   `python manage.py migrate --plan` with the intended settings. After approval,
   use normal Django migration execution. Stop on any failure and inspect the
   failure before attempting recovery. The backup is the recovery mechanism for
   lost data. Reverse migrations can drop new tables or remove new columns.

After database synchronization and separate approval for Storage, follow
[Phase 5.1B operations](PHASE_51B_OPERATIONS.md) to configure the private bucket,
review and apply the restrictive policy, and verify synthetic account and file
flows.

## Supabase HTTPS trust

The Windows workstation's observed HTTPS chain for Supabase used the
`Avast Web/Mail Shield Root`. It was already in the Windows ROOT store and
absent from certifi. The original HTTPX connection returned certificate
verification error 20, while the same hostname verified under Windows trust.
No explicit proxy or CA-path environment override was active during the check.

The backend's Supabase SDK and Vault streaming client use a scoped Python
system-trust TLS context. On Windows this uses the existing OS certificate
stores. Python verifies the certificate chain and the requested hostname.
The same approach uses system trust in Linux deployment environments. Ensure
the OS CA store is current through the workstation or deployment administrator.
No application certificate is downloaded or installed by this code. If the
machine's TLS chain or issuer changes unexpectedly, have it reviewed through
the machine's trusted certificate management process.
