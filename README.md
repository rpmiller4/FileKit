# FileKit

Copy a fixed local folder to a dedicated Google Drive folder with Windows, Python 3.11+ and rclone. Keep the source untouched throughout the run. FileKit has no delete, move or sync command.

## Run in PowerShell from this directory

Use the existing settings.json for an active archive. For a fresh checkout, copy settings.example.json to settings.json and edit both paths. Confirm your account and available space with rclone about gdrive:. Use a new private destination for every different snapshot.

    python filekit.py plan
    python -u filekit.py copy
    python status.py
    python -u filekit.py verify
    python -m unittest -b

Plan reads local names, lengths and any supplied manifest. The Mbps value only drives a hypothetical estimate. Copy checks capacity, hashes in batches and sends missing files only. Status can run separately after the first inventory is saved. It compares Drive with recorded hashes without rereading local data. Rclone progress and ETA apply to the current batch. FileKit estimates remaining time from completed batches, which can vary greatly in speed.

After interruption, run copy again with the same settings. Completed matching files are skipped. Partial files may start over. Keep the computer awake, online and logged in. If rclone reports a retired shared client ID, follow [rclone's Drive setup](https://rclone.org/drive/#making-your-own-client-id) for your own client ID and reconnect the same account before resuming. Credentials belong in rclone only.

## Check before retiring any original

Wait for VERIFIED and a new verified-*.json under state. Run verify again to reread local bytes and compare all paths, sizes and SHA-256 values with Drive. Download and open representative files separately. Keep another independent backup of irreplaceable files. A checksum cannot establish whether the source export was complete or a database is restorable.

A mismatch, missing checksum, extra Drive file or changed local inventory needs investigation. Preserve both versions and the state directory. Never clear state to bypass a warning. Use a fresh destination if archiving a changed folder. Avoid concurrent writers. This copies regular file content, including dot folders. Empty folders, permissions, alternate streams and filesystem metadata are outside verification.

## Settings and photos

For a separate iPhone archive copy settings.example.json to photos.local.json. Point source at a fully downloaded local export of originals and choose a unique Drive folder. Add --settings photos.local.json to each command except tests. Keep both the still and video for Live Photos, plus any sidecars. Check counts against the phone and open downloaded samples before upgrading. FileKit cannot inspect a phone or iCloud library directly.

Leave manifest null for new exports. For a precomputed list set manifest to a relative filename and manifest_entries to its expected line count. Each line contains a SHA-256 hex digest, two spaces and the relative path with forward slashes. Other files get hashed when their batch starts. Keep local settings, inventories, logs and receipts private.

## Optional Windows x64 photo tools

Run .\Setup-Photos.ps1 to inspect prerequisites. Use .\Setup-Photos.ps1 -InstallMissing to install missing rclone via WinGet and fetch the pinned icloudpd 1.36.2 executable from its GitHub release. The script checks the local download against the release SHA-256. An existing icloudpd on PATH is reported and left alone. Setup does not sign in, read photos, configure remotes or start a transfer.

Use icloudpd in its default copy mode only. Keep credentials and cookies outside the archive. Start with a small export containing a Live Photo, an edited image and a video. Check the originals and companion files before uploading. Each completed export needs a separate fixed source folder and unique destination with its own settings. Do not point FileKit at an actively changing download directory. A verified batch confirms the exported bytes only. Library-wide reconciliation and automatic batch scheduling are pending.
See the [C# photo pilot](Photos/README.md) for the 100-photo copy, resume and full readback workflow.
See the [1,000-item C# archive workflow](Photos/ARCHIVE.md) for progressive acquisition, metadata, content reuse and verification.
Run Archive-Map.cmd to refresh the offline [completion map and SQLite inventory](Photos/ARCHIVE.md#completion-map-and-sqlite-inventory).
For ongoing uploads, see the [photos-first queue](Photos/ARCHIVE.md#photos-first-queue) and progressive.settings.json.
