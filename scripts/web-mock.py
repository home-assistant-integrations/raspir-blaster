#!/usr/bin/env python3
#
#  web-mock.py
#  raspir-blaster
#
#  Created by Thomas Bonk on 2026-11-29.
#  Copyright 2026 Thomas Bonk <thomas@meandmymac.de>
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

"""Mock of the raspir-blaster HTTP API, for developing src/web/index.html
without hardware. Development aid only: not part of the build or CI.

    python3 -I scripts/web-mock.py [--mode setup|normal] [--ota-password PW]
                                   [--no-ota-password] [--port 8080]

Serves src/web/index.html (read on every request, so edits show on reload)
and fakes every /api/ endpoint of docs/api.md with in-memory state:
always HTTP 200 with the error in the JSON body, 1 s delay on a wrong
password, the POST /api/config merge rule, and a restart that drops every
request for 10 s. An uploaded zip is checked only for its manifest
(version, build); the kernel images and checksums are not looked at.
"""

import argparse
import email.parser
import email.policy
import io
import json
import re
import secrets
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "src" / "web" / "index.html"
MAX_UPLOAD = 8 * 1024 * 1024
RESTART_SECONDS = 10
CONF_KEYS = ["mqtt_host", "mqtt_port", "mqtt_user", "mqtt_password",
             "device_id", "topic_base", "ir_frame_gap_ms", "ota_password"]
DEFAULTS = {"mqtt_host": "", "mqtt_port": "1883", "mqtt_user": "", "mqtt_password": "",
            "device_id": "pi-zero-ir", "topic_base": "home/ir_blaster",
            "ir_frame_gap_ms": "15", "ota_password": ""}


def valid(key, value):
    """The rules of specs/device-config for one non-empty value."""
    if key == "mqtt_host":
        return re.fullmatch(r"[A-Za-z0-9.-]{1,63}", value) is not None
    if key == "mqtt_port":
        return value.isdigit() and 1 <= int(value) <= 65535
    if key in ("mqtt_user", "mqtt_password"):
        return 1 <= len(value) <= 63 and all(" " <= c != "\x7f" for c in value)
    if key == "device_id":
        return re.fullmatch(r"[a-z0-9-]{1,31}", value) is not None
    if key == "topic_base":
        return (1 <= len(value) <= 63 and not value.endswith("/")
                and all(c > " " and c not in "+#\x7f" for c in value))
    if key == "ir_frame_gap_ms":
        return value.isdigit() and 5 <= int(value) <= 60
    if key == "ota_password":
        return 8 <= len(value) <= 63
    return False


def version_key(v):
    m = re.fullmatch(r"(\d{4})\.(\d{1,2})\.(\d+)", v)
    return tuple(int(x) for x in m.groups()) if m else None


class Device:
    def __init__(self, args):
        self.lock = threading.Lock()
        self.setup = args.mode == "setup"
        self.version = args.version
        self.build = "sdcard"
        self.board = "Raspberry Pi Zero W (Circle bare-metal)"
        self.started = time.time()
        self.down_until = 0.0
        self.pending = None
        self.reboot_into = None
        if self.setup:
            self.conf = dict(DEFAULTS)
            self.wifi = {"ssid": "", "country": "", "psk": ""}
        else:
            self.conf = dict(DEFAULTS, mqtt_host="192.168.1.10", mqtt_user="ha",
                             mqtt_password="mqtt-secret", device_id="living-room-ir",
                             ota_password="" if args.no_ota_password else args.ota_password)
            self.wifi = {"ssid": "Home", "country": "DE", "psk": "wifi-secret"}
        self.running_device_id = self.conf["device_id"]
        self.running_ota = self.conf["ota_password"]

    def restart(self):
        self.down_until = time.time() + RESTART_SECONDS
        self.started = self.down_until
        if self.reboot_into:
            self.version, self.reboot_into = self.reboot_into, None
        self.pending = None
        # A real device leaves setup mode once a usable configuration exists.
        self.setup = self.setup and not self.conf["mqtt_host"]
        self.running_device_id = self.conf["device_id"]
        self.running_ota = self.conf["ota_password"]


def make_handler(dev):
    class Handler(BaseHTTPRequestHandler):
        server_version = "raspir-blaster-mock"

        def log_message(self, fmt, *args):
            print("[mock] " + fmt % args)

        # --- responses ----------------------------------------------------
        def send_body(self, status, ctype, body):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def json(self, obj):
            self.send_body(200, "application/json", json.dumps(obj).encode())

        def error(self, status, message, **extra):
            self.json(dict({"result": "error", "status": status, "message": message}, **extra))

        def down(self):
            if time.time() < dev.down_until:
                self.close_connection = True   # no answer at all: "restarting"
                return True
            return False

        # --- request parsing ----------------------------------------------
        def form(self):
            n = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(n).decode("utf-8", "replace") if n else ""
            return {k: v[0] for k, v in urllib.parse.parse_qs(data, keep_blank_values=True).items()}

        def multipart(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_UPLOAD + 4096:
                self.rfile.read(n)
                self.send_body(413, "text/html",
                               b"<!DOCTYPE html>\n<html><body><h1>Request Entity Too Large</h1></body></html>\n")
                return None
            raw = ("Content-Type: %s\r\n\r\n" % self.headers.get("Content-Type", "")).encode() + self.rfile.read(n)
            msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(raw)
            parts = {}
            if msg.is_multipart():
                for part in msg.iter_parts():
                    name = part.get_param("name", header="content-disposition")
                    if name:
                        parts[name] = part.get_payload(decode=True) or b""
            return parts

        def password_ok(self, given):
            if dev.setup:
                return True
            if not dev.running_ota:
                self.error(403, "updates disabled")
                return False
            if given is not None and secrets.compare_digest(given, dev.running_ota):
                return True
            time.sleep(1)
            self.error(403, "wrong password")
            return False

        # --- dispatch -----------------------------------------------------
        def do_GET(self):
            if self.down():
                return
            path = urllib.parse.urlsplit(self.path).path
            if path in ("/", "/index.html"):
                return self.send_body(200, "text/html; charset=utf-8", PAGE.read_bytes())
            if path == "/api/status":
                return self.status()
            if path == "/api/config":
                if not dev.setup:
                    return self.error(403, "use POST /api/config with only 'password' to read in normal mode")
                return self.config_json()
            self.error(404, "not found")

        do_HEAD = do_GET

        def do_POST(self):
            if self.down():
                return
            path = urllib.parse.urlsplit(self.path).path
            if path == "/api/update":
                return self.update()
            f = self.form()
            if path == "/api/config":
                return self.post_config(f)
            if not self.password_ok(f.get("password")):
                return
            with dev.lock:
                if path == "/api/update/confirm":
                    if not dev.pending:
                        return self.error(400, "no update pending")
                    if f.get("token") != dev.pending["token"]:
                        return self.error(400, "unknown token")
                    if time.time() > dev.pending["expires"]:
                        dev.pending = None
                        return self.error(400, "token expired")
                    dev.reboot_into = dev.pending["version"]
                    threading.Timer(2, dev.restart).start()
                    return self.json({"result": "installed"})
                if path == "/api/update/cancel":
                    if not dev.pending:
                        return self.error(400, "no update pending")
                    dev.pending = None
                    return self.json({"result": "cancelled"})
                if path == "/api/restart":
                    threading.Timer(2, dev.restart).start()
                    return self.json({"result": "restarting"})
            self.error(404, "not found")

        # --- endpoints ----------------------------------------------------
        def status(self):
            self.json({
                "result": "ok", "device_id": dev.running_device_id, "board": dev.board,
                "version": dev.version, "build": dev.build,
                "mode": "setup" if dev.setup else "normal",
                "network": "access-point" if dev.setup else "wifi",
                "ip": "192.168.4.1" if dev.setup else "192.168.1.42",
                "mqtt": "disconnected" if dev.setup else "connected",
                "uptime_s": int(time.time() - dev.started),
                "update_enabled": dev.setup or bool(dev.running_ota),
            })

        def config_json(self):
            c, w = dev.conf, dev.wifi
            body = {"result": "ok", "mqtt_host": c["mqtt_host"], "mqtt_port": int(c["mqtt_port"]),
                    "mqtt_user_set": bool(c["mqtt_user"])}
            if c["mqtt_user"]:
                body["mqtt_user"] = c["mqtt_user"]
            body.update({"mqtt_password_set": bool(c["mqtt_password"]), "device_id": c["device_id"],
                         "topic_base": c["topic_base"], "ir_frame_gap_ms": int(c["ir_frame_gap_ms"]),
                         "ota_password_set": bool(c["ota_password"]), "wifi_ssid": w["ssid"],
                         "wifi_country": w["country"], "wifi_password_set": bool(w["psk"])})
            self.json(body)

        def post_config(self, f):
            if not self.password_ok(f.get("password")):
                return
            given = [k for k in CONF_KEYS if k in f]
            if not given and "wifi_ssid" not in f:
                return self.config_json()     # password-only POST = read
            conf, invalid = dict(dev.conf), []
            for k in given:
                v = f[k].strip()
                if v == "":
                    if k == "mqtt_host":
                        invalid.append(k)
                    else:
                        conf[k] = DEFAULTS[k]
                elif valid(k, v):
                    conf[k] = v
                else:
                    invalid.append(k)
            if given and not conf["mqtt_host"] and "mqtt_host" not in invalid:
                invalid.append("mqtt_host")
            wifi = None
            if "wifi_ssid" in f:
                ssid = f["wifi_ssid"]
                if not 1 <= len(ssid) <= 32 or '"' in ssid:
                    invalid.append("wifi_ssid")
                if "wifi_password" in f:
                    psk = f["wifi_password"]
                    if psk and not (8 <= len(psk) <= 63 or re.fullmatch(r"[0-9A-Fa-f]{64}", psk)):
                        invalid.append("wifi_password")
                elif ssid == dev.wifi["ssid"]:
                    psk = dev.wifi["psk"]         # same network: keep the password
                else:
                    psk = ""                      # another network: open
                country = f.get("wifi_country", "")
                if re.fullmatch(r"[A-Z]{2}", country) is None:
                    invalid.append("wifi_country")
                wifi = {"ssid": ssid, "country": country, "psk": psk}
            if invalid:
                return self.error(400, "invalid field value", fields=invalid)
            with dev.lock:
                if given:
                    dev.conf = conf
                if wifi:
                    dev.wifi = wifi
            print("[mock] saved:", {k: ("***" if "password" in k else v) for k, v in dev.conf.items()})
            self.json({"result": "saved"})

        def update(self):
            parts = self.multipart()
            if parts is None:
                return
            pw = parts.get("password")
            if not self.password_ok(pw.decode("utf-8", "replace") if pw is not None else None):
                return
            data = parts.get("file")
            if not data:
                return self.error(400, "missing file")
            time.sleep(1.5)       # validation takes a while on a Zero W
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    text = z.read("raspir-blaster-manifest.txt").decode()
            except (zipfile.BadZipFile, KeyError):
                return self.error(400, "zip has no readable raspir-blaster-manifest.txt")
            manifest = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
            if "version" not in manifest or "build" not in manifest:
                return self.error(400, "manifest is malformed")
            if manifest["build"] != dev.build:
                return self.error(400, "zip is for build '%s', this device is '%s'" % (manifest["build"], dev.build))
            new, old = version_key(manifest["version"]), version_key(dev.version)
            with dev.lock:
                if new and old and new > old:
                    dev.reboot_into = manifest["version"]
                    threading.Timer(2, dev.restart).start()
                    return self.json({"result": "installed"})
                reason = "not_comparable" if not (new and old) else ("same" if new == old else "older")
                dev.pending = {"token": secrets.token_hex(16), "version": manifest["version"],
                               "expires": time.time() + 600}
                self.json({"result": "confirm_required", "installed_version": dev.version,
                           "uploaded_version": manifest["version"], "reason": reason,
                           "token": dev.pending["token"]})

    return Handler


def main():
    ap = argparse.ArgumentParser(description="Mock of the raspir-blaster HTTP API")
    ap.add_argument("--mode", choices=["setup", "normal"], default="normal")
    ap.add_argument("--ota-password", default="secret123")
    ap.add_argument("--no-ota-password", action="store_true",
                    help="normal mode without ota_password (status-only page)")
    ap.add_argument("--version", default="2026.11.5", help="firmware version the mock reports")
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()

    dev = Device(args)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(dev))
    print("[mock] %s mode on http://127.0.0.1:%d/ (ota_password: %s)"
          % (args.mode, args.port, "not set" if not dev.running_ota else dev.running_ota))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
