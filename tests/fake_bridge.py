"""A stand-in for a Unity game with the PixelMind Bridge: speaks the same line protocol over TCP.

Screens: home (Play, Shop, Settings), shop (BUY GEM, Back), level (6x6 match-3 board, Back).
Bugs: free_purchase (BUY GEM costs nothing), settings_exception (Settings throws an exception),
freeze_shop (opening the shop hangs the main thread: only `ping` and `logs` still answer, as in the real Bridge).
"""

from __future__ import annotations

import base64
import json
import random
import socketserver
import threading

import cv2
import numpy as np

W, H = 540, 960
KINDS = ["red", "green", "blue", "yellow", "purple"]


class Game:
    def __init__(self, bugs=(), seed=0):
        self.bugs = set(bugs)
        self.rng = random.Random(seed)
        self.screen = "home"
        self.coins, self.gems, self.moves, self.score = 100, 0, 15, 0
        self.logs: list[str] = []
        self.taps: list[tuple] = []
        self.frame = 0  # frames drawn so far: stops while the main thread hangs
        self.frozen = False
        self.restarts = 0
        self.swaps = 0
        self.board = [[self.rng.choice(KINDS) for _ in range(6)] for _ in range(6)]
        self._settle()

    # ---- layout --------------------------------------------------------------------------------------------
    def buttons(self):
        if self.screen == "home":
            return [("Canvas/Home/Play", "Play", (170, 400, 370, 470)),
                    ("Canvas/Home/Shop", "Shop", (170, 500, 370, 570)),
                    ("Canvas/Home/Settings", "Settings", (170, 600, 370, 670))]
        if self.screen == "shop":
            return [("Canvas/Shop/Buy", "BUY GEM", (170, 500, 370, 570)),
                    ("Canvas/Shop/Back", "Back", (170, 800, 370, 870))]
        return [("Canvas/Level/Back", "Back", (20, 20, 140, 80))]

    def texts(self):
        t = [f"Coins: {self.coins}"]
        if self.screen == "shop":
            t += ["Shop", f"Gems: {self.gems}"]
        if self.screen == "level":
            t += ["Level 1", f"Moves: {self.moves}", f"Score: {self.score}"]
        return t + [b[1] for b in self.buttons()]

    def cell_pos(self, r, c):
        return 120 + c * 60, 300 + r * 60

    # ---- commands ------------------------------------------------------------------------------------------
    def handle(self, line: str) -> dict:
        cmd, _, arg = line.partition(" ")
        if not self.frozen:
            self.frame += 1
        if cmd == "ping":
            return {"ok": True, "frame": self.frame, "scene": "Main"}
        if cmd == "restart":  # stands for killing and starting the game again
            self.screen, self.frozen, self.frame = "home", False, 0
            self.restarts += 1
            return {"ok": True}
        if self.frozen and cmd != "logs":
            return {"ok": False, "code": "frozen", "error": "the game's main thread did not answer in 5 s (frozen)"}
        if cmd == "ui":
            els = [{"path": p, "kind": "button", "label": lb, "box": list(b), "interactable": True, "covered_by": None}
                   for p, lb, b in self.buttons()]
            return {"ok": True, "width": W, "height": H, "screens": [f"Canvas/{self.screen}"],
                    "texts": self.texts(), "elements": els}
        if cmd == "state":
            return {"ok": True, "values": {"Wallet.m_Coins": self.coins, "Wallet.Gems": self.gems,
                                           "Level.MovesLeft": self.moves, "Audio.muted": False}}
        if cmd == "board":
            if self.screen != "level":
                return {"ok": True, "board": None}
            return {"ok": True, "board": {
                "rows": 6, "cols": 6, "accepts_input": True, "moves_left": self.moves, "cells": self.board,
                "positions": [list(self.cell_pos(r, c)) for r in range(6) for c in range(6)]}}
        if cmd == "tap":
            x, y = (float(v) for v in arg.split()[:2])
            self.taps.append((x, y))
            for _, label, (x1, y1, x2, y2) in self.buttons():
                if x1 <= x <= x2 and y1 <= y <= y2:
                    self.press(label)
                    return {"ok": True, "method": "input_system", "hit": label}
            return {"ok": True, "method": "input_system", "hit": None}
        if cmd == "swipe":
            x1, y1, x2, y2 = (float(v) for v in arg.split())
            if self.screen == "level":
                a, b = self.cell(x1, y1), self.cell(x2, y2)
                if a and b and abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1:
                    self.swap(a, b)
            return {"ok": True, "method": "input_system"}
        if cmd == "back":
            if self.screen != "home":
                self.screen = "home"
            return {"ok": True, "method": "input_system"}
        if cmd == "logs":
            out, self.logs = self.logs, []
            return {"ok": True, "logs": out}
        if cmd == "shot":
            color = {"home": (40, 80, 120), "shop": (90, 60, 120), "level": (30, 110, 70)}[self.screen]
            img = np.full((H, W, 3), color, np.uint8)
            if self.screen == "level":
                for r in range(6):
                    for c in range(6):
                        x, y = self.cell_pos(r, c)
                        shade = 60 + 35 * KINDS.index(self.board[r][c])
                        cv2.rectangle(img, (x - 25, y - 25), (x + 25, y + 25), (shade, 200, 255 - shade), -1)
            _, jpg = cv2.imencode(".jpg", img)
            return {"ok": True, "width": W, "height": H, "jpg": base64.b64encode(jpg.tobytes()).decode()}
        return {"ok": False, "code": "error", "error": f"unknown command {cmd}"}

    def press(self, label):
        if label == "Play":
            self.screen, self.moves = "level", 15
        elif label == "Shop":
            self.screen = "shop"
            self.frozen = "freeze_shop" in self.bugs
        elif label == "Settings":
            if "settings_exception" in self.bugs:
                self.logs.append("CRASH: unhandled exception: NullReferenceException | SettingsMenu.Open()")
        elif label == "BUY GEM":
            if self.coins >= 30:
                self.gems += 1
                if "free_purchase" not in self.bugs:
                    self.coins -= 30
        elif label == "Back":
            self.screen = "home"

    def cell(self, x, y):
        for r in range(6):
            for c in range(6):
                cx, cy = self.cell_pos(r, c)
                if abs(cx - x) <= 30 and abs(cy - y) <= 30:
                    return r, c
        return None

    def swap(self, a, b):
        g = self.board
        g[a[0]][a[1]], g[b[0]][b[1]] = g[b[0]][b[1]], g[a[0]][a[1]]
        if not self._matches():
            g[a[0]][a[1]], g[b[0]][b[1]] = g[b[0]][b[1]], g[a[0]][a[1]]
            return
        self.swaps += 1
        self.moves -= 1
        self._settle()
        if self.moves <= 0:
            self.screen = "home"

    def _matches(self):
        g, out = self.board, set()
        for r in range(6):
            for c in range(6):
                if c <= 3 and g[r][c] == g[r][c + 1] == g[r][c + 2]:
                    out |= {(r, c), (r, c + 1), (r, c + 2)}
                if r <= 3 and g[r][c] == g[r + 1][c] == g[r + 2][c]:
                    out |= {(r, c), (r + 1, c), (r + 2, c)}
        return out

    def _settle(self):
        for _ in range(20):
            m = self._matches()
            if not m:
                return
            self.score += 10 * len(m)
            for r, c in m:
                self.board[r][c] = self.rng.choice(KINDS)


class FakeBridge:
    def __init__(self, bugs=(), seed=0):
        self.game = Game(bugs, seed)
        game = self.game

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                for raw in self.rfile:
                    line = raw.decode().strip()
                    if line:
                        self.wfile.write((json.dumps(game.handle(line)) + "\n").encode())

        socketserver.ThreadingTCPServer.allow_reuse_address = True
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
