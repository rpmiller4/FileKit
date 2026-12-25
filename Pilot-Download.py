"""Launch the pinned icloudpd CLI for a bounded, copy-only sample."""
import sys
from icloudpd.cli import cli
from pyicloud_ipd.services import photos

if __name__ == "__main__":
    args = sys.argv[1:]
    allowed = {
        "--username", "--cookie-directory", "--directory", "--recent",
        "--skip-videos", "--size", "--force-size", "--live-photo-size",
        "--live-photo-mov-filename-policy", "--folder-structure", "--file-match-policy",
        "--album", "--exclude-filename", "--mfa-no-auto-push", "--password-provider",
        "--no-progress-bar", "--log-level", "--only-print-filenames", "--adp-web-access",
    }
    if any(arg.startswith("-") and arg not in allowed for arg in args):
        sys.exit("Unsupported pilot option")
    if args.count("--recent") != 1 or not 1 <= int(args[args.index("--recent")+1]) <= 500:
        sys.exit("A bounded pilot preview is required")
    # Check on each invocation. A running index only affects completeness.
    # This cannot be used for full enumeration or any deletion operation.
    photos.INDEXING_STATE_ATTEMPTS = 1
    sys.argv.append("--ignore-indexing-state")
    sys.exit(cli())
