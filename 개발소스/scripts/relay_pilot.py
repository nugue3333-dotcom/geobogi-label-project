"""Operator-only pilot launcher. Never bind an Internet-facing socket here."""
import argparse
import json
import os
from pathlib import Path
import ssl
import stat
import sys

from .relay_service import from_env


def private(path, *, directory=False):
    target = Path(path)
    info = target.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not target.is_absolute() or not kind(info.st_mode) or info.st_mode & 0o077:
        raise ValueError("private path required")
    if info.st_uid != os.geteuid():
        raise ValueError("owner mismatch")
    return target


def settings(port, *, behind_proxy=False):
    if os.name != "posix" or os.environ.get("CL_CREDITS") != "pilot" or not 1024 <= port <= 65535:
        raise ValueError("Linux pilot configuration required")
    if any(os.getenv(k) for k in ("LISTEN_FDS", "GUNICORN_FD", "GUNICORN_CMD_ARGS")):
        raise ValueError("inherited server settings")
    db = Path(os.environ["CL_RELAY_DB"])
    private(db.parent, directory=True)
    if db.exists() or db.is_symlink():
        private(db)
    options = dict(bind=[f"127.0.0.1:{port}"], workers=2, worker_class="sync",
                   timeout=155, graceful_timeout=150, accesslog=None, loglevel="error",
                   limit_request_line=1024, limit_request_fields=48, limit_request_field_size=4096,
                   umask=0o077, control_socket_disable=True)
    if not behind_proxy:
        cert = Path(os.environ["CL_TLS_CERT"])
        key = private(os.environ["CL_TLS_KEY"])
        if not cert.is_absolute() or not cert.is_file():
            raise ValueError("certificate required")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(str(cert), str(key), password=lambda: b"")
        options.update(certfile=str(cert), keyfile=str(key))
    return options


def serve(options, app):
    from gunicorn.app.base import BaseApplication

    class Pilot(BaseApplication):
        def load_config(self):
            for name, value in options.items():
                self.cfg.set(name, value)

        def load(self):
            return app

    Pilot().run()


def main(argv=None):
    parser = argparse.ArgumentParser(description="채움LAB 시험 중계 · 127.0.0.1 전용", allow_abbrev=False)
    parser.add_argument("action", choices=["check", "serve"])
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--behind-proxy", action="store_true",
                        help="별도 HTTPS 프록시 뒤에서만 로컬 HTTP로 수신")
    args = parser.parse_args(argv)
    old_mask = os.umask(0o077)
    try:
        options = settings(args.port, behind_proxy=args.behind_proxy)
        app = from_env()
        if args.action == "check":
            print(json.dumps(dict(listen=options["bind"][0], tls=not args.behind_proxy,
                                  pilot=True, provider_called=False)))
            return 0
        serve(options, app)
        return 0
    except Exception:
        print("시험 서버 확인 실패 · 실행 환경, 비공개 DB 권한, 인증서 및 한도 설정을 점검하세요.", file=sys.stderr)
        return 2
    finally:
        os.umask(old_mask)


if __name__ == "__main__":
    sys.exit(main())
