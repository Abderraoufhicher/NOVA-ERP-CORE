from app.procurement.accounts import (
    _attachment_content_disposition,
    _safe_attachment_filename,
)


def test_attachment_filename_removes_path_quotes_and_header_controls():
    assert _safe_attachment_filename('../../evil"\r\nX-Evil: yes.pdf') == "evilX-Evil: yes.pdf"


def test_attachment_content_disposition_is_safe_and_supports_unicode():
    header = _attachment_content_disposition('../../فاتورة"\r\n.pdf')
    assert "\r" not in header
    assert "\n" not in header
    assert 'filename="' in header
    assert "filename*=UTF-8''" in header
    assert "%D9%81" in header
