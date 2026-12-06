"""外掛裡「不在介面上」的文字（錯誤訊息、紀錄檔警告）：雙語，依介面語言挑。

介面上的文字用 `api.add_strings`；這些文字是由不碰 Qt 的程式（用戶端、工作紀錄）丟出來的，
沒有 `ctx` 可以查字串表，所以放在這裡。語言在 `register()` 時設定一次（語言整個執行期間不會變）。
"""

from __future__ import annotations

from typing import Any

MESSAGES = {
    "zh_TW": {
        "keyring_read": "讀不到 Windows 認證管理員：{kind}",
        "token_empty": "token 是空的",
        "keyring_write": "存不進 Windows 認證管理員：{kind}",
        "keyring_delete": "刪不掉 Windows 認證管理員裡的 token：{kind}",
        "dynamic": "電路有中途測量、重置或條件（if），這個外掛還不能送到真機。",
        "demo_gone": "示範模式的結果只存在這一次執行；紀錄裡有存計數，請直接看紀錄。",
        "no_token": "還沒有 token：請先輸入並儲存 IBM Quantum 的 API token。",
        "act_backends": "取得後端清單失敗",
        "act_submit": "送出工作失敗",
        "act_status": "查詢工作狀態失敗",
        "act_result": "取回結果失敗",
        "act_cancel": "取消工作失敗",
        "act_wrap": "{action}：{kind}: {detail}",
        "act_cause": "\n底下真正的原因：{cause}",
        "hint_account": "\n請檢查：(1) 貼上的是 IBM Quantum Platform 上建立的 API key（舊版 IBM Quantum 的 token 已經不能用），而且前後沒有多餘的字元；(2) 這台電腦的網路能連到 IBM（學校或公司的網路可能擋住，上面「底下真正的原因」會是連線或憑證相關的錯誤）；(3) 帳號已經有服務實例（Open Plan）。",
        "store_broken": "工作紀錄讀不懂（{kind}），已改名備份成 {name}，從空白開始。",
    },
    "en": {
        "keyring_read": "Cannot read the Windows Credential Manager: {kind}",
        "token_empty": "The token is empty",
        "keyring_write": "Cannot save to the Windows Credential Manager: {kind}",
        "keyring_delete": "Cannot delete the token from the Windows Credential Manager: {kind}",
        "dynamic": "The circuit has mid-circuit measurement, reset or conditions (if); this plugin cannot send it to hardware yet.",
        "demo_gone": "Demo-mode results only exist for this run; the record keeps the counts, so look at the record directly.",
        "no_token": "There is no token yet: enter and save your IBM Quantum API token first.",
        "act_backends": "Could not get the backend list",
        "act_submit": "Could not submit the job",
        "act_status": "Could not check the job status",
        "act_result": "Could not retrieve the result",
        "act_cancel": "Could not cancel the job",
        "act_wrap": "{action}: {kind}: {detail}",
        "act_cause": "\nUnderlying cause: {cause}",
        "hint_account": "\nPlease check: (1) the token is an API key created on the IBM Quantum Platform (tokens from the old IBM Quantum are no longer accepted) with no extra characters before or after it; (2) this computer can reach IBM (a school or company network may block it; the 'Underlying cause' above would then be a connection or certificate error); (3) the account already has a service instance (Open Plan).",
        "store_broken": "The job record could not be understood ({kind}); it was renamed to {name} as a backup and a new empty one was started.",
    },
}

_language = "zh_TW"


def set_language(code: str) -> None:
    global _language
    _language = code if code in MESSAGES else "zh_TW"


def msg(key: str, **params: Any) -> str:
    return MESSAGES[_language][key].format(**params)
