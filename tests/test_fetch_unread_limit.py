from unittest.mock import MagicMock, patch

from app.config import Settings
from app.fetch import fetch_unread


def test_imap_fetch_limit_default_is_100():
    assert Settings.model_fields["imap_fetch_limit"].default == 100


def test_fetch_unread_passes_limit_to_mailbox_fetch(tmp_path):
    db_path = tmp_path / "t.db"
    mailbox = MagicMock()
    mailbox.fetch.return_value = []
    mailbox_cm = MagicMock()
    mailbox_cm.__enter__.return_value = mailbox
    mailbox_cm.__exit__.return_value = None

    with (
        patch("app.fetch.settings") as mock_settings,
        patch("app.fetch.MailBox") as mock_mailbox_cls,
        patch("app.fetch.init_db", create=True),
    ):
        mock_settings.imap_host = "imap.example.com"
        mock_settings.imap_port = 993
        mock_settings.imap_user = "u"
        mock_settings.imap_password = "p"
        mock_settings.imap_folder = "INBOX"
        mock_settings.imap_mark_seen = False
        mock_settings.imap_fetch_limit = 100
        mock_settings.db_path = db_path
        mock_mailbox_cls.return_value.login.return_value = mailbox_cm

        with patch("app.fetch.get_conn") as mock_get_conn:
            conn = MagicMock()
            mock_get_conn.return_value.__enter__.return_value = conn
            mock_get_conn.return_value.__exit__.return_value = None
            out = fetch_unread()

    assert out["ok"] is True
    assert out["limit"] == 100
    assert out["truncated"] is False
    kwargs = mailbox.fetch.call_args.kwargs
    assert kwargs["limit"] == 100
    assert kwargs["mark_seen"] is False
