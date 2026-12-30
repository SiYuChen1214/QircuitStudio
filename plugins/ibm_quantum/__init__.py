"""IBM Quantum 外掛：把電路送到真實的量子電腦，查看排隊、取回結果、和模擬並排比較。

這個外掛示範一個比較完整的外掛：有面板、設定、背景執行緒、存檔的工作紀錄，還要處理祕密值。
- **token 只存在 Windows 認證管理員**（`client.TokenStore`），絕不寫進設定、日誌、工作紀錄或匯出的設定檔。
  拿到 token 的地方都會 `secrets.register`，日誌與錯誤視窗會把它洗成 `***`。
- 所有網路都在背景執行緒。
- 也有示範模式：用假後端在本機跑，不需要帳號。

程式碼分三層：`client.py`（用戶端與 token，不碰 Qt）、`store.py`（工作紀錄）、`compare.py`
（和模擬比較的計算），`panel.py` 是 Qt 面板。
"""

from __future__ import annotations

from qcs.app.panels import PanelSpec
from qcs.app.settings import SettingSpec

from .texts import set_language

PREFIX = "com.qcircuitstudio.ibm-quantum"
PANEL_ID = f"{PREFIX}.panel"

TEXT = {
    "zh_TW": {
        "panel": "IBM Quantum",
        "instance": "IBM Quantum 服務實例（CRN）",
        "instance.desc": "選填。留空就自動挑你的 Open Plan 實例。CRN 不是祕密，可以存在設定裡；API token 不行，只存在 Windows 認證管理員。",
        "heading.account": "帳號",
        "heading.submit": "送出",
        "heading.jobs": "工作",
        "heading.result": "結果",
        "demo": "示範模式（假後端，本機，不需要帳號）",
        "demo.tip": "用假後端在你的電腦上跑，走同一條程式路徑（轉譯成基底閘、SamplerV2、取回計數），立刻完成；可以先練習介面。",
        "token.placeholder": "貼上 IBM Quantum 的 API token（只存在 Windows 認證管理員）",
        "token.save": "儲存 token",
        "token.clear": "清除已存的 token",
        "token.saved": "已把 token 存進 Windows 認證管理員，輸入框已清空。",
        "token.cleared": "已從 Windows 認證管理員刪除 token。",
        "token.check.ok": "長度 {n} 個字元，格式看起來正常。",
        "token.check.bad": "長度 {n} 個字元。IBM Cloud 的 API key 通常是 {want} 個字元、只有英數字與 - _，這串字可能不是 API key（例如貼成了 key 的 ID 或名稱）。建立 key 時金鑰只會顯示一次，請重新建立並複製那一串。",
        "token.status.saved.n": "已儲存 token（長度 {n}；在 Windows 認證管理員，這裡不會顯示它）。",
        "token.status.demo": "示範模式不需要 token。",
        "token.status.saved": "已儲存 token（在 Windows 認證管理員；這裡不會顯示它）。",
        "token.status.none": "還沒有 token。到 IBM Quantum 平台建立 API key 後貼在上面。",
        "load": "載入後端清單",
        "backend": "後端",
        "backend.item": "{name}（{n} 個位元，排隊 {pending} 個）",
        "loading": "連線中…（背景進行）",
        "slow": "還在等 IBM 回應…（超過 45 秒了）。可能是網路很慢，或帳號設定有問題；等一下，或按「載入後端清單」重試。",
        "backend.placeholder": "（先按右邊的「載入後端清單」）",
        "loaded_none": "連上了，但沒有找到可以用的後端。可能是帳號沒有可用的服務實例（例如沒有 Open Plan），或需要到「設定」填上「服務實例（CRN）」；也可以先用示範模式。",
        "loaded": "找到 {n} 個後端（排隊最少的在最前面）。",
        "shots": "取樣次數",
        "level": "最佳化等級",
        "level.tip": "送出前要把電路轉成該後端的基底閘與連線（真機只認得這個）。0 不最佳化，3 最積極；預設 1。轉譯用固定的種子，結果可重現。",
        "submit": "送出目前的電路",
        "submit.hold": "按住以送出到真機",
        "submit.confirm": "要把目前的電路送到 IBM Quantum 的真機嗎？\n\nOpen Plan 每個月的 QPU 使用時間有限，送出會用掉一部分；而且要排隊，可能幾分鐘到幾小時。送出後可以關掉程式，之後再回來取回結果。",
        "need_backend": "請先載入後端清單，並選一個後端。",
        "too_many_qubits": "這個電路有 {n} 個位元，{name} 最多 {limit} 個。請換一個位元數更多的後端，或減少電路的位元。",
        "submitting": "送出中…（轉譯並送出，背景進行）",
        "submitted": "已送出（工作代號 {id}…）。到「工作」表看狀態。",
        "col.time": "時間",
        "col.backend": "後端",
        "col.shots": "次數",
        "col.status": "狀態",
        "col.depth": "深度／雙位元閘",
        "refresh": "更新狀態",
        "cancel": "取消工作",
        "remove": "刪除紀錄",
        "remove.confirm": "要刪除這筆工作紀錄嗎？\n\n這台電腦存的計數與電路會一起刪掉，不能復原。IBM Quantum 上的工作不會被取消。",
        "remove.hold": "按住以刪除紀錄",
        "nothing_pending": "沒有排隊中的工作。",
        "refreshing": "更新中…（背景進行）",
        "refreshed": "狀態已更新。",
        "status.INITIALIZING": "準備中",
        "status.QUEUED": "排隊中",
        "status.RUNNING": "執行中",
        "status.DONE": "完成",
        "status.CANCELLED": "已取消",
        "status.ERROR": "失敗",
        "noise": "也顯示對應的假後端雜訊模擬",
        "noise.tip": "用同名假後端（那一天的校正資料快照）做雜訊模擬當參考；和這次真機的狀況不會完全一樣。",
        "noise.none": "{name} 沒有對應的假後端，所以沒有雜訊模擬可以比。",
        "result.none": "這個工作還沒有結果（排隊中、執行中，或已取消／失敗）。",
        "result.too_big": "電路有 {n} 個位元，這台電腦的記憶體不夠算理想模擬，所以只顯示取回的結果。",
        "comparing": "計算比較用的模擬…（背景進行）",
        "legend.ideal": "理想模擬",
        "legend.hardware": "真機 {name}",
        "legend.demo": "示範 {name}",
        "legend.noisy": "雜訊模擬 {name}",
        "figure.title": "當時送出的電路（{shots} 次，Z 基底）",
        "figure.ylabel": "機率",
        "figure.xlabel": "測量結果（最左邊是 q0）",
        "tv": "{name} 與理想的差異（TVD）：{value}",
        "tv.noisy": "和雜訊模擬的差異（TVD）：{value}",
        "result.transpiled": "轉譯：最佳化等級 {level}，深度 {depth}，雙位元閘 {two}。",
    },
    "en": {
        "panel": "IBM Quantum",
        "instance": "IBM Quantum service instance (CRN)",
        "instance.desc": "Optional. Leave empty to pick your Open Plan instance automatically. A CRN is not secret and may be stored in the settings; the API token may not, and lives only in the Windows Credential Manager.",
        "heading.account": "Account",
        "heading.submit": "Submit",
        "heading.jobs": "Jobs",
        "heading.result": "Result",
        "demo": "Demo mode (fake backend, local, no account needed)",
        "demo.tip": "Runs on a fake backend on your computer, through the same code path (transpile to basis gates, SamplerV2, retrieve counts), and finishes immediately; a good way to practice the interface.",
        "token.placeholder": "Paste your IBM Quantum API token (stored only in the Windows Credential Manager)",
        "token.save": "Save token",
        "token.clear": "Delete saved token",
        "token.saved": "The token was saved to the Windows Credential Manager and the input box was cleared.",
        "token.cleared": "The token was deleted from the Windows Credential Manager.",
        "token.check.ok": "{n} characters; the format looks fine.",
        "token.check.bad": "{n} characters. An IBM Cloud API key is normally {want} characters of letters, digits, - and _, so this may not be an API key (for example the key's ID or name was pasted). The key itself is shown only once when it is created; create a new one and copy that string.",
        "token.status.saved.n": "A token is saved ({n} characters; in the Windows Credential Manager, never shown here).",
        "token.status.demo": "Demo mode needs no token.",
        "token.status.saved": "A token is saved (in the Windows Credential Manager; it is never shown here).",
        "token.status.none": "No token yet. Create an API key on the IBM Quantum platform and paste it above.",
        "load": "Load backends",
        "backend": "Backend",
        "backend.item": "{name} ({n} qubits, {pending} queued)",
        "loading": "Connecting… (in the background)",
        "slow": "Still waiting for IBM… (over 45 seconds). The network may be slow, or there may be a problem with the account setup; wait a bit, or press Load backends to retry.",
        "backend.placeholder": "(press Load backends on the right first)",
        "loaded_none": "Connected, but no usable backend was found. The account may have no usable service instance (for example no Open Plan), or you may need to enter the Service instance (CRN) in the Settings; you can also use demo mode for now.",
        "loaded": "Found {n} backends (least busy first).",
        "shots": "Shots",
        "level": "Optimization level",
        "level.tip": "Before submitting, the circuit is transpiled to the backend's basis gates and connectivity (the hardware only understands that). 0 is no optimization, 3 is the most aggressive; the default is 1. The transpiler uses a fixed seed, so results are reproducible.",
        "submit": "Submit current circuit",
        "submit.hold": "Hold to submit to the real device",
        "submit.confirm": "Send the current circuit to a real IBM Quantum computer?\n\nOpen Plan has a limited QPU time budget per month and this will use some of it; it also has to queue, which can take minutes to hours. After submitting you can close the program and come back later to retrieve the result.",
        "need_backend": "Load the backend list and choose a backend first.",
        "too_many_qubits": "The circuit has {n} qubits but {name} supports at most {limit}. Choose a larger backend or use fewer qubits.",
        "submitting": "Submitting… (transpiling and sending, in the background)",
        "submitted": "Submitted (job id {id}…). See the Jobs table for its status.",
        "col.time": "Time",
        "col.backend": "Backend",
        "col.shots": "Shots",
        "col.status": "Status",
        "col.depth": "Depth / 2-qubit gates",
        "refresh": "Update status",
        "cancel": "Cancel job",
        "remove": "Delete record",
        "remove.confirm": "Delete this job record?\n\nThe counts and circuit saved on this computer are deleted and cannot be restored. The job on IBM Quantum is not cancelled.",
        "remove.hold": "Hold to delete the record",
        "nothing_pending": "No jobs are waiting.",
        "refreshing": "Updating… (in the background)",
        "refreshed": "Status updated.",
        "status.INITIALIZING": "Preparing",
        "status.QUEUED": "Queued",
        "status.RUNNING": "Running",
        "status.DONE": "Done",
        "status.CANCELLED": "Cancelled",
        "status.ERROR": "Failed",
        "noise": "Also show the matching fake-backend noisy simulation",
        "noise.tip": "Uses the fake backend of the same name (a snapshot of that day's calibration data) for a noisy simulation as a reference; it will not match this particular hardware run exactly.",
        "noise.none": "{name} has no matching fake backend, so there is no noisy simulation to compare with.",
        "result.none": "This job has no result yet (queued, running, cancelled or failed).",
        "result.too_big": "The circuit has {n} qubits. This computer does not have enough memory for the ideal simulation, so only the retrieved result is shown.",
        "comparing": "Computing the simulation to compare with… (in the background)",
        "legend.ideal": "Ideal simulation",
        "legend.hardware": "Hardware {name}",
        "legend.demo": "Demo {name}",
        "legend.noisy": "Noisy simulation {name}",
        "figure.title": "The circuit as submitted ({shots} shots, Z basis)",
        "figure.ylabel": "Probability",
        "figure.xlabel": "Measurement result (q0 is leftmost)",
        "tv": "{name}: difference from ideal (TVD): {value}",
        "tv.noisy": "Difference from the noisy simulation (TVD): {value}",
        "result.transpiled": "Transpiled: optimization level {level}, depth {depth}, two-qubit gates {two}.",
    },
}


def register(api) -> None:
    set_language(api.language)  # 錯誤訊息的語言：啟用時依介面語言決定
    for language, texts in TEXT.items():
        api.add_strings({f"{PREFIX}.{k}": v for k, v in texts.items()}, language=language)
    api.settings.register(
        SettingSpec(
            id=f"{PREFIX}.instance",
            type="str",
            default="",
            title_key=f"{PREFIX}.instance",
            description_key=f"{PREFIX}.instance.desc",
            section="section.general",
            tags=("ibm", "quantum", "crn", "instance", "真機"),
            advanced=True,
        )
    )
    api.settings.register(  # 面板上的「示範模式」勾選，記到下次開啟
        SettingSpec(
            id=f"{PREFIX}.demo",
            type="bool",
            default=False,
            title_key=f"{PREFIX}.demo",
            section="section.general",
            hidden=True,
        )
    )
    if api.gui is not None:
        api.gui.panels.register(
            PanelSpec(
                id=PANEL_ID,
                title_key=f"{PREFIX}.panel",
                factory=_make_panel,
                default_area="center",
                relative_to="results.histogram",
            )
        )


def _make_panel(ctx):
    # 延遲 import：沒有介面（腳本、測試）載入外掛時不需要 Qt，也不需要 keyring
    from .panel import IBMPanel
    from .store import JobStore

    return IBMPanel(ctx, JobStore(ctx.paths.data / "ibm_jobs.json"))
