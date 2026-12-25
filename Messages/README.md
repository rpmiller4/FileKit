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
