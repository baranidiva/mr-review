from mr_review.redact import REDACTED, redact_secrets


def test_known_token_formats_masked():
    text = "\n".join(
        [
            "aws = AKIAABCDEFGHIJKLMNOP",
            "gh = ghp_" + "a" * 36,
            "gl = glpat-" + "b" * 20,
            "google = AIza" + "c" * 35,
        ]
    )
    out, n = redact_secrets(text)
    assert n == 4
    assert "AKIA" not in out and "ghp_" not in out and "glpat-" not in out and "AIza" not in out
    assert out.count("\n") == text.count("\n")


def test_assignment_value_masked_but_name_kept():
    out, n = redact_secrets('+    password = "hunter2hunter2"')
    assert n == 1
    assert out == f'+    password = "{REDACTED}"'


def test_short_or_placeholder_values_left_alone():
    out, n = redact_secrets('password = "x"\napi_key = os.environ["KEY"]')
    assert n == 0


def test_private_key_block_masked_line_by_line():
    patch = "+-----BEGIN RSA PRIVATE KEY-----\n+MIIEowIBAAKCAQEA\n+-----END RSA PRIVATE KEY-----\n context"
    out, n = redact_secrets(patch)
    assert n == 1
    assert "MIIEow" not in out
    assert out.count("\n") == patch.count("\n")
    assert out.splitlines()[1].startswith("+")
    assert out.endswith(" context")


def test_empty_text():
    assert redact_secrets("") == ("", 0)
