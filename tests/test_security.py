# -*- coding: utf-8 -*-
import os
import threading
from unittest import mock

import pytest
from selenium.common.exceptions import NoAlertPresentException, NoSuchElementException

import tdcc_vote_bot as tvb

LOGIN_URL = "https://stockservices.tdcc.com.tw/evote/login/shareholder.html"
MAIN_URL = "https://stockservices.tdcc.com.tw/evote/shareholder/000/x.html"
FAKE_UID = "Z999999999"
RELOGIN_MSG = "本次為重複登入或前次未能正常登出"


class El:
    def __init__(self, tag="div", text="", parent=None, value="", keeps_value=True):
        self.tag_name, self.text, self.parent = tag, text, parent
        self.value, self.keeps_value = value, keeps_value
        self.clicks = 0
        self.shown = True

    def click(self):
        self.clicks += 1
        if self.tag_name == "button" and self.parent:
            self.parent.shown = False
            self.shown = False

    def clear(self):
        self.value = ""

    def send_keys(self, v):
        if self.keeps_value:
            self.value += v

    def is_displayed(self):
        return self.shown

    def get_attribute(self, name):
        return {"value": self.value, "textContent": self.text}.get(name)

    def find_element(self, by, xpath):
        if xpath == ".." and self.parent:
            return self.parent
        raise NoSuchElementException(xpath)


class Switch:
    @property
    def alert(self):
        raise NoAlertPresentException()

    def default_content(self):
        pass


NO_INPUT = object()


class Driver:
    def __init__(self, buttons=(), url=LOGIN_URL, id_input=None):
        self.buttons, self.current_url = list(buttons), url
        self.id_input = El("input") if id_input is None else id_input
        self.switch_to = Switch()

    def find_element(self, by, xpath):
        if "身分證" in xpath and self.id_input is not NO_INPUT:
            return self.id_input
        if "確認" in xpath and self.buttons:
            return self.buttons[0]
        raise NoSuchElementException(xpath)

    def find_elements(self, by, xpath):
        return self.buttons if "確認" in xpath else []

    def get(self, url):
        pass

    def execute_cdp_cmd(self, *a):
        pass

    def execute_script(self, *a):
        pass


def button(label, dialog_text):
    box = El("div", dialog_text + " " + label)
    return El("button", label, parent=box)


def login(monkeypatch, driver, coords=None):
    gui, clip = mock.MagicMock(), mock.MagicMock()

    def hotkey(*keys):  # 假的貼上：填進欄位
        if keys == ("ctrl", "v") and driver.id_input is not NO_INPUT:
            driver.id_input.value = clip.copy.call_args.args[0]

    gui.hotkey.side_effect = hotkey
    monkeypatch.setattr(tvb, "pyautogui", gui)
    monkeypatch.setattr(tvb, "pyperclip", clip)
    monkeypatch.setattr(tvb, "HAS_PYAUTOGUI", True)
    monkeypatch.setattr(tvb, "HAS_CLIPBOARD", True)
    monkeypatch.setattr(tvb.webdriver, "Chrome", lambda *a, **k: driver)
    monkeypatch.setattr(tvb, "time", mock.MagicMock(**{"time.side_effect": __import__("time").time}))
    bot = tvb.TdccBot()
    bot.RELOGIN_WAIT_AFTER_SUBMIT = 0
    for name in ("human_delay", "auto_learn_image"):
        setattr(bot, name, lambda *a, **k: None)
    bot.locate_and_click = lambda *a, **k: False
    assert bot.open_browser(FAKE_UID, coords) is True
    return gui, clip


# ── 身分證字號：剪貼簿 ──

def test_id_not_put_on_clipboard_when_dom_input_works(monkeypatch):
    inp = El("input")
    gui, clip = login(monkeypatch, Driver(id_input=inp))
    assert inp.value == FAKE_UID
    assert mock.call(FAKE_UID) not in clip.copy.call_args_list
    gui.hotkey.assert_not_called()


@pytest.mark.parametrize("inp", [NO_INPUT, El("input", keeps_value=False)])
def test_clipboard_cleared_after_fallback_paste(monkeypatch, inp):
    _gui, clip = login(monkeypatch, Driver(id_input=inp), coords={"2": [1, 1]})
    assert clip.copy.call_args_list == [mock.call(FAKE_UID), mock.call("")]


# ── 重複登入確認框：誤點的後果是送出投票 ──

def test_real_relogin_dialog_is_confirmed(monkeypatch):
    b = button("確認", RELOGIN_MSG)
    login(monkeypatch, Driver([b]))
    assert b.clicks == 1


@pytest.mark.parametrize("label,text,url", [
    ("確認投票結果", "請確認本次投票內容", LOGIN_URL),
    ("確認", "是否送出本次投票", LOGIN_URL),
    ("確認", RELOGIN_MSG + "，確認送出本次投票？", LOGIN_URL),
    ("確認", RELOGIN_MSG, MAIN_URL),
    ("確認", RELOGIN_MSG, "https://evil.example/evote/login/x.html?h=tdcc.com.tw"),
    ("確認", RELOGIN_MSG, "https://tdcc.com.tw.evil.example/evote/login/x.html"),
])
def test_other_confirm_buttons_are_not_clicked(monkeypatch, label, text, url):
    b = button(label, text)
    login(monkeypatch, Driver([b], url=url))
    assert b.clicks == 0


def test_no_blind_click_or_enter_without_dialog(monkeypatch):
    gui, _clip = login(monkeypatch, Driver(id_input=El("input")), coords={"4_confirm": [5, 5]})
    assert mock.call([5, 5]) not in gui.click.call_args_list
    assert mock.call("enter") not in gui.press.call_args_list


# ── 截圖沒存成功：不可無限重查 ──

def test_scan_stops_when_screenshot_was_not_saved(monkeypatch, tmp_path):
    stop = threading.Event()
    queries = []

    class Row:
        text = "2330 修改 查詢 撤銷"

        def find_element(self, *a):
            return "query-link"

    class ShotDriver:
        def find_elements(self, *a):
            return [Row()]

        def find_element(self, *a):
            raise NoSuchElementException()

        def execute_script(self, *a):
            queries.append(1)
            if len(queries) >= 5:
                stop.set()          # 保險絲：沒有這行，舊程式會一直跑

    bot = tvb.TdccBot()
    bot.driver, bot.wait = ShotDriver(), mock.MagicMock()
    bot.human_delay = lambda *a, **k: None
    bot.smart_save_screenshot = lambda p: False
    bot._back_to_list = lambda *a: None
    assert bot._scan_page_for_screenshots(str(tmp_path), stop, 1) is None
    assert len(queries) == 1


@pytest.mark.parametrize("has_pillow", [False, True])
def test_screenshot_folder_is_created(monkeypatch, tmp_path, has_pillow):
    class ShotDriver:
        def save_screenshot(self, path):
            try:
                open(path, "wb").close()
            except OSError:
                return False
            return True

        def execute_script(self, *a):
            return 0

        def find_element(self, *a):
            raise NoSuchElementException()

    monkeypatch.setattr(tvb, "HAS_PILLOW", has_pillow)
    bot = tvb.TdccBot()
    bot.driver = ShotDriver()
    target = tmp_path / "missing" / "a.png"
    assert bot.smart_save_screenshot(str(target)) is True
    assert target.is_file()


# ── 路徑：打包後截圖不可落在暫存解壓夾 ──

def test_frozen_exe_saves_screenshots_beside_exe(monkeypatch, tmp_path):
    import sys
    import vote_gui
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "vote_gui.exe"))
    var = lambda value="": mock.MagicMock(**{"set.side_effect": None})
    monkeypatch.setattr(vote_gui.tk, "StringVar", var)
    monkeypatch.setattr(vote_gui.VoteApp, "load_config", lambda self: None)
    monkeypatch.setattr(vote_gui.VoteApp, "_create_widgets", lambda self: None)
    app = vote_gui.VoteApp(mock.MagicMock())
    saved = [c.args[0] for c in app.save_dir.set.call_args_list]
    assert saved == [os.path.join(str(tmp_path), "截圖儲存區")]


# ── 版控忽略 ──

def test_personal_claude_settings_are_ignored():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".gitignore"), encoding="utf-8") as f:
        assert ".claude/settings.local.json" in f.read().splitlines()


# ── 身分證欄位讀回不符：不可送出、不可截到欄位內容 ──

class PartialInput(El):
    """頁面只留下前 5 碼的身分證欄位。"""
    def __init__(self, clearable=True):
        super().__init__("input")
        self.clearable = clearable

    def send_keys(self, v):
        self.value += v[:5]

    def clear(self):
        if self.clearable:
            self.value = ""


class LoginDriver(Driver):
    """另外提供 Step 3、4 的元素，用來看有沒有被點。"""
    def __init__(self, id_input):
        super().__init__(id_input=id_input)
        self.cert, self.submit = El("div"), El("a")

    def find_element(self, by, xpath):
        if "請選擇" in xpath or "券商網路" in xpath:
            return self.cert
        if xpath.startswith("//button") and "登入" in xpath:
            return self.submit
        return super().find_element(by, xpath)


def run_login(monkeypatch, inp, coords=None, paste=None):
    """回傳 (結果, driver, 剪貼簿, 每次學習截圖當下的欄位值)。paste：按 Ctrl+V 時的行為。"""
    driver = LoginDriver(inp)
    gui, clip, shots = mock.MagicMock(), mock.MagicMock(), []
    gui.screenshot.side_effect = lambda path, region=None: shots.append((os.path.basename(path), inp.value))
    if paste:
        gui.hotkey.side_effect = lambda *keys: paste() if keys == ("ctrl", "v") else None
    monkeypatch.setattr(tvb, "pyautogui", gui)
    monkeypatch.setattr(tvb, "pyperclip", clip)
    monkeypatch.setattr(tvb, "HAS_PYAUTOGUI", True)
    monkeypatch.setattr(tvb, "HAS_CLIPBOARD", True)
    monkeypatch.setattr(tvb.webdriver, "Chrome", lambda *a, **k: driver)
    monkeypatch.setattr(tvb, "time", mock.MagicMock(**{"time.return_value": 1}))
    bot = tvb.TdccBot()
    bot.RELOGIN_WAIT_AFTER_SUBMIT = 0
    bot.human_delay = lambda *a, **k: None
    bot.locate_and_click = lambda *a, **k: False
    return bot.open_browser(FAKE_UID, coords), driver, clip, shots


def test_mismatch_without_fallback_does_not_submit(monkeypatch, capsys):
    inp = PartialInput()
    ok, driver, _clip, shots = run_login(monkeypatch, inp)
    assert ok is False
    assert (driver.cert.clicks, driver.submit.clicks) == (0, 0)
    assert inp.value == ""
    assert shots == []
    assert "手動" in capsys.readouterr().out


@pytest.mark.parametrize("clearable", [True, False])
def test_failed_fallback_paste_does_not_submit_or_capture_id(monkeypatch, clearable):
    inp = PartialInput(clearable)
    ok, driver, clip, shots = run_login(monkeypatch, inp, coords={"2": [100, 100]})
    assert ok is False
    assert (driver.cert.clicks, driver.submit.clicks) == (0, 0)
    assert [value for _name, value in shots if value] == []
    assert clip.copy.call_args_list[-1] == mock.call("")
    if clearable:
        assert inp.value == ""


def test_successful_fallback_paste_still_logs_in(monkeypatch):
    inp = PartialInput()
    ok, driver, _clip, shots = run_login(
        monkeypatch, inp, coords={"2": [100, 100]}, paste=lambda: setattr(inp, "value", FAKE_UID))
    assert ok is True
    assert driver.submit.clicks == 1
    assert [value for _name, value in shots] == [""]


def test_clipboard_cleared_when_paste_raises(monkeypatch):
    def boom():
        raise RuntimeError("paste failed")

    ok, driver, clip, _shots = run_login(
        monkeypatch, PartialInput(), coords={"2": [100, 100]}, paste=boom)
    assert ok is False
    assert driver.submit.clicks == 0
    assert clip.copy.call_args_list == [mock.call(FAKE_UID), mock.call("")]


# ── 截圖存檔失敗：整個流程停下，不可說齊全或完成 ──

def test_start_scanning_stops_when_screenshot_cannot_be_saved(monkeypatch, tmp_path, capsys):
    stop = threading.Event()
    scripts = []

    class Row:
        text = "2330 修改 查詢 撤銷"

        def find_element(self, *a):
            return "query-link"

    class ShotDriver:
        def find_elements(self, by, xpath):
            return [Row()] if xpath == "//tr" else []

        def find_element(self, *a):
            raise NoSuchElementException()

        def get(self, url):
            pass

        def execute_script(self, *a):
            scripts.append(1)
            if len(scripts) >= 3:
                stop.set()          # 保險絲：舊程式會一直重查

    fake_time = mock.MagicMock(**{"time.return_value": 1})
    fake_time.sleep.side_effect = lambda s: stop.set()   # 保險絲：舊程式停在 5 秒等待
    monkeypatch.setattr(tvb, "time", fake_time)
    bot = tvb.TdccBot()
    bot.driver, bot.wait = ShotDriver(), mock.MagicMock()
    bot.human_delay = lambda *a, **k: None
    bot.smart_save_screenshot = lambda p: False
    bot._back_to_list = lambda *a: None
    bot._get_total_pages = lambda: 1
    bot.start_scanning(str(tmp_path), stop)
    out = capsys.readouterr().out
    assert "皆已齊全" not in out and "工作已完成" not in out
    assert "存檔失敗" in out and str(tmp_path) in out
    assert len(scripts) == 1
    assert not stop.is_set()
