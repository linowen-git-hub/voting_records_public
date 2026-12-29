# -*- coding: utf-8 -*-
"""全部測試離線執行：假 driver、假鍵盤滑鼠與剪貼簿，不開瀏覽器、不連集保。"""
import os
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 在匯入專案模組前換掉會動到真實桌面的套件
for _name in ("pyautogui", "pyperclip", "pynput"):
    sys.modules[_name] = mock.MagicMock(name=_name)

# tdcc_vote_bot 匯入時會在目前資料夾建立 voting_records/，改到暫存夾
_cwd = os.getcwd()
os.chdir(tempfile.mkdtemp())
import tdcc_vote_bot  # noqa: E402,F401
os.chdir(_cwd)
