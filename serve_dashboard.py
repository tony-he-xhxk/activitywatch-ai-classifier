#!/usr/bin/env python3
"""看板服务器 — 同端口提供 dashboard + 代理 AW API，避免跨域问题"""
import http.server
import json
import urllib.request
import urllib.error
import os
import os
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
# 从 config.json 读取 AW 地址
_config = json.loads((SCRIPT_DIR / "config.json").read_text(encoding="utf-8"))
AW_API_BASE = f"http://{_config.get('aw_host', '127.0.0.1')}:{_config.get('aw_port', 5600)}/api/0"
PORT = 8090


class ProxyHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SCRIPT_DIR), **kwargs)

    def do_GET(self):
        if self.path.startswith("/api/aw/"):
            # 代理到 ActivityWatch
            aw_path = self.path[len("/api/aw/"):]
            url = f"{AW_API_BASE}/{aw_path}"
            try:
                req = urllib.request.Request(url)
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = resp.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(data)
            except urllib.error.URLError as e:
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({
                    "error": f"无法连接 ActivityWatch: {e.reason}"
                }).encode())
            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode())
        else:
            super().do_GET()

    def log_message(self, format, *args):
        # 精简日志
        if "/api/aw/" in str(args[0]):
            print(f"   AW API: {args[0]}")
        else:
            pass  # 不记录静态文件请求


if __name__ == "__main__":
    print(f"看板服务器启动: http://localhost:{PORT}/dashboard.html")
    print(f"   AW 代理: /api/aw/*  {AW_API_BASE}/*")
    print(f"   按 Ctrl+C 停止")
    server = http.server.HTTPServer(("0.0.0.0", PORT), ProxyHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n 已停止")
        server.shutdown()
