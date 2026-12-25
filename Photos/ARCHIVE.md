# FileKit archive test

The Windows .NET 10 console coordinates a pinned icloudpd adapter, rclone and local SQLite telemetry. Keep the private state directory outside any synced folder. The first archive depends on the original pilot and its receipts. Keep both Drive folders and local checkpoints.

## Commands

Use the same FileKit checkout as the completed pilot. Run from the repository root. Setup-PhotoSession.ps1 installs the source library using uv and Git. If the existing Apple session works, skip interactive sign-in.

    .\Setup-Photos.ps1 -InstallMissing
    .\Setup-PhotoSession.ps1
    dotnet build Photos -c Release
    dotnet run --project Photos -c Release --no-build -- archive status
    dotnet run --project Photos -c Release --no-build -- archive run
    dotnet run --project Photos -c Release --no-build -- archive verify
    dotnet run --project Photos -c Release --no-build -- archive audit

Run resumes the existing selection. Verify reads all archive packages back from Drive and checks the referenced pilot objects by SHA-256. Audit reads local packages and checked receipts. Status shows historical counts and timing. Archive-Status.cmd opens status separately. Keep the computer awake and signed in. The console may wait for Drive throttling, timeouts and hashing of large videos.

In split mode the producer command is .tools/session/Scripts/python.exe -I -u Photos/stage.py. The optional integer after the script is a batch number at which to pause. Use archive next to check through the next unverified batch and archive send for a running producer. Do not run two producers or two Drive writers. If the producer stops with an error, inspect the error before starting it again. Use the same selection and settings when resuming.

## What is stored

archive.settings.json selects a dedicated private Drive location and an existing verified pilot. The sample is 1,000 unique items including standalone videos. Live Photo motion components do not count toward that limit. The sample can run while indexing is incomplete. The program checks the selected identities and versions on restart and stops on drift. It does not certify library completeness or cover other libraries. Keep the pinned settings while this selection is active.

Each part-NNN folder contains a standard ZIP with index.json and the smaller payloads. Media of 64 MiB or more sits next to that ZIP so a large movie can be accessed directly. The maximum batch setting is a target. An individual item may exceed it. Drive retains all packages. Local retention depends on the buffer setting. ZIP uses the store method to preserve original bytes. No media is transcoded.

The index records the source filename and date. Each logical version points to a Drive path and optionally a member inside a ZIP. The SHA-256 value is the content identity. Repeated content points to a single stored object, including content from the previous pilot. A new copy is never requested for an existing matching Drive path. A conflicting remote file stops the transfer. The archive depends on the pilot folder wherever a reference points there.

Original and available adjusted stills, Live Photo MOVs, available edited motion variants, alternate captures and original standalone movies are collected. The pinned library exposes only original standalone movies at archival quality. Edited Live Photo movies may be lower resolution. Rendered files cannot restore Apple Photos adjustment history or albums. Each primary image or standalone movie version has an XMP sidecar using available iCloud fields, which may include sensitive location data. Live motion files share their parent's context. The archive retains embedded metadata unchanged.

## Temporary local storage

By default FileKit keeps local packages. Copy buffer.example.json to buffer.local.json in the repository root and set releaseAfterPublication to true to opt in. Set it to false to keep future volumes. The setting is separate from the frozen selection settings.

FileKit needs room for a whole volume (normally 1,000 library items) and the configured free space reserve. A part passing readback is only an intermediate step. FileKit waits for the complete audit and the verified publication of the SQLite snapshot. It compares part receipts, the final inventory, both SQLite copies, current Drive hashes for the volume, pilot and snapshot, and local package SHA-256 values. Failed checks leave the packages in place. An interruption during removal can leave a partially released volume. Inspect stderr for cleanup warnings. Retry with the same explicit volume name.

From the repository root, preview first. The second command permanently releases only the listed volume's checked staging files. The final command streams all of its packages from Drive to recheck their SHA-256 values without retaining them.

    .tools/session/Scripts/python.exe -I Photos/buffer.py Photos-001
    .tools/session/Scripts/python.exe -I Photos/buffer.py --apply Photos-001
    .tools/session/Scripts/python.exe -I Photos/buffer.py --readback Photos-001

Use Archive-001 for the initial mixed volume. Keep state/photos, including library.sqlite, snapshots, selections, audit and readback receipts, the pilot, and release journals. The queue skips published volumes on restart. The release-started.json journal binds retries to the same inventory and snapshot. released.json records completion. Only individual checked ZIP and external media files in part directories are removed. This never issues a delete to Drive or iCloud. The pilot is a shared dependency and remains local. Local metadata and snapshots still grow.

After release, archive volume 1 verify streams packages against prior audited hashes. A new local media audit requires the packages. To retrieve one item, use archive volume 1 extract 74. FileKit downloads missing packages to a temporary directory, verifies each package, and checks the extracted components. Keep iCloud originals. File recovery alone does not demonstrate Apple Photos playback or restoration of editing history.

## Restoring an item

With local checkpoints and access to the packages locally or on Drive, run the following, replacing 74 with the one-based selection number you want. This makes an intentional new restore copy in a unique local folder. It never uploads, imports into Photos or changes existing files.

    dotnet run --project Photos -c Release --no-build -- archive extract 74

For manual recovery from Drive, find the asset in the local audit JSON or in a part's index.json. Follow each path and member, including pilot references. Extract into a fresh empty directory and compare each SHA-256. For Live Photos, keep the paired original and motion file together, using matching filename stems and their original extensions. Keep adjusted versions in a different folder. Test on a Mac in a separate Photos library without iCloud sync. Never erase originals based on a checksum alone.

## Durability and telemetry

The private directory state/photos under the destination hash contains selection.json, the telemetry.sqlite events table, per-part inventories, readback receipts, and the final audit. The worker retries transient failures, halves concurrency under pressure and increases after healthy transfers. Retry delay is recorded separately. The Drive client counts surfaced throttles, errors, phase durations, worker count and byte totals. Internal retries inside rclone may be invisible. Failed transfers can account for bytes without committing an object. Use the verified-package total for effective throughput. Reported worker seconds overlap. Estimated completion is approximate and affected by service throttling, item sizes, storage and readback.

Only sealed batches are sent. On an interrupted acquisition an unfinished batch is re-acquired. Failed work remains in private .pending or .partial paths for inspection. These files are not part of the archive. Resume rechecks sealed local packages and current Drive hashes, skipping a prior readback only when its receipt and hashes agree. Verification reads back all archive objects. Unresolved UUID matches are listed in the audit for manual review. A shared UUID is evidence of pairing, not a playback test.

Offline checks use .tools/session/Scripts/python.exe -I Photos/archive_checks.py and the pilot tests in Photos/README.md.

## Completion map and SQLite inventory

Run Archive-Map.cmd and open the printed Completion.html path. Pick a day to see one square per item. Drag the history slider to replay checkpoints. Green 0/0 means the selection has no matching items that day. The selection can start and end mid-day. A reported library total cannot establish which days are empty across the library.

Use these commands after building Release. Keep the database private. It includes filenames, dates, component hashes and storage paths.

    dotnet run --project Photos -c Release --no-build -- archive map
    dotnet run --project Photos -c Release --no-build -- archive manifest
    dotnet run --project Photos -c Release --no-build -- archive publish

The manifest command refreshes state/photos/library.sqlite from local inventory and receipts. Each verified group also refreshes the database. The day_completion view groups selected items by capture day. Live Photos count once. The optional state/photos/library-counts.local.json records dated estimates. Change the date and totals as the library grows. Earlier observations remain in reported_counts.

    {"asOf":"2026-01-01","photos":100,"videos":15,"source":"user reported","hidden":"unknown","shared":"unknown","special":"unknown"}

After a completed run and audit, publish creates a consistent SQLite snapshot under state/photos and stores it under FileKit-Photos/Manifests on Drive using its SHA-256 as the version. It checks the remote digest and reads the file back. Repeat publish after future changes. The local database is the working copy. Drive stores snapshots and has no live database writer. Keep the pilot and archive media folders, checkpoints and credentials separate. A snapshot supplies the inventory and locations, without media or login sessions.

The test selection stays fixed at 1,000 items. The database can record multiple runs. Whole-library discovery, automatic reconciliation of changes and coverage of hidden, shared or special collections remain untested.

## Photos-first queue

Selection exhausts each older scan window before prioritizing smaller files in the next one. This avoids rescanning from the beginning because a large item was left behind. The last pass still checks earlier windows for late arrivals.

### Edited Live Photo exceptions

If the original pair and the edited JPEG share exactly one identifier, a supplemental MP4 without an identifier can be retained as a separate rendition. It never counts as a verified Apple Live Photo pair. The audit rechecks hashes and MP4 type, decodes both videos, compares frame counts and durations, and requires a close match to a detailed edited still. The visual check compares 64 by 48 grayscale samples. A mean absolute difference above 5 levels for every frame fails. This is a consistency check, not proof of Apple Photos compatibility.

The checker needs PyAV and Pillow under .tools/restore/Scripts/python.exe. Missing dependencies, conflicting identifiers or failed comparisons leave the item under review and block publication. Inspect the audit, then use archive volume NUMBER extract ITEM for a separate restore. Re-run archive volume NUMBER audit and confirm review is zero before resuming. Original packages stay immutable. The unpaired_renditions SQLite table records the component hash and check results. Extracted MP4s receive an .mp4 extension even when the archived name was incorrect.

The two capture-year tracks show known photo and standalone video coverage on the same time scale. The newest verified date can come from a recent sample. The queue date is the newest verified capture in older volumes. Neither date proves earlier dates are complete. Unknown periods and undated deferrals need reconciliation.

Press T to open state/photos/Capture.html. Select a year, month, day or hour to narrow the list. Use This month for recent captures and Queue month for the older selection. File names are hidden visually by default but present in the private HTML. Keep that file local. The monitor rewrites it at checkpoints. Refresh the browser to see updates. When capturing project history, use screenshots with names hidden and review them before sharing.

Open Photo-Progress.cmd for a read-only monitor. Q closes only the monitor. M opens the latest available folder map. Each Photos-NNN is a physical Google Drive folder and an independent publication checkpoint for up to 1,000 photos. Numbers show processing order. Capture dates can overlap. Each part-NNN subfolder is a smaller transfer batch, normally up to 80 items or a 512 MiB target. Keep the folder names and hierarchy intact because SQLite records the object paths. Use T to browse by date.

The local stage bar counts items packaged on disk. Drive check counts items with successful readback receipts. Publication follows the full audit and verified manifest upload. The time bar estimates current folder readback. The photo ETA uses median elapsed seconds per item over the last five published photo folders, including final checks and any delays during those folders. Future pauses and the standalone video pass are excluded. The capture strips summarize known dates. Unknown items may still exist in any year.

New volume plans identify individual Apple asset records. Multiple records can share an original while retaining separate edits and metadata. Legacy plans used master identifiers. They remain immutable. Review additional versions of already verified legacy masters separately during reconciliation.

The practical preference is to protect as many photos as possible early. Work from the older end of the main library in windows. Within each window prefer earlier capture years, then smaller total bytes including edits and motion. Keep a Live Photo together even if its video is large. A larger still can wait for the next volume. Standalone videos remain important and are deferred for a separate pass. Their IDs and selection exceptions are recorded privately in deferred files. The queue does not automatically start the video pass.

Order changes what is recoverable after an interruption and how quickly the verified count grows. It has no effect on the verification standard. FileKit freezes each selection, uses asset identity and prior verification receipts to skip earlier work, and revisits boundary windows. An exhaustive pass at the end looks for gaps and new arrivals. Only the visible main collection is scanned. Check exceptions, other collections and edits to previously verified items separately. Asset IDs alone do not detect later edits. A local checkpoint or 100% within one selection cannot establish full library coverage.

Use this after the pilot and original sample have been verified and indexed. Review progressive.settings.json before the first volume. Leave it unchanged during resume. The queue keeps local media, reserves 50 GiB by default, and writes each volume under its own Drive folder. A full volume holds 1,000 photos. A smaller final volume stops the queue for review. The next volume requires a successful audit and SQLite snapshot readback. An empty scan, missing original on resume, authentication failure or exhausted retries can stop progress. Check the log and resume from the existing state.

    dotnet run --project Photos -c Release -- archive photos
    dotnet run --project Photos -c Release -- archive volume 1 status
    dotnet run --project Photos -c Release -- archive volume 1 map

If a separate transfer is already sending and publishing volume 1, use archive photos --after 1 to wait up to two hours for its verified publication before continuing. The queue stops if that receipt never arrives.

Pause-Photos.cmd requests a stop at the next volume boundary. Continue-Photos.cmd resumes in the console. Only run one queue. Replace 1 with the current volume number for status or the map. Commands without a volume, including replica-plan and replica-copy, still address the initial sample. The SQLite database accumulates volume inventories. Snapshot receipts are kept in published.json under each volume.

## Optional Dropbox replica

Use replica.settings.json to choose a Dropbox remote and a snapshot. The default "only" uses the original publication receipt when available and otherwise requires a single local FileKit snapshot. Set snapshot to a specific 64-character SHA-256 to override it. Keep the original archive settings and receipts. This workflow covers the configured archive, its pilot and one published manifest.

    dotnet run --project Photos -c Release -- archive replica-plan
    dotnet run --project Photos -c Release -- archive replica-test

The plan reads local receipts and the manifest. The test uses synthetic files on disk. Neither command opens a cloud connection. For a real copy, configure a Dropbox remote named dropbox in rclone and run this separately when ready.

    dotnet run --project Photos -c Release -- archive replica-copy

Keep the computer online during the relay. FileKit checks the Drive hashes, reads back existing target files, then streams missing objects through rclone. It reads the Dropbox objects back for SHA-256 verification and saves a local receipt. Allow roughly one archive download plus one upload and a further archive download for verification on an empty destination. Resume with the same command. Interrupted files may restart. Conflicts stop the operation. No sync, deletion or extraction is involved.

The replica preserves the packed layout, embedded metadata, Live Photo companions, XMP and original Drive references in SQLite. Cloud upload dates can differ. When locating media on Dropbox, replace the source remote prefix with the target remote. Automatic restore from Dropbox is outside this command.

## Photo timeline

Run Archive-Timeline.cmd or dotnet run --project Photos -c Release -- archive timeline. The console prints the path to Coverage.html in the private state folder. Open it in a browser. New archive runs also regenerate this offline snapshot after verified groups. Reload the page after a new checkpoint. The output contains capture dates and item numbers, so keep it private.

Choose a period to move from yearly or monthly totals through days and hours to individual items. Expand an item to see its part, size and available edits. Use verification history to replay progress or jump to the latest receipt. This records verified coverage within this sample, not the entire library. No captured images, filenames, precise locations or account IDs are embedded.

## Google Drive service-level audit

New limit rows in attempts.csv record allowlisted rclone diagnostics when present. They describe underlying attempts and are excluded from the attempt denominator. Generic rateLimitExceeded alone cannot attribute the issue to a specific quota. Keep a separate record of the exact quota message when available. Check the [rclone client setup](https://rclone.org/drive/#making-your-own-client-id) before comparing shared and dedicated projects.

    dotnet run --project Photos -c Release -- archive drive-audit
    dotnet run --project Photos -c Release -- archive drive-audit 2026-12

This offline command reads archive telemetry for the requested UTC calendar month, defaulting to the current month. It saves a timestamped ZIP in state/photos/drive-audits. The CSV uses local clock observations and volume aliases. Review before sharing. Preserve original logs, the applicable agreement, support correspondence and provider evidence separately. Checksums detect changed exports only when compared with a trusted copy.

The denominator is completed rclone invocations for listing, folder creation, copy and readback. FileKit classifies failures from diagnostic text. Hidden retries, simultaneous operations, shared client quotas, network problems and partial transfers limit attribution. Elapsed seconds and planned waits cannot be counted as service downtime. The [Drive API quota guide](https://developers.google.com/workspace/drive/api/guides/quotas) explains backend limits. The [API terms](https://developers.google.com/terms) give no general API availability commitment.

For the [published Workspace SLA](https://workspace.google.com/terms/sla/), first confirm the covered domain, Drive edition, contract version, time boundaries and exclusions. Do not assume a consumer plan qualifies. This calculator supports only the published 99.9% monthly target and confirmed UTC boundaries. Qualifying downtime depends on Google's server-side measurement of more than 5% user errors for the domain's covered web interface. Obtain supporting evidence from Google. Neither a public incident nor local API throttling alone establishes this condition.

Copy Photos/sla.example.json to state/photos/sla-YYYY-MM.local.json and replace the example with documented intervals, one domain and service per assessment. Use UTC whole minutes with an exclusive end. Keep source references private. Include only intervals that qualify after exclusions. Flag full review only after the month closes and all evidence is accounted for. The tool merges overlaps and clips to the month. It flags a shortfall if documented minutes alone exceed the allowance. Otherwise incomplete evidence stays undetermined. No claim is submitted. Check the applicable support deadline promptly. The published Workspace SLA requires opening a case within 30 days of eligibility.

## Browse Drive by capture date

Run Organize-Photos.cmd once the archive has a published snapshot. It can run during the normal photo queue. It uses the same private Drive profile. Keep Photos at the Drive root dedicated to this export. Verify the destination is private before first use. The organizer adds files and never syncs removals. It stops on conflicting contents. Keep FileKit-Photos and the pilot intact. They remain the recovery source.

The organizer waits for the published SQLite snapshot and tries the retained local archive first, including earlier parts and pilot references. If absent, it uses the organizer cache, then Drive. Every package must match the size and SHA-256 in the published snapshot before extraction. A changed package stops the batch for investigation. Each extracted file is checked separately. The organizer logs the source and byte count. A Drive readback of the new individual files is still required. Photos/2018/04 April is an example destination using the recorded local capture date. A short stable asset suffix prevents collisions between repeated camera names. Original Live Photo stills and movies share a stem. Adjustments go under Edits and XMP sidecars under Metadata. The original bytes preserve embedded dates even when Drive displays a recent upload time. Viewing or downloading a pair in Drive does not guarantee paired playback in Apple Photos.

After comparing destination sizes and hashes and downloading the files for comparison, FileKit records the batch in state/photos/by-date/organized.sqlite. It writes a separate SQLite mapping for each finished source volume to Photos/_FileKit/Manifests and compares the uploaded bytes. The primary library.sqlite stays independent. A partially uploaded batch may be visible before verification. Use Photo-Progress.cmd for verified counts. A mapping is a historical receipt. Rerunning skips recorded batches and does not repair later changes to the date collection.

Pause-Organizer.cmd requests a stop at the batch boundary. Run Organize-Photos.cmd to resume after checking any errors. Only one organizer runs at a time. It checks for newly published volumes between volumes and exits when caught up. Run again for future additions. Numbered Photos folders take priority over the initial mixed Archive-001. Files in the pilot are included through their archive references. The organizer retains downloaded packages and extracted files locally under state/photos/by-date. Allow space for retained staging packages, the extracted files and any downloaded packages from previously released volumes. Keep the local reserve in organize.settings.json. The rate cap applies to the organizer's rclone transactions. Monitor free space before including large standalone videos.

## Earlier staging

Run Stage-Ahead.cmd while the photo queue is running. With stageAhead set to 1 in organize.settings.json, one additional folder may start after the current selection has been fully staged. Run this helper again after restarting the queue. Set stageAhead to 0 to stop scheduling new folders. The normal queue still handles staging without the helper.

The helper excludes IDs from the sealed predecessor during selection and never marks them verified. The main queue still requires publication in order. A shared staging lock prevents simultaneous writers for one folder. If the queue pauses or an audit fails, the helper can finish the selection already underway and then exits. The helper checks free space before starting each selection. The archive worker also checks its own reserve before each part. The local buffer cleanup policy is separate in buffer.local.json.

### Reading the two progress reports

The Year / Month section in Photo-Progress.cmd measures the separate Google Drive Photos collection. Press Y for counts by capture month, N and P to page, and Y again for the summary. C toggles capture years. Q only closes the monitor.

The denominator includes all components from published archive folders, including sidecars, edits and motion files. Items count original library entries. Months count as complete for the published set only. Later uploads can add more to the same month. Files only count after the entire transfer batch passes readback. The organizer reports verified files per minute and decimal MB/s across up to five recent readback intervals. The first interval starts at organizer log creation. Rates include fetching, extraction, uploading and verification. The estimate covers the current published backlog and grows with new publications. Early samples, especially those with few videos, can be misleading.

Staged ahead counts sealed items still awaiting readback in the current folder plus sealed items in the next folder. GB measures package bytes, including any already sent and awaiting verification. Selecting and packing do not count until a part is sealed. The next folder's selection can overlap the current folder's final checks.

### Adaptive rate control for the date collection

The organizer runs one rclone command at a time. It starts with six transfer slots and six checkers. Each clean verified batch increases concurrency by one up to eight. The HTTP cap starts at eight transactions per second and can recover by one per clean batch up to eight. Individual file uploads share a 10 MiB/s bandwidth limit. Each verified source ZIP is opened once per group for extraction. Every extracted file still needs a matching digest, an immutable copy, a Drive digest match and full readback.

Before each rclone command the organizer checks recent primary telemetry for Drive limits and backoff. For at least five minutes after a signal, or while the telemetry cannot be read, it reduces its own limits to at most two slots and three HTTP transactions per second. It recovers gradually after clean batches. A command already in flight finishes at its existing settings. Both jobs share hardware, bandwidth and Drive quotas. This guard cannot guarantee isolation. If contention persists, use Pause-Organizer.cmd to stop after a verified group, then Organize-Photos.cmd to resume. Leave the primary queue running.

Rclone handles immediate retries within a command. After each command FileKit checks diagnostics for Google throttles, including recovered retries, and transient failures. It halves both limits down to one and waits before the next command. Rate-limit pauses start at 15 seconds and transient pauses at five seconds. Repeated signals double the pause up to five minutes. Longer numeric Retry-After values in diagnostics take precedence. After five unsuccessful attempts the organizer stops. Permanent permission and storage errors require investigation. Successful commands are never repeated just because a retry was observed. Keep both immutable copy flags and full readback enabled.

Photo-Progress.cmd displays the organizer limits, remaining cooldown and throttled command count for this run. The private state/photos/by-date/pace.sqlite operations table records aggregate timing and rate decisions. It counts affected rclone operations, not individual HTTP responses. Raw debug output is parsed in memory only. Limits start over on restart. To adjust them, edit organize.settings.json and restart only the organizer at a batch boundary.

## Primary Drive pacing and identifying slow stages

The C# photo queue reads primary-rate.settings.json at startup. Keep progressive.settings.json unchanged for existing selections. Its original driveTransfers value is retained for snapshot compatibility. Primary limits apply to the queue's rclone commands and are separate from the year/month organizer. These are per-command caps, not an account-wide quota or a guarantee of parallel work. The queue sends available sealed parts without waiting to fill every slot.

Start at four transfers and six HTTP transactions per second. Increase each limit by one after two clean readback groups, up to six transfers and eight transactions per second. A recovered throttle still counts. After the current rclone command returns, halve both limits and wait before further work. Throttles start at 15 seconds, transient failures at five seconds, with exponential backoff up to five minutes and longer numeric Retry-After hints honored. Retry uploads only after relisting Drive and comparing the known object hashes. The original retry ceiling still applies. Limits carry across folders in one queue process. Restarting resets the limits.

The console shows the latest primary limits separately from the organizer. Recent MB/s uses the last five published photo folders where timing is available. Run .tools/session/Scripts/python.exe -I Photos/pipeline.py for the individual timings. Download counts overlapping iCloud request intervals once, including time streaming and hashing. Stage includes the download and local preparation through sealed packages. Inventory includes source enumeration. Drive upload and readback rates measure their own rclone operations. These activities overlap, so do not add the durations to estimate wall time. Full-volume audit, publication, local work between requests and network contention also affect completion. Rates measure the pipeline on this computer and cannot establish a provider-side cause.

## iCloud downloads and local preparation

Each staging process reads icloud-rate.settings.json at launch. Leave progressive.settings.json unchanged for existing selections. Downloads begin with four slots and add one per 40 clean responses up to eight. Retryable errors, timeouts and short reads halve the limit and pause new attempts across the pool. In-flight requests can finish. The worker honors Retry-After in seconds or HTTP date form, waits at least 15 seconds on HTTP 429 and retains the existing retry ceiling. To reduce contention during builds, lower maxDownloads and initialDownloads together for the next process.

The queue holds up to 16 components and 192 MiB of declared small payloads by default. Files of 64 MiB or more stream to disk. These limits exclude runtime overhead. Workers hash the media and prepare XMP concurrently. One writer handles deduplication and ZIP member order. ZIP validation and package hashing run together and both must succeed before the prepared marker is written. Drive readback remains required. Up to 15 recent successful download timing samples may be lost on a hard stop. The worker flushes timing samples on failures and batch boundaries. Resume uses the manifests independently of timing data.

Run `.tools/session/Scripts/python.exe -I Photos/pipeline.py 1-5 6-10` with your own before and after folder ranges. Compare stagedMBps for sealed package bytes per second including downloads, local preparation and checks. downloadMBps uses successful source bytes over overlapping request intervals counted once. Neither includes inventory or Drive verification. The console shows the latest reported slot limit, sealed throughput and failed attempts including rate limits for the indicated folder. Compare similar workloads and note other disk or network activity.

## Automatic exception handling

The photos queue allows one retry per fully staged, unpublished volume after a local package mismatch or conflicting listing. It checks the dedicated profile, rereads the listing and rehashes every staged package. Unknown objects, missing hashes, duplicate paths, conflicting versions, multiple damaged packages and previously checked damaged parts require review. A clean relisting gets one normal retry. Verification commands never initiate repair.

For one same-size damaged ZIP with one failing stored media member under 64 MiB, FileKit reselects the frozen iCloud versions. It fetches the affected component and checks its size and SHA-256. Only a separate reconstruction matching the entire original manifest digest and ZIP CRC can proceed. A matching damaged Drive copy must also pass a fresh byte comparison and identity check before moving to FileKit-Quarantine. The worker checks the moved object ID and preserves the local damaged bytes under state/photos/quarantine. A recovery record is separate from a verification receipt. The ordinary immutable upload, full readback, audit and publication must still pass. Inspect plan.json and recovered.json after a stop. Keep quarantined files until reviewed.

A supplemental QuickTime Bounce rendition can lack identifiers on both edited resources. Require the original MOV identifier in the original still, equal embedded capture dates, an Apple variation tag, a detailed edited JPEG matching the initial frame, and a nonstatic mirrored sequence matching the original footage. The checker bounds duration and frame count and fails closed on decode errors. The audit records unpairedBounce separately. This check does not establish that Photos will reimport the effect as an editable Live Photo.
