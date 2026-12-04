#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本机起 yingyu 页：http://127.0.0.1:18771/  （比 file:// 拉云稳）

API：
  GET  /api/ping           → {"ok":true,"port":18771}
  POST /api/refresh-cloud  → 刷 notes-latest*.json 快照
"""
from __future__ import annotations

import json
import os
import socketserver
import sys
import time
import urllib.request
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get("YINGYU_PORT", "18771"))
HOST = "127.0.0.1"
SNAPSHOT = ROOT / "notes-latest.cloud-snapshot.json"
CLOUD_URLS = [
    "https://raw.githubusercontent.com/lvbaoguo/fuxi/master/yingyu/notes-latest.json",
    "https://lvbaoguo.github.io/fuxi/yingyu/notes-latest.json",
    "https://cdn.jsdelivr.net/gh/lvbaoguo/fuxi@master/yingyu/notes-latest.json",
]
def _mac_system_http_proxy() -> str:
    """读 macOS「系统代理」；Clash Verge 端口会变，勿写死。"""
    import subprocess

    for svc in ("Wi-Fi", "Ethernet", "USB 10/100/1000 LAN", "Thunderbolt Bridge"):
        try:
            out = subprocess.check_output(
                ["networksetup", "-getwebproxy", svc],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=2,
            )
        except Exception:
            continue
        info = {}
        for line in out.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                info[k.strip()] = v.strip()
        if info.get("Enabled") == "Yes" and info.get("Server") and info.get("Port") not in ("", "0"):
            return f"http://{info['Server']}:{info['Port']}"
    return ""


def _proxy_candidates() -> list[str]:
    seen = set()
    out: list[str] = []
    for p in (
        os.environ.get("FUXI_HTTP_PROXY") or "",
        os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY") or "",
        os.environ.get("http_proxy") or os.environ.get("HTTP_PROXY") or "",
        _mac_system_http_proxy(),
        # 仅探测候选，不是固定官方口
        "http://127.0.0.1:7897",
        "http://127.0.0.1:7890",
        "http://127.0.0.1:7891",
        "",
    ):
        p = (p or "").strip()
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
    return out


PROXIES = _proxy_candidates()


def _fetch(url: str, proxy: str) -> bytes | None:
    try:
        if proxy:
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            )
        else:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            url, headers={"Cache-Control": "no-cache", "Pragma": "no-cache"}
        )
        with opener.open(req, timeout=4) as resp:
            data = resp.read()
            if resp.status == 200 and data.startswith(b"{") and b"fuxi-yingyu-notes" in data[:200]:
                return data
    except Exception:
        return None
    return None


def refresh_cloud_snapshot() -> dict:
    stamp = str(int(time.time()))
    for base in CLOUD_URLS:
        url = f"{base}?t={stamp}"
        for proxy in PROXIES:
            proxy = (proxy or "").strip()
            data = _fetch(url, proxy)
            if not data:
                continue
            SNAPSHOT.write_bytes(data)
            (ROOT / "notes-latest.json").write_bytes(data)
            meta = {}
            try:
                meta = json.loads(data.decode("utf-8"))
            except Exception:
                pass
            return {
                "ok": True,
                "bytes": len(data),
                "via": proxy or "direct",
                "source": base.split("//", 1)[-1][:64],
                "syncVer": meta.get("syncVer"),
                "exportedAt": meta.get("exportedAt"),
                "count": len(meta.get("notes") or []) if isinstance(meta.get("notes"), list) else None,
            }
    exists = SNAPSHOT.is_file()
    if exists:
        # 失败时也用快照覆盖 notes-latest.json，避免页内兜底读到更旧的 11 月版
        try:
            (ROOT / "notes-latest.json").write_bytes(SNAPSHOT.read_bytes())
        except Exception:
            pass
    return {
        "ok": False,
        "keptSnapshot": exists,
        "bytes": SNAPSHOT.stat().st_size if exists else 0,
        "hint": "外网拉不到，沿用旧快照；页内可粘贴覆盖",
    }


def port_in_use(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((HOST, port)) == 0


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[yingyu-serve] " + (fmt % args) + "\n")

    def _cors(self) -> None:
        origin = self.headers.get("Origin") or "*"
        # 允许 file://（Origin: null）与本机页调用 API
        self.send_header("Access-Control-Allow-Origin", origin if origin else "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            self.send_response(204)
            self._cors()
            self.end_headers()
            return
        self.send_error(404)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/ping":
            self._json(200, {"ok": True, "port": PORT, "host": HOST})
            return
        # 刷快照只走 POST，避免误 GET 堵死单连接
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/refresh-cloud":
            self._json(200, refresh_cloud_snapshot())
            return
        self.send_error(404)

    def end_headers(self) -> None:
        p = urlparse(self.path).path
        if p in ("/", "/index.html"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main() -> int:
    import threading

    os.chdir(ROOT)
    print(f"[yingyu-serve] 目录 {ROOT}", flush=True)

    def _bg_refresh() -> None:
        print("[yingyu-serve] 后台刷新云端快照…", flush=True)
        info = refresh_cloud_snapshot()
        print(f"[yingyu-serve] 快照 {info}", flush=True)

    # 不阻塞起服：外网慢时也能立刻打开页面
    threading.Thread(target=_bg_refresh, name="yingyu-refresh", daemon=True).start()

    url = f"http://{HOST}:{PORT}/"
    if port_in_use(PORT):
        print(f"[yingyu-serve] 端口 {PORT} 已在听，打开 {url}", flush=True)
        try:
            webbrowser.open(url)
        except Exception:
            pass
        return 0

    ThreadingHTTPServer.allow_reuse_address = True
    with ThreadingHTTPServer((HOST, PORT), Handler) as httpd:
        print(f"[yingyu-serve] 打开 {url}", flush=True)
        print("[yingyu-serve] 停服：Ctrl+C", flush=True)
        try:
            webbrowser.open(url)
        except Exception:
            pass
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n[yingyu-serve] 已停", flush=True)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
