"""Pruebas del cliente de YouTube: la clave de la API nunca debe llegar a los logs."""
import logging

from app.services import youtube_client  # noqa: F401  (al importarlo se silencia el logger de httpx)


def test_httpx_request_logs_never_carry_the_api_key(caplog):
    """httpx loguea la URL completa (con `key=`) en INFO; el cliente de YouTube debe silenciarlo."""
    assert logging.getLogger("httpx").level == logging.WARNING
    with caplog.at_level(logging.INFO):
        logging.getLogger("httpx").info('HTTP Request: GET https://x/videos?id=a&key=SECRETA "HTTP/1.1 200 OK"')
    assert "SECRETA" not in caplog.text
