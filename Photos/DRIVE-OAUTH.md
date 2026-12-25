# FileKit Drive OAuth playbook

Use a separate OAuth project and a separate rclone configuration. Inside both configurations keep the same remote name, gdrive. The remote path is part of the FileKit identity used to locate frozen selections, receipts, SQLite records and staged packages. Changing it can create a different archive.

## Provision while the existing queue runs

1. Use the Google account that owns the archive. Create a dedicated [Cloud project](https://console.cloud.google.com/projectcreate) and enable Google Drive API. No billing upgrade is needed for this workflow.
2. In Google Auth Platform set the app name, support address and notification address. Review the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy). Choose External for a personal account. For Testing, add only the archive owner under Audience. Keep Testing unless the owner approves a change.
3. Under Clients create a Desktop app for rclone. Save the JSON privately when offered. Never paste the secret, authorization URL, code, token or config into chat, support tickets, screenshots or source control. Keep the download and profile outside synced and shared folders.
4. Run the following from the FileKit root on Windows. On a fresh machine create the private directory first. For initial setup create a Drive remote named gdrive using the desktop client ID and client secret in the interactive prompts. Existing FileKit objects were created by another client, so the drive.file scope can be insufficient. Full Drive access is broad and includes changing or deleting files. Review the account and permissions in the browser. Decline Shared Drive for personal My Drive. Never edit the active default profile in place.

        rclone config --config state/photos/oauth-filekit/rclone.conf

## Renew or finish a preconfigured profile

For an existing dedicated profile use the command below. Keep the current queue on its original profile while preparing the other one. If the active queue already uses the dedicated profile, wait for a checkpoint before renewing it. The local browser callback must finish in the same rclone session.

    rclone config reconnect gdrive: --config state/photos/oauth-filekit/rclone.conf

Google normally expires external Testing refresh tokens for Drive in [seven days](https://developers.google.com/identity/protocols/oauth2#expiration). Reconnect if necessary. Do not reset the manifest. Consider Production only if repeated renewals become a problem and the owner approves Google's branding and audience requirements.

## Verify identity and switch at a volume boundary

    .tools/session/Scripts/python.exe -I Photos/check_drive_profile.py

This read-only check expects the existing Photos-001 archive layout, compares every published snapshot against its local SHA-256 receipt and downloads one archived package for a full SHA-256 comparison. Stop on any mismatch. Do not start a second uploader. Request a boundary pause with Pause-Photos.cmd, wait for the current volume's audit and snapshot publication, confirm the queue lock is released, then repeat the check. If a transfer failed, inspect its log and keep all unverified packages for resume.

Run the following after the queue has stopped. Activation checks the queue lock, repeats the remote checks and creates state/photos/drive-profile.local.json with the client ID fingerprint and verification time. Run activation once. For subsequent resumes use Continue-Photos.cmd alone. It archives the pause marker and resumes the same archive.

    .tools/session/Scripts/python.exe -I Photos/check_drive_profile.py --activate
    .\Continue-Photos.cmd

FileKit archive transfers and manifest publication validate the fingerprint and set RCLONE_CONFIG for their own process and children. The default rclone configuration, standalone pilot and replica commands remain independent. The console prints the selected dedicated profile. A missing or changed credential with an active marker stops the transfer. To check the profile without a network request use the checker with --local.

Confirm the next volume number and the pilot reference check, then check for new readback receipts using Photo-Progress.cmd. Compare archive drive-audit exports across matching time windows. A dedicated project isolates project quota but Google can still enforce per-user and backend restrictions. The profile only contains Drive. Use a separately configured profile for any Dropbox workflow.

## Roll back

Pause at a boundary and wait for the queue to exit. Rename state/photos/drive-profile.local.json to an unused backup name in the same private directory. Open a fresh shell without a process-level RCLONE_CONFIG override and confirm the original remote still sees the same archive. Resume with Continue-Photos.cmd. Keep both configurations. Never run sync, purge, disconnect or delete as part of this cutover. Keep the state directory, verified receipts, pilot and archive folders.

See [rclone Drive client guidance](https://rclone.org/drive/#making-your-own-client-id) and [Google desktop OAuth credentials](https://developers.google.com/workspace/guides/create-credentials#desktop-app).
