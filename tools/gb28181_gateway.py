#!/usr/bin/env python3
"""本地 GB/T 28181 SIP 信令接收器（代码侧联调/测试，不等同现场网关联调认证）。"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pitsentinel.gb28181_gateway import GB28181Registrar  # noqa: E402
from pitsentinel.store import AlertStore  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="GB/T 28181 本地 UDP SIP 信令接收器")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5060)
    ap.add_argument("--db", default="")
    ap.add_argument("--seconds", type=int, default=0, help="运行秒数，0 表示直到 Ctrl-C")
    ap.add_argument("--auth", action="append", default=[], metavar="USER:PASSWORD",
                    help="启用 SIP Digest 鉴权并添加账号，可重复；不传则保持开放注册（仅限本地联调）")
    ap.add_argument("--realm", default="PitSentinel")
    args = ap.parse_args()
    store = AlertStore(Path(args.db)) if args.db else None

    def on_heartbeat(device_id: str, kind: str) -> None:
        print(f"[{kind}] device={device_id}")
        if store is not None:
            found = store.get_gb28181_channel(device_id)
            if found:
                store.heartbeat_gb28181_channel(device_id)

    auth_users: dict[str, str] = {}
    for item in args.auth:
        if ":" not in item:
            ap.error("--auth 需要 USER:PASSWORD 格式")
        user, password = item.split(":", 1)
        if not user or not password:
            ap.error("--auth 的 USER 与 PASSWORD 均不能为空")
        auth_users[user] = password
    reg = GB28181Registrar(args.host, args.port, on_heartbeat=on_heartbeat,
                           auth_users=auth_users or None, realm=args.realm).start()
    print(f"GB28181 SIP registrar listening on udp://{args.host}:{reg.port} "
          f"(code-side only, digest_auth={bool(auth_users)})")
    try:
        end = time.time() + args.seconds if args.seconds > 0 else None
        while end is None or time.time() < end:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        reg.stop()
    print(reg.status())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
