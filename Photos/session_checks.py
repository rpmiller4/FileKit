"""Offline renewal checks. Run with .tools/session/Scripts/python.exe -I Photos/session_checks.py."""
import runpy
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch

mod = runpy.run_path(str(Path(__file__).resolve().parents[1] / "Renew-Photos.py"))
Session = mod["Session"]
Error = mod["PyiCloudAPIResponseException"]
check = mod["check_access"]


class Cases(TestCase):
    def test_refresh_once(self):
        obj = object.__new__(Session)
        obj.data = {"test": True}
        with patch.object(mod["PyiCloudService"], "_validate_token", side_effect=Error("invalid", "421")), patch.object(Session, "_authenticate_with_token") as refresh:
            self.assertEqual(obj._validate_token(), obj.data)
            refresh.assert_called_once_with()

    def test_no_refresh_on_other_failure(self):
        obj = object.__new__(Session)
        with patch.object(mod["PyiCloudService"], "_validate_token", side_effect=Error("busy", "503")), patch.object(Session, "_authenticate_with_token") as refresh:
            with self.assertRaises(Error):
                obj._validate_token()
            refresh.assert_not_called()

    def test_terms_before_photos(self):
        with self.assertRaisesRegex(SystemExit, "terms"):
            check(SimpleNamespace(data={"termsUpdateNeeded": True}))

    def test_approval_required(self):
        with self.assertRaisesRegex(SystemExit, "interactive"):
            check(SimpleNamespace(data={}, requires_2fa=True))

    def test_no_empty_library_success(self):
        with self.assertRaisesRegex(SystemExit, "unavailable"):
            check(SimpleNamespace(data={}, requires_2fa=False, requires_2sa=False,
                                  photos=SimpleNamespace(private_libraries={})))


if __name__ == "__main__":
    main()
