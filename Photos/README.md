## C# photo pilot on Windows

This pilot handles exactly 100 stills with at least one associated Live Photo clip. It keeps all local media and never requests deletion or synchronization. It does not migrate a full library. Use a dedicated, private Drive folder and keep your original library intact.

Run from the repository root in PowerShell with the .NET 10 SDK. Start with the setup script, which checks for rclone and installs the pinned icloudpd release when absent. A different icloudpd on PATH is left untouched. The pilot requires the pinned binary under .tools. Use a Google Drive remote configured in rclone. The default is gdrive. Edit photos.settings.json before your first run to change the remote, unique folder name, batch size, transfers, free space threshold or album.

    .\Setup-Photos.ps1 -InstallMissing
    dotnet build Photos
    dotnet run --project Photos --no-build -- selftest
    .\SignIn-Photos.ps1
    .\Confirm-Photos.ps1
    dotnet run --project Photos --no-build -- next
    dotnet run --project Photos --no-build -- run
    dotnet run --project Photos --no-build -- status
    dotnet run --project Photos --no-build -- verify

Sign in at the local console only. If Advanced Data Protection is enabled, choose web approval. No password is passed to FileKit. An Apple session and account identifier are kept in state/photos. Keep this directory private and outside synced drives. An Apple sign-in alone does not establish Photos access. Confirm-Photos tests access and session reuse. On error 421 stop and refresh the local session. Never share session files or debug traces.

The self-test uses synthetic file content and local rclone, never Apple or Google. The next command pauses after one additional batch. Run resumes and finishes the pilot, rechecking previously archived batches. Status counts historical receipts only. Verify rehashes staged files and checks Drive again, without requesting Apple access or uploading. Exit code 1 means incomplete. Review the error and keep all files.

### What gets checked

* FileKit previews recent items in increments of 100, up to 500. It excludes standalone movies, requires 100 photo names and at least one motion component, and freezes the selection. If necessary the first Live Photo replaces still number 100. Select a specific album in settings if the default selection is unsuitable.
* Pairing uses the downloader's ID-suffixed names and previewed MOV files. Both components must be present. Each 25-photo batch is previewed separately before downloading. If the selection drifts the program stops. Use a stable album when new photos are arriving.
* Each attempt downloads originals to a fresh directory. An interruption before the manifest is sealed leaves that attempt intact and the next run downloads that batch again. Completed batches retain a SHA-256 inventory. No stale partial files are trusted. The free space limit is checked before each batch and is not a hard byte cap.
* Uploads use rclone copy with immutable and ignore-existing flags. Unexpected files within a batch, duplicate paths, missing checksums, local changes and Drive mismatches stop verification. A successful batch requires SHA-256 and size agreement plus rclone check --download for every file. This streams the entire batch back and consumes download bandwidth.
* State under state/photos/<destination hash> includes selection.json, batch folders, per-batch inventories, checked receipts and timestamped completion receipts. Protect these records. For a different selection, choose a fresh destination. Never reset the state to clear a warning.

The receipts cover the originals and motion files reported by the downloader. They cannot establish that Apple exposed every asset, verify visual quality or reproduce Apple Photos edits, albums and database relationships. Before relying on the archive, open restored samples and test Live Photo playback in compatible software.
