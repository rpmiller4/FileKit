# Read-only Messages attachment inventory

On Windows, use Messages-Audit.cmd after iMazing finishes a backup. The command uses the existing FileKit Python environment. It reads the configured iMazing backup locations, checks finished unencrypted backup roots, and stores aggregate JSON reports under state/messages. It does not request device access, transfer files, change sync settings, or open the contents of attachments. Leave iMazing backups idle during a scan. Encrypted snapshots require a supported iMazing export. Do not disable encryption.

For a faster current-backup check, run `.tools/session/Scripts/python.exe -I Messages/audit.py --report`. Add `--history` to search dated iMazing differential folders for possible copies. Run `.tools/session/Scripts/python.exe -I Messages/test_audit.py` for offline fixtures.

## Interpreting the counts

The denominator is distinct attachment rows linked to messages in the current backup, including sent and received items. A row linked to several messages counts once. The auditor uses media MIME types and fallback extensions. It separates stickers, hidden records and unlinked rows. Images can include screenshots, GIFs and other graphics. This is not a count of unique photographs. Records missing from the database itself or created after the backup are outside scope.

A current match requires a manifest path, a physical file, and a positive size matching the attachment record. Size differences, absent manifest entries and missing paths remain unresolved. A cloud record identifier does not prove a file is still available from Apple.

Older iMazing folders contain changes across snapshots. A historical candidate has the same path-derived file ID and expected nonzero length. One record counts at most once across all versions. Candidates are not proof of identical content, snapshot completeness or restorability. Use iMazing to access historical backups. Never rearrange its version folders. This audit does not read message bodies, record contact names, decrypt backups or prove media integrity.

## Finding dates on the phone

Messages-Audit.cmd includes --dates. The resulting standalone HTML file stays in state/messages alongside the aggregate JSON. It contains message timestamps, sent or received direction, private numeric thread labels, attachment record numbers, expected lengths and candidate version dates. Keep it private. It does not include names, phone numbers, message bodies or attachment contents. Filtering by conversation uses the database thread number, which the phone does not display.

The additional search checks historical SMS databases for a matching attachment GUID when paths changed. It requires a file of the recorded historical size and treats it as a candidate only when the current expected length also matches. A size difference stays unresolved as a possible variant. The folder date identifies a storage location and does not guarantee that opening that snapshot in iMazing will show the item. Use iMazing for restoring or exporting.

Start with Unresolved and select Videos. Then check Images, using Busiest days or a single thread. Use the message timestamp, not the capture date. Open an important attachment on your iPhone to check it downloads. After a new completed backup, rerun the audit and compare results. Scrolling alone cannot confirm the attachment was downloaded.

## Consolidating actual attachments

Run Messages-Consolidate.cmd on Windows when iMazing is idle. It uses the existing FileKit restore environment with Pillow, pillow-heif and PyAV. Messages-Progress.cmd displays live totals. Messages-Report.cmd writes a private snapshot of current coverage. No command uploads message content. Keep the local state folder private and outside synced folders. The consolidated media are ordinary unencrypted local files.

The copier and the separate decoder both run at idle CPU priority, one file per worker at a time. They share no cloud credentials with the photo queue. messages.settings.json controls a free-space reserve and delay between copies. The defaults leave 200 GiB free and wait 25 milliseconds between files. The worker can still use local bandwidth. To pause at the next file boundary, create state/messages/vault/pause.txt. Rename the flag and rerun Messages-Consolidate.cmd to resume. The transfer ledger commits in groups of 25. The decoder favors smaller files and saves each completed video immediately. When both workers finish, the command produces the two CSV reports automatically. A retry checks any existing destination before reusing it. Do not modify the backup or run a new iMazing backup during a pass. If it changes, reindex before relying on the result.

The inventory reads media references from the current and available historical Messages databases. It looks up their backup file IDs across the current and dated physical stores, including the differential folders without a separate Messages database. It includes recognized images and videos with attachment file paths, even older, hidden, sticker or unlinked records. It cannot identify files with no usable reference or recover iCloud-only media. It does not include the camera roll, chat text, voice notes or documents.

For each physical match, FileKit hashes the source, checks the copy before installation, then hashes the installed object. Identical byte streams share a SHA-256 path. Different edits or encodings keep their own paths. The decoder checks the stored digest and loads the image frames or decodes the primary video stream, including frame count and corruption checks. There is no audio playback test. Unsupported or malformed media are retained for review. A matching hash proves the copied bytes agree with the local source. It cannot establish that iCloud still holds the original.

The vault lives under state/messages/vault. objects contains media by hash prefix. vault.sqlite indexes attachment references and physical versions. verified.sqlite maps sources to unique copies and decode results. The sources CSV includes every discovered source, even pending ones. The coverage CSV lists visible linked records in the latest indexed Messages database. A decoded size match is a candidate with a matching path, type and length. Variant sizes and ambiguous hashes require review. A report produced while running is provisional. Treat an interrupted pass as incomplete even if all discovered files have already been copied.

## Combined photo and Messages monitor

Photo-Progress.cmd includes iMazing status on the main screen. Press I for detail and I again for the summary. The monitor samples the local ledgers read-only every 15 seconds. The SHA-256 bar counts source files, including repeat copies. Duplicate savings measure the difference between compared bytes and unique stored bytes. The decode bar includes reviewed files and uses only the unique objects discovered so far. Its denominator can grow.

Copy and decode rates are elapsed averages since the first recorded copy, including pauses. Copy ETA uses remaining source bytes. Decode ETA combines pending bytes with one projected object per unseen device, file ID and length. This approximation only affects estimates. The two stages overlap, so the overall estimate uses the longer duration. Video mix, new backups, downtime and edits with matching sizes can change the estimate. The monitor suppresses estimates on pauses, copy errors or ten minutes without a checkpoint. A long video may also cause a checkpoint gap.
