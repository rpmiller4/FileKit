# Read-only Messages attachment inventory

On Windows, use Messages-Audit.cmd after iMazing finishes a backup. The command uses the existing FileKit Python environment. It reads the configured iMazing backup locations, checks finished unencrypted backup roots, and stores aggregate JSON reports under state/messages. It does not request device access, transfer files, change sync settings, or open the contents of attachments. Leave iMazing backups idle during a scan. Encrypted snapshots require a supported iMazing export. Do not disable encryption.

For a faster current-backup check, run `.tools/session/Scripts/python.exe -I Messages/audit.py --report`. Add `--history` to search dated iMazing differential folders for possible copies. Run `.tools/session/Scripts/python.exe -I Messages/test_audit.py` for offline fixtures.

## Interpreting the counts

The denominator is distinct attachment rows linked to messages in the current backup, including sent and received items. A row linked to several messages counts once. The auditor uses media MIME types and fallback extensions. It separates stickers, hidden records and unlinked rows. Images can include screenshots, GIFs and other graphics. This is not a count of unique photographs. Records missing from the database itself or created after the backup are outside scope.

A current match requires a manifest path, a physical file, and a positive size matching the attachment record. Size differences, absent manifest entries and missing paths remain unresolved. A cloud record identifier does not prove a file is still available from Apple.

Older iMazing folders contain changes across snapshots. A historical candidate has the same path-derived file ID and expected nonzero length. One record counts at most once across all versions. Candidates are not proof of identical content, snapshot completeness or restorability. Use iMazing to access historical backups. Never rearrange its version folders. This audit does not read message bodies, record contact names, decrypt backups or prove media integrity.
