"""Raw MIME fixtures shared by the webhook and parser tests."""


def build_raw_email(
    *,
    message_id: str = "<m1@sender.org>",
    to: str = "alice@example.com",
    subject: str = "=?utf-8?q?Caf=C3=A9?=",
    html_charset: str = "utf-8",
) -> bytes:
    return (
        "From: Bob <bob@sender.org>\r\n"
        f"To: {to}\r\n"
        f"Subject: {subject}\r\n"
        f"Message-ID: {message_id}\r\n"
        "MIME-Version: 1.0\r\n"
        "Content-Type: multipart/mixed; boundary=outer\r\n"
        "\r\n"
        "--outer\r\n"
        "Content-Type: multipart/alternative; boundary=inner\r\n"
        "\r\n"
        "--inner\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "Hello plain\r\n"
        "--inner\r\n"
        f"Content-Type: text/html; charset={html_charset}\r\n"
        "\r\n"
        "<p>Hello html</p>\r\n"
        "--inner--\r\n"
        "--outer\r\n"
        "Content-Type: text/plain\r\n"
        'Content-Disposition: attachment; filename="notes.txt"\r\n'
        "\r\n"
        "attachment text\r\n"
        "--outer--\r\n"
    ).encode()
