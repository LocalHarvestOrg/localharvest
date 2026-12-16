"""Check https certificates against the operating system's trusted authorities.

requests trusts only the public certificate authorities it ships with (certifi).
On networks whose proxy, firewall or antivirus inspects https traffic, every
site's certificate is replaced by one signed by the network's own authority,
which IT adds to Windows' or macOS' trusted certificates. Browsers accept it;
requests answers CERTIFICATE_VERIFY_FAILED, so llama.cpp and the models cannot
be downloaded. truststore makes Python's ssl module ask the operating system
instead, as the browser does.

On by default on Windows and macOS. Linux has no single trust store, so there it
is opt-in. TABLE_EXTRACT_SYSTEM_CERTIFICATES=1 or 0 forces it on or off.
"""

import os
import sys

ENV = "TABLE_EXTRACT_SYSTEM_CERTIFICATES"
DEFAULT_ON = ("win32", "darwin")

_active = False


def wanted() -> bool:
    flag = os.environ.get(ENV, "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    return sys.platform in DEFAULT_ON


def use_system_certificates() -> bool:
    """Make every https client of this process trust what the system trusts. True if it does.

    Called once at startup, before any connection. Should truststore fail, the
    process keeps certifi's authorities, which is how it was before.
    """
    global _active
    if _active:
        return True
    if not wanted():
        return False
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception as e:  # noqa: BLE001
        print(f"Cannot use the system's certificate authorities ({e}); using the bundled ones.", file=sys.stderr)
        return False
    _active = True
    return True


def is_untrusted_certificate(error: BaseException) -> bool:
    """Whether a requests error is a certificate the client refused.

    requests keeps only the text of the cause, and it differs: OpenSSL says
    "certificate verify failed", truststore gives the system's own words.
    Both name the exception, ssl.SSLCertVerificationError.
    """
    text = str(error)
    return "SSLCertVerificationError" in text or "certificate verify failed" in text.lower()


def untrusted_certificate_message(host: str) -> str:
    message = (f"The https certificate of {host} is not trusted on this computer. A proxy, firewall or "
               "antivirus that inspects https traffic is probably replacing it with its own. Ask your IT "
               "team to add its certificate authority to this computer's trusted certificates, or to let "
               f"{host} through without inspection.")
    if not _active:
        message += f" Once it is trusted, start the app with {ENV}=1 so that it uses them."
    return message
