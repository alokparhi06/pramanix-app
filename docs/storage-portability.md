# Moving tenant files between storage providers

Keep the existing relative object key in each record. For example, a resume might have
the key `Candidates/123/Resume/32c54.pdf`. Use stable IDs for new keys. Keep display
names in metadata. Do not persist a provider URL, signed link, environment root or password.

The same logical key resolves at runtime using the tenant's provisioned
`storage_bucket` (for example `pmx-demo`). Preserve that value when renaming a client.
Use the authenticated tenant context. Never accept a bucket from a request parameter.
A folder boundary does not replace authorization on the file's owning record.

| Backend | Physical location for the example |
| --- | --- |
| HiDrive | `/users/<user>/Pramanix/Development/Clients/pmx-demo/Candidates/123/Resume/32c54.pdf` |
| S3 | Bucket `pmx-demo`, key `Pramanix/Development/Candidates/123/Resume/32c54.pdf` |
| Legacy local with no namespace | `MEDIA_ROOT/pmx-demo/Candidates/123/Resume/32c54.pdf` |

## Configuration

- Set `STORAGE_BACKEND=hidrive` and `STORAGE_NAMESPACE=Pramanix/Development` for a development WebDAV trial. Supply `HIDRIVE_USERNAME` and `HIDRIVE_PASSWORD` privately to the runtime. Use dedicated restricted credentials. Keep secrets out of Git, image build contexts, command history and logs.
- Check the effective Compose environment for web and workers. Explicit service environment values override env files. Remove any unnecessary dependency on MinIO when deploying WebDAV. This branch does not change Compose or start services.
- For S3 use the existing S3 configuration and provision the matching bucket per client. Leave the namespace empty for pre-existing unprefixed S3 or local keys. A namespace change also requires moving data.
- The backend choice is deployment-wide. Use distinct namespaces and credentials across environments. Existing S3 links expire on the old provider. Generate fresh download links after switching.
- Run `python -m pytest tests/test_storage_runtime.py` in the project test environment. Before rollout, check the actual WebDAV root, permissions, collection creation, upload, signed read, expiry and deletion with disposable files in two test tenants. Verify cross-tenant access is denied at the application boundary.

## Cutover and rollback

1. Inventory each tenant's keys and record byte counts and SHA-256 checksums. Back up metadata. Resolve invalid legacy keys before switching.
2. Provision destination storage. Copy through the source and destination layouts, keeping every tenant bucket and logical key stable. A config change alone never copies data.
3. Pause writers including jobs, sync the final delta including deletions, then compare per-tenant counts, sizes and checksums. Stop on mismatches.
4. Switch web and workers together. Test representative downloads, upload and removal of a disposable object and tenant permissions before resuming writes.
5. Retain the old copy during the rollback window. If reverting after writes resumed, pause writers and reconcile changes back to the old provider first. Restore the previous settings and verify before resuming.

The adapter contains no automatic migration, replication or fallback to another provider.
