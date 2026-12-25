"""Noninteractive access check for the pinned icloudpd 1.36.2 source library."""
import json
import logging
from pathlib import Path
import sys

from pyicloud_ipd import PyiCloudService
from pyicloud_ipd.exceptions import PyiCloudAPIResponseException


class Session(PyiCloudService):
    def _validate_token(self):
        try:
            return super()._validate_token()
        except PyiCloudAPIResponseException as exc:
            if str(getattr(exc, "code", "")) != "421" and "(421)" not in str(exc):
                raise
            # The CLI otherwise requests a password on 421. Apple must still
            # accept the saved token and grant access to the Photos service.
            print("Refreshing the existing Apple session once.", flush=True)
            self._authenticate_with_token()
            return self.data


def check_access(service):
    if service.data.get("termsUpdateNeeded"):
        raise SystemExit("Apple requires review of updated iCloud terms. Open iCloud.com yourself before retrying. No new password requested.")
    if service.requires_2fa or service.requires_2sa:
        raise SystemExit("Apple requires interactive verification. No automatic retries.")
    if service.data.get("dsInfo", {}).get("isWebAccessAllowed") is False:
        raise SystemExit("Apple reports iCloud web access is disabled.")
    if "PrimarySync" not in service.photos.private_libraries:
        raise SystemExit("The default Photos library is unavailable. No files requested.")


def main():
    logging.disable(logging.CRITICAL)
    state = Path(__file__).resolve().parent / "state" / "photos"
    try:
        cfg = json.loads((state / "account.local.json").read_text(encoding="utf-8-sig"))
        cookies = (state / cfg["cookies"]).resolve()
        if cookies.parent != state or not cookies.is_dir():
            raise SystemExit("Invalid Apple session folder.")
        service = Session("com", cfg["email"], lambda: None, cookie_directory=str(cookies))
        check_access(service)
        print("Apple Photos access verified without a password prompt.")
    except Exception as exc:
        # Never print Apple responses, cookies, account identifiers or session tokens.
        sys.exit("Could not confirm Apple Photos access: " + type(exc).__name__)


if __name__ == "__main__":
    main()
