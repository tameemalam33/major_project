-- Apply only in the approved Supabase project after configuring the bucket through
-- the Storage dashboard or API. This script does not change bucket data or objects.
BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM storage.buckets
        WHERE id = 'health-vault'
          AND public IS FALSE
          AND file_size_limit = 10485760
          AND allowed_mime_types @> ARRAY['application/pdf', 'image/jpeg', 'image/png']
          AND allowed_mime_types <@ ARRAY['application/pdf', 'image/jpeg', 'image/png']
    ) THEN
        RAISE EXCEPTION 'Configure the private health-vault bucket, size and MIME limits first.';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_class
        WHERE oid = 'storage.objects'::regclass AND relrowsecurity
    ) THEN
        RAISE EXCEPTION 'Storage object row-level security must be enabled.';
    END IF;
END;
$$;

DROP POLICY IF EXISTS mediqo_health_vault_server_only ON storage.objects;
CREATE POLICY mediqo_health_vault_server_only
    ON storage.objects AS RESTRICTIVE FOR ALL TO anon, authenticated
    USING (bucket_id <> 'health-vault')
    WITH CHECK (bucket_id <> 'health-vault');

COMMIT;
