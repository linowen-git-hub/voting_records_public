# -*- coding: utf-8 -*-
"""TDCC「重複登入／前次未能正常登出」確認框的處理（網頁內對話框或原生 alert）。

誤點的後果是送出投票、收不回，所以只在條件全部成立時才點，其餘一律不碰。
"""
import posixpath
import re
import time
from urllib.parse import unquote, urlsplit

from selenium.webdriver.common.by import By
from selenium.common.exceptions import NoAlertPresentException, StaleElementReferenceException

# ── 重複登入確認框 ─────────────────────────────────────────────

# 對話框必須含有其中一個片語，才會點裡面的「確認」
RELOGIN_PHRASES = ("重複登入", "未能正常登出", "未正常登出", "未正確登出", "關閉前次連線")
# 按鈕文字（去掉所有空白後）必須「恰好」等於其中之一；「確認投票結果」不會相等
CONFIRM_TEXTS = ("確認", "確定")
# 對話框（含隱藏文字的全文）或原生對話框文字裡只要出現這些字，一律不碰。
# 誤點的後果是送出投票、收不回，所以寧可不點、讓流程停下存診斷資料。
FORBIDDEN_CONTAINER_TEXTS = ("投票", "送出", "同意", "選舉", "權數", "議案",
                             "確認投票結果", "投票結果", "棄權", "贊成", "反對")
DIALOG_MAX_TEXT = 400      # 對話框全文上限（含隱藏文字）：超過代表是整頁／大段落，不是對話框
DIALOG_MAX_DEPTH = 8       # 從按鈕往上找對話框容器最多幾層
TDCC_DOMAIN = "tdcc.com.tw"
LOGIN_PATH_PREFIX = "/evote/login/"

_WS = " 　\t\r\n "


def _hostname(url):
    try:
        return (urlsplit(url or "").hostname or "").lower().rstrip(".")
    except Exception:
        return ""


def is_tdcc_host(url):
    """主機名稱（解析後）是 tdcc.com.tw 或其子網域。不用子字串比對：
    https://evil.example/?x=tdcc.com.tw、tdcc.com.tw.evil.example、eviltdcc.com.tw 都不算。"""
    h = _hostname(url)
    return h == TDCC_DOMAIN or h.endswith("." + TDCC_DOMAIN)


def normalized_path(url):
    """解析網址後正規化路徑：%xx 解碼、反斜線當斜線、合併重複斜線、處理 . 與 ..。
    例如 /evote/login/../shareholder/x → /evote/shareholder/x（就不在登入頁之下）。"""
    try:
        path = urlsplit(url or "").path or ""
    except Exception:
        return ""
    path = unquote(path).replace("\\", "/")
    path = re.sub(r"/{2,}", "/", path)
    if not path.startswith("/"):
        path = "/" + path
    norm = posixpath.normpath(path)
    if path.endswith("/") and not norm.endswith("/"):
        norm += "/"
    return norm


def is_login_page_url(url):
    """https、TDCC 主機、正規化後的路徑在 /evote/login/ 之下。只有這種頁面才會自動處理重複登入框。"""
    try:
        p = urlsplit(url or "")
    except Exception:
        return False
    return p.scheme == "https" and is_tdcc_host(url) and normalized_path(url).startswith(LOGIN_PATH_PREFIX)


def _xp_label_eq(texts):
    return " or ".join(
        f"translate(normalize-space(.), '{_WS}', '')='{t}'" for t in texts)


def _xp_value_eq(texts):
    return " or ".join(
        f"translate(normalize-space(@value), '{_WS}', '')='{t}'" for t in texts)


_LBL = _xp_label_eq(CONFIRM_TEXTS)
_VAL = _xp_value_eq(CONFIRM_TEXTS)
CONFIRM_XPATH = (
    f"//button[{_LBL}]"
    f" | //input[@type='button' or @type='submit' or @type='reset'][{_VAL}]"
    f" | //*[@role='button'][{_LBL}]"
    f" | //a[{_LBL}]"
    f" | //div[{_LBL}]"
    f" | //span[{_LBL}]"
)
_TAG_RANK = {"button": 0, "input": 0, "a": 1, "div": 2, "span": 3}

FRAME_XPATH = "//iframe | //frame"


def _norm(s):
    return re.sub(r"\s+", "", s or "")


def _text_is_relogin_only(visible, full=None):
    """片語要出現在看得到的文字裡；禁字與長度用全文（含隱藏文字）判斷。"""
    v = _norm(visible)
    f = _norm(full) if full is not None else v
    if not any(p in v for p in RELOGIN_PHRASES):
        return False
    if len(f) > DIALOG_MAX_TEXT or len(v) > DIALOG_MAX_TEXT:
        return False
    if any(w in f or w in v for w in FORBIDDEN_CONTAINER_TEXTS):
        return False
    return True


def _is_recaptcha_frame(el):
    try:
        src = (el.get_attribute("src") or "").lower()
        title = (el.get_attribute("title") or "").lower()
    except Exception:
        return True
    return "recaptcha" in src or "recaptcha" in title or "hcaptcha" in src


def _label_of(el):
    try:
        t = _norm(el.text)
        if not t:
            t = _norm(el.get_attribute("value"))
        return t
    except Exception:
        return ""


def _relogin_container(el):
    """從按鈕往上找最近一個「看得到的文字」含重複登入片語的祖先；它的全文
    （含隱藏文字）必須夠小且不含任何禁字。找不到或不合格回傳 None。"""
    node = el
    for _ in range(DIALOG_MAX_DEPTH):
        try:
            node = node.find_element(By.XPATH, "..")
            tag = (node.tag_name or "").lower()
        except Exception:
            return None
        if tag in ("body", "html", "frameset"):
            return None
        try:
            visible = node.text or ""
        except Exception:
            return None
        if any(p in _norm(visible) for p in RELOGIN_PHRASES):
            try:
                full = node.get_attribute("textContent")
            except Exception:
                full = None
            if full is None:
                return None          # 拿不到全文就無法確認沒有隱藏禁字 → 不點
            return node if _text_is_relogin_only(visible, full) else None
    return None


def _find_confirm_in_context(driver):
    """在目前的 frame 內找重複登入對話框的「確認」。回傳 (button, container) 或 (None, None)。"""
    try:
        cands = driver.find_elements(By.XPATH, CONFIRM_XPATH)
    except Exception:
        return None, None
    ranked = []
    for i, el in enumerate(cands):
        try:
            tag = (el.tag_name or "").lower()
        except Exception:
            continue
        rank = _TAG_RANK.get(tag, 0 if tag not in ("div", "span") else 2)
        ranked.append((rank, i, el))
    ranked.sort(key=lambda r: (r[0], r[1]))
    for _r, _i, el in ranked:
        try:
            if not el.is_displayed():
                continue
        except Exception:
            continue
        if _label_of(el) not in CONFIRM_TEXTS:
            continue
        container = _relogin_container(el)
        if container is not None:
            return el, container
    return None, None


def _click(driver, el):
    try:
        el.click()
    except Exception:
        driver.execute_script("arguments[0].click();", el)


def _wait_gone(el, container, timeout, poll):
    deadline = time.monotonic() + max(timeout, 0)
    while True:
        try:
            if not container.is_displayed() or not el.is_displayed():
                return True
        except StaleElementReferenceException:
            return True
        except Exception:
            # 點擊後跳轉、或冒出原生 alert 時讀不到元素，視為對話框已離開
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(poll)


def _try_native_alert(driver, log, known_url):
    """回傳 True=已接受重複登入 alert；False=有 alert 但不符規則（不碰）；None=沒有 alert。
    原生對話框開著時無法讀網址，所以用 known_url（這次呼叫先前讀到的、或呼叫端提供的）。"""
    try:
        alert = driver.switch_to.alert
        text = alert.text or ""
    except NoAlertPresentException:
        return None
    except Exception:
        return None
    if not is_login_page_url(known_url):
        log("-> [警告] 出現原生對話框，但無法確認目前在 TDCC 登入頁，不自動處理（請人工檢查）。")
        return False
    if _text_is_relogin_only(text):
        alert.accept()
        log("-> [重複登入] 原生對話框，已按『確定』。")
        return True
    log("-> [警告] 出現不符重複登入規則的原生對話框，不自動處理（請人工檢查）。")
    return False


def _scan_frames(driver, depth, where, log, close_timeout, poll, click=True):
    """在目前 context 與其子 frame 裡找（click=True 時並點擊）。
    回傳 True/False（已點擊並關閉與否；click=False 時 True＝找到）或 None（沒找到）。"""
    el, container = _find_confirm_in_context(driver)
    if el is not None:
        if not click:
            return True
        _click(driver, el)
        closed = _wait_gone(el, container, close_timeout, poll)
        if closed:
            log(f"-> [重複登入] 在{where}偵測到確認框，已點『確認』，對話框已關閉。")
        else:
            log(f"-> [重複登入] 在{where}點了『確認』，但對話框沒有消失。")
        return closed
    if depth <= 0:
        return None
    try:
        frames = driver.find_elements(By.XPATH, FRAME_XPATH)
    except Exception:
        return None
    for idx, fr in enumerate(frames):
        if _is_recaptcha_frame(fr):
            continue  # 人機驗證的 frame 一律不進去
        try:
            if not fr.is_displayed():
                continue
            driver.switch_to.frame(fr)
        except Exception:
            continue
        try:
            r = _scan_frames(driver, depth - 1, f"{where}>iframe#{idx}", log, close_timeout, poll, click)
        finally:
            try:
                driver.switch_to.parent_frame()
            except Exception:
                pass
        if r is not None:
            return r
    return None


def relogin_dialog_present(driver, frame_depth=2):
    """只偵測、不點擊：目前頁面（任何網址）有沒有符合規則的重複登入對話框。"""
    try:
        driver.switch_to.default_content()
    except Exception:
        pass
    try:
        return bool(_scan_frames(driver, frame_depth, "", _noop_log, 0, 0, click=False))
    finally:
        try:
            driver.switch_to.default_content()
        except Exception:
            pass


def _noop_log(*_a, **_k):
    pass


def _safe_url(driver):
    try:
        return driver.current_url or ""
    except Exception:
        return None   # 讀不到（例如原生對話框開著）


def dismiss_relogin_dialog(driver, timeout=4.0, poll=0.3, close_timeout=3.0,
                           log=print, frame_depth=2, last_url=None):
    """等待並處理「重複登入／前次未能正常登出」確認框。

    只在以下條件全部成立時才點擊：
      1. 目前網址是 TDCC 登入頁：https、解析後的主機名稱是 tdcc.com.tw 或其子網域、
         路徑在 /evote/login/ 之下（is_login_page_url）。其他頁面一律不點，只記 log。
      2. 元素可見，去掉空白後文字恰為「確認」或「確定」（「確認投票結果」「取消」不符）。
      3. 往上 DIALOG_MAX_DEPTH 層內有祖先的可見文字含 RELOGIN_PHRASES；該祖先的全文
         （含隱藏文字）不超過 DIALOG_MAX_TEXT 字、不含任何 FORBIDDEN_CONTAINER_TEXTS。
    主文件與 iframe（最多 frame_depth 層，略過 reCAPTCHA frame）都會找。
    原生 alert／confirm 套用同一套片語、禁字、長度規則，也只在登入頁上才 accept；
    因為對話框開著時讀不到網址，判斷用的是先前讀到的網址或 last_url。

    timeout=0 只掃一次；>0 時每 poll 秒重掃直到逾時。
    回傳 True＝確實處理掉（點擊後對話框已消失）；False＝沒有出現、不符規則或處理失敗。
    """
    deadline = time.monotonic() + max(timeout or 0, 0)
    known_url = last_url
    warned = False
    while True:
        a = _try_native_alert(driver, log, known_url)
        if a is not None:
            return a
        url = _safe_url(driver)
        if url is not None:
            known_url = url
        if not is_login_page_url(url or ""):
            if not warned and relogin_dialog_present(driver, frame_depth):
                log("-> [重複登入] 非登入頁出現疑似重複登入對話框，不自動處理"
                    f"（網址不在 TDCC {LOGIN_PATH_PREFIX} 之下）。")
                warned = True
            if time.monotonic() >= deadline:
                return False
            time.sleep(poll)
            continue
        try:
            driver.switch_to.default_content()
        except Exception:
            pass
        r = _scan_frames(driver, frame_depth, "主文件", log, close_timeout, poll)
        try:
            driver.switch_to.default_content()
        except Exception:
            pass
        if r is not None:
            return r
        if time.monotonic() >= deadline:
            return False
        time.sleep(poll)
