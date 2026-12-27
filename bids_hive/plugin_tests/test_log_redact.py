import logging

from girder_bids_hive import log_redact


def test_redact_keeps_path_and_other_params():
    line = 'GET /?girderToken=Ab1zAb1z&x=1 HTTP/1.1" 200 "https://h/?girderToken=Zz9" WebSocket /notifications/me?token=T1'
    out = log_redact.redact(line)
    assert "Ab1zAb1z" not in out and "Zz9" not in out and "T1" not in out
    assert "x=1" in out and "/notifications/me?token=[redacted]" in out


def test_callback_code_and_state_redacted():
    out = log_redact.redact("GET /api/v1/oauth/keycloak/callback?state=s1&session_state=s2&iss=i&code=c3")
    assert "s1" not in out and "s2" not in out and "c3" not in out and "iss=i" in out


def test_factory_redacts_child_logger_with_args(caplog):
    log_redact.install()
    log_redact.install()  # idempotente
    with caplog.at_level(logging.INFO):
        logging.getLogger("uvicorn.error.child").info('%s - "WebSocket %s" [accepted]', "10.0.0.1", "/n/me?token=SECRET")
        logging.getLogger("cherrypy.access.123").info("GET /?girderToken=SECRET2 HTTP/1.1")
        logging.getLogger("other").info("plain %s", "text")
    text = caplog.text
    assert "SECRET" not in text and "SECRET2" not in text
    assert "plain text" in text


def test_uvicorn_access_args_keep_shape():
    log_redact.install()
    record = logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
        ("10.0.0.1", "GET", "/api/v1/x?token=SECRET", "1.1", 200), None)
    assert len(record.args) == 5 and record.args[4] == 200
    assert "SECRET" not in record.getMessage()


def test_template_with_placeholder_and_dict_args(caplog):
    log_redact.install()
    with caplog.at_level(logging.INFO):
        logging.getLogger("x").info("GET /?token=%s", "SECRET3")
        logging.getLogger("x").info("%(u)s", {"u": "/a?access_token=SECRET4"})
    assert "SECRET3" not in caplog.text and "SECRET4" not in caplog.text
    assert "/?token=[redacted]" in caplog.text


def test_setting_key_stays_readable():
    assert log_redact.redact("DELETE /api/v1/system/setting?key=core.brand_name HTTP/1.1").endswith(
        "key=core.brand_name HTTP/1.1")
    assert "abc123" not in log_redact.redact("POST /api/v1/api_key/token?key=abc123&duration=1")
    assert "pw1" not in log_redact.redact("GET /x?password=pw1")
