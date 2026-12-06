"""IBM Quantum 外掛（階段 7a）：token 安全、用戶端、工作紀錄、和模擬比較。

驗收（階段 7）：**搜尋整個專案資料夾與設定資料夾，都找不到 token 字串**（自動測試）。
這裡用一個假的 token，讓它真的流過所有可能洩漏的路徑——存取、錯誤訊息、日誌檔、設定檔、匯出的
設定檔、工作紀錄——再掃描程式資料夾、設定資料夾、使用者家目錄。

不需要 IBM 帳號：真機的服務用假的類別取代（記錄收到的參數）；送出與取回結果則用
`qiskit_ibm_runtime.fake_provider` 的假後端，在本機走真正的 `SamplerV2` 程式路徑。
"""

from __future__ import annotations

import importlib
import json
import logging
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest

from qcs.app import secrets
from qcs.app.errors import explain
from qcs.core.model import CircuitModel
from qcs.core.templates import TEMPLATES
from qcs.gui.app import build_context

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = "com.qcircuitstudio.ibm-quantum"
SENTINEL = "ibmtok-SENTINEL-7f3a9c1e5b2d4a68-DO-NOT-LEAK"
BELL = TEMPLATES.get("bell.phi_plus").build()


# ── 載入外掛的子模組（外掛用合成名稱載入，測試自己用路徑載入同一份程式）──────
@pytest.fixture(scope="module")
def ibm():
    sys.path.insert(0, str(ROOT / "plugins"))
    try:
        yield SimpleNamespace(
            client=importlib.import_module("ibm_quantum.client"),
            store=importlib.import_module("ibm_quantum.store"),
            compare=importlib.import_module("ibm_quantum.compare"),
            texts=importlib.import_module("ibm_quantum.texts"),
        )
    finally:
        sys.path.remove(str(ROOT / "plugins"))
        for name in [n for n in sys.modules if n == "ibm_quantum" or n.startswith("ibm_quantum.")]:
            sys.modules.pop(name)


class FakeKeyring:
    """記憶體版的 keyring：測試不碰真正的 Windows 認證管理員。"""

    class PasswordDeleteError(Exception):
        pass

    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}

    def get_password(self, service, account):
        return self.data.get((service, account))

    def set_password(self, service, account, password):
        self.data[(service, account)] = password

    def delete_password(self, service, account):
        if (service, account) not in self.data:
            raise self.PasswordDeleteError("not found")
        del self.data[(service, account)]


@pytest.fixture(autouse=True)
def clean_secrets():
    secrets.clear()
    yield
    secrets.clear()


def snapshot_of(model: CircuitModel) -> dict:
    return model.snapshot()


# ── token 存取 ───────────────────────────────────────────────────────────
def test_token_round_trip_uses_only_keyring_and_registers_the_secret(ibm) -> None:
    kr = FakeKeyring()
    store = ibm.client.TokenStore(kr)
    assert store.get() is None and not store.has()
    store.set(f"  {SENTINEL}  ")  # 前後空白會被拿掉
    assert store.has() and store.get() == SENTINEL
    assert list(kr.data) == [(ibm.client.KEYRING_SERVICE, ibm.client.KEYRING_ACCOUNT)]
    assert secrets.scrub(f"token={SENTINEL}") == "token=***"  # 已登記：之後會被洗掉
    store.delete()
    assert not store.has()
    store.delete()  # 本來就沒有：不算錯


def test_keyring_failures_become_plain_errors_without_the_token(ibm) -> None:
    class Broken(FakeKeyring):
        def set_password(self, service, account, password):
            raise RuntimeError(f"backend exploded with {password}")

    with pytest.raises(ibm.client.IBMError) as info:
        ibm.client.TokenStore(Broken()).set(SENTINEL)
    assert SENTINEL not in str(info.value) and "RuntimeError" in str(info.value)
    with pytest.raises(ibm.client.IBMError, match=r"空的|empty"):
        ibm.client.TokenStore(FakeKeyring()).set("   ")


# ── 洗除祕密值 ───────────────────────────────────────────────────────────
def test_scrub_replaces_registered_secrets_and_ignores_short_ones() -> None:
    secrets.register("abc")  # 太短：不登記，不然一般文字會被誤洗
    assert secrets.scrub("abc def") == "abc def"
    secrets.register(SENTINEL)
    secrets.register(SENTINEL + "-longer")  # 長的先洗，不會洗到一半
    assert secrets.scrub(f"x {SENTINEL}-longer y {SENTINEL}") == "x *** y ***"


def test_the_log_filter_scrubs_messages_and_tracebacks(tmp_path) -> None:
    secrets.register(SENTINEL)
    log_file = tmp_path / "qcs.log"
    handler = logging.FileHandler(log_file, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    handler.addFilter(secrets.ScrubFilter())
    logger = logging.getLogger("qcs.test_scrub")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        logger.info("login with %s", SENTINEL)
        try:
            raise RuntimeError(f"auth failed for {SENTINEL}")
        except RuntimeError:
            logger.exception("boom")
    finally:
        logger.removeHandler(handler)
        handler.close()
    text = log_file.read_text(encoding="utf-8")
    assert SENTINEL not in text and "***" in text and "auth failed" in text


def test_error_explanations_never_show_a_registered_secret() -> None:
    secrets.register(SENTINEL)
    for exc in (
        ValueError(f"bad token {SENTINEL}"),
        RuntimeError(f"unexpected {SENTINEL}"),
        OSError(f"io {SENTINEL}"),
    ):
        info = explain(exc)
        assert SENTINEL not in info.detail and SENTINEL not in info.message


def test_setup_logging_adds_the_filter_and_quiets_noisy_packages(tmp_path, paths) -> None:
    from qcs.gui.early import setup_logging

    root = logging.getLogger()
    before = list(root.handlers)
    try:
        setup_logging(paths)
        added = [h for h in root.handlers if h not in before]
        assert added and any(isinstance(f, secrets.ScrubFilter) for h in added for f in h.filters)
        for name in ("qiskit", "qiskit_ibm_runtime", "urllib3", "requests", "ibm_cloud_sdk_core"):
            assert logging.getLogger(name).level == logging.WARNING
    finally:
        for h in root.handlers[:]:
            if h not in before:
                root.removeHandler(h)
                h.close()


# ── 電路 ─────────────────────────────────────────────────────────────────
def model_of(n: int, ops: list[tuple]) -> CircuitModel:
    m = CircuitModel(num_qubits=n)
    for gate, qubits, *rest in ops:
        m.operations.append(m.new_operation(gate, tuple(qubits), **(rest[0] if rest else {})))
    return m


def test_hardware_circuit_measures_everything_unless_the_user_drew_measurements(ibm) -> None:
    plain = ibm.client.hardware_circuit(BELL)
    assert plain.num_clbits == 2 and plain.count_ops().get("measure") == 2
    drawn = model_of(2, [("h", (0,)), ("measure", (1,), {"clbits": (0,)})])
    qc = ibm.client.hardware_circuit(drawn)
    assert qc.num_clbits == 1 and qc.count_ops().get("measure") == 1


def test_dynamic_circuits_are_refused_in_plain_words_in_both_languages(ibm) -> None:
    dynamic = model_of(
        2, [("h", (0,)), ("measure", (0,), {"clbits": (0,)}), ("x", (1,), {"condition": (0, 1)})]
    )
    try:
        ibm.texts.set_language("zh_TW")
        with pytest.raises(ibm.client.IBMError, match="條件"):
            ibm.client.hardware_circuit(dynamic)
        ibm.texts.set_language("en")
        with pytest.raises(ibm.client.IBMError, match="conditions"):
            ibm.client.hardware_circuit(dynamic)
    finally:
        ibm.texts.set_language("zh_TW")


def test_counts_are_normalized_without_register_spaces(ibm) -> None:
    assert ibm.client.normalize_counts({"01 10": 3, "0110": 2}) == {"0110": 5}


# ── 示範模式（本機假後端，走真正的 SamplerV2 路徑）────────────────────────
def test_demo_mode_runs_bell_through_the_real_sampler_path(ibm) -> None:
    client = ibm.client.make_client(None, "", demo=True)
    names = [b.name for b in client.list_backends()]
    assert "FakeManilaV2" in names
    sub = client.submit(ibm.client.hardware_circuit(BELL), "FakeManilaV2", 4000, 1)
    assert sub.counts is not None and sum(sub.counts.values()) == 4000
    assert set(sub.counts) <= {"00", "01", "10", "11"}
    assert (sub.counts["00"] + sub.counts["11"]) / 4000 > 0.9  # Bell：幾乎只有 00 和 11
    assert sub.depth > 0 and sub.two_qubit >= 1 and sub.level == 1
    assert client.status(sub.job_id).status == "DONE" and client.counts(sub.job_id) == sub.counts


def test_demo_mode_bit_order_matches_the_simulator_convention(ibm) -> None:
    """X 只作用在 q1：計數字串最右邊是 q0，所以結果是 '10'（和模擬一致）。"""
    model = model_of(2, [("x", (1,))])
    sub = ibm.client.make_client(None, "", True).submit(
        ibm.client.hardware_circuit(model), "FakeManilaV2", 2000, 1
    )
    assert max(sub.counts, key=sub.counts.get) == "10"


def test_explicit_measurements_keep_their_own_bit_width(ibm) -> None:
    model = model_of(2, [("x", (1,)), ("measure", (1,), {"clbits": (0,)})])
    sub = ibm.client.make_client(None, "", True).submit(
        ibm.client.hardware_circuit(model), "FakeManilaV2", 1000, 1
    )
    assert set(sub.counts) <= {"0", "1"} and sub.counts.get("1", 0) > 900


def test_the_transpile_is_reproducible_with_the_fixed_seed(ibm) -> None:
    from qcs.core.noise.fake import load_fake_backend

    be = load_fake_backend("FakeManilaV2")
    qc = ibm.client.hardware_circuit(model_of(3, [("h", (0,)), ("cx", (0, 2)), ("cx", (2, 1))]))
    a, b = ibm.client.isa_circuit(qc, be, 1), ibm.client.isa_circuit(qc, be, 1)
    assert (a.depth(), a.count_ops()) == (b.depth(), b.count_ops())
    assert set(a.count_ops()) <= set(be.operation_names) | {
        "measure",
        "barrier",
    }  # 只用後端的基底閘


# ── 真機用戶端（服務用假的）─────────────────────────────────────────────
class FakeService:
    """記錄建構參數；backend/job 用本機的假後端與真的 SamplerV2 工作。"""

    instances: ClassVar[list[FakeService]] = []
    fail_with: ClassVar[Exception | None] = None

    def __init__(self, **kwargs) -> None:
        if FakeService.fail_with is not None:
            raise FakeService.fail_with
        self.kwargs = kwargs
        self.jobs: dict[str, object] = {}
        FakeService.instances.append(self)

    @staticmethod
    def save_account(*a, **k):  # 絕不可以被呼叫：它會把 token 寫進 ~/.qiskit
        raise AssertionError("save_account must never be called")

    def backends(self, **kwargs):
        from qcs.core.noise.fake import load_fake_backend

        be = load_fake_backend("FakeManilaV2")
        be.name = "ibm_manila"  # 真機的名稱
        return [be]

    def backend(self, name):
        from qcs.core.noise.fake import load_fake_backend

        return load_fake_backend("FakeManilaV2")

    def job(self, job_id):
        return FakeService.shared_jobs[job_id]

    shared_jobs: ClassVar[dict[str, object]] = {}


@pytest.fixture
def fake_service(monkeypatch):
    FakeService.instances.clear()
    FakeService.fail_with = None
    FakeService.shared_jobs = {}
    from qcs.core.noise.fake import import_ibm_runtime

    runtime = import_ibm_runtime()
    monkeypatch.setattr(runtime, "QiskitRuntimeService", FakeService)
    return FakeService


def test_the_service_gets_the_token_directly_and_prefers_the_open_plan(ibm, fake_service) -> None:
    client = ibm.client.RuntimeClient(SENTINEL, "")
    client.list_backends()
    (service,) = fake_service.instances
    assert service.kwargs == {
        "channel": "ibm_quantum_platform",
        "token": SENTINEL,
        "plans_preference": ["open"],
    }
    ibm.client.RuntimeClient(
        SENTINEL, " crn:v1:bluemix:public:quantum-computing:us-east:a/x:y:: "
    ).list_backends()
    assert fake_service.instances[1].kwargs["instance"].startswith("crn:v1")
    assert "plans_preference" not in fake_service.instances[1].kwargs  # 指定了實例就不用猜


def test_listing_backends_sorts_by_queue_and_reports_sizes(ibm, fake_service) -> None:
    (info,) = ibm.client.RuntimeClient(SENTINEL, "").list_backends()
    assert (info.name, info.num_qubits) == ("ibm_manila", 5) and info.pending_jobs >= 0


def test_submit_status_counts_and_cancel_through_the_runtime_client(ibm, fake_service) -> None:
    client = ibm.client.RuntimeClient(SENTINEL, "")
    sub = client.submit(ibm.client.hardware_circuit(BELL), "ibm_manila", 2000, 1)
    # 登記這個工作，讓假服務的 job() 找得到（真機會用工作代號向伺服器要）
    from qcs.core.noise.fake import import_ibm_runtime, load_fake_backend

    import_ibm_runtime()
    from qiskit_ibm_runtime import SamplerV2

    be = load_fake_backend("FakeManilaV2")
    job = SamplerV2(mode=be).run(
        [ibm.client.isa_circuit(ibm.client.hardware_circuit(BELL), be, 1)], shots=2000
    )
    job.result()  # 本機的假工作在背景執行緒跑：先等它做完
    fake_service.shared_jobs[sub.job_id] = job
    assert client.status(sub.job_id).status == "DONE" and client.status(sub.job_id).final
    counts = client.counts(sub.job_id)
    assert sum(counts.values()) == 2000 and (counts["00"] + counts["11"]) / 2000 > 0.9
    cancelled: list[bool] = []
    fake_service.shared_jobs["x"] = SimpleNamespace(cancel=lambda: cancelled.append(True))
    client.cancel("x")
    assert cancelled == [True]


def test_a_failed_job_reports_a_scrubbed_error(ibm, fake_service) -> None:
    secrets.register(SENTINEL)
    fake_service.shared_jobs["j"] = SimpleNamespace(
        status=lambda: "ERROR", error_message=lambda: f"rejected token {SENTINEL}"
    )
    state = ibm.client.RuntimeClient(SENTINEL, "").status("j")
    assert state.status == "ERROR" and state.final and SENTINEL not in state.error


def test_network_errors_never_carry_the_token(ibm, fake_service) -> None:
    fake_service.fail_with = RuntimeError(f"401 unauthorized: token {SENTINEL} is invalid")
    client = ibm.client.RuntimeClient(SENTINEL, "")
    for call in (client.list_backends, lambda: client.status("j"), lambda: client.counts("j")):
        with pytest.raises(ibm.client.IBMError) as info:
            call()
        assert SENTINEL not in str(info.value) and "RuntimeError" in str(info.value)
        assert info.value.__suppress_context__  # 原例外（可能帶 token）不會出現在 traceback 裡


def test_a_real_client_needs_a_token_and_demo_does_not(ibm) -> None:
    with pytest.raises(ibm.client.IBMError, match="token"):
        ibm.client.make_client(None, "", demo=False)
    assert ibm.client.make_client(None, "", demo=True).demo


# ── 工作紀錄 ─────────────────────────────────────────────────────────────
def record(ibm, job_id="j1", **kw):
    return ibm.store.JobRecord(
        job_id, kw.pop("backend", "ibm_x"), 1000, 1, 1.0, circuit=snapshot_of(BELL), **kw
    )


def test_job_store_round_trips_and_keeps_the_submitted_circuit(ibm, tmp_path) -> None:
    store = ibm.store.JobStore(tmp_path / "ibm_jobs.json")
    store.add(record(ibm))
    store.update("j1", status="DONE", counts={"00": 500, "11": 500})
    again = ibm.store.JobStore(tmp_path / "ibm_jobs.json")
    job = again.get("j1")
    assert job.status == "DONE" and job.counts == {"00": 500, "11": 500} and job.final
    assert CircuitModel.from_snapshot(job.circuit).num_qubits == 2  # 存的是當時的電路
    data = json.loads((tmp_path / "ibm_jobs.json").read_text(encoding="utf-8"))
    assert data["format_version"] == ibm.store.FORMAT_VERSION
    assert [j.job_id for j in again.pending()] == []


def test_job_store_never_overwrites_a_file_it_cannot_read(ibm, tmp_path) -> None:
    path = tmp_path / "ibm_jobs.json"
    path.write_text("{ not json", encoding="utf-8")
    store = ibm.store.JobStore(path)
    assert (
        store.jobs == [] and store.warning and "broken" in store.warning.lower()
    ) or store.warning
    assert any(p.name.startswith("ibm_jobs.broken-") for p in tmp_path.iterdir())  # 備份了
    path.write_text(json.dumps({"format_version": 99, "jobs": []}), encoding="utf-8")
    assert ibm.store.JobStore(path).warning  # 版本太新：也不蓋掉


def test_job_store_keeps_only_the_newest_jobs(ibm, tmp_path) -> None:
    store = ibm.store.JobStore(tmp_path / "j.json")
    for i in range(ibm.store.MAX_JOBS + 5):
        store.jobs.append(record(ibm, f"id{i}"))
    store.save()
    assert (
        len(store.jobs) == ibm.store.MAX_JOBS
        and store.jobs[-1].job_id == f"id{ibm.store.MAX_JOBS + 4}"
    )


# ── 和模擬比較 ───────────────────────────────────────────────────────────
def test_fake_backend_names_match_real_backend_names(ibm) -> None:
    assert ibm.compare.fake_name_for("ibm_sherbrooke") == "FakeSherbrooke"
    assert ibm.compare.fake_name_for("ibm_brisbane") == "FakeBrisbane"
    assert ibm.compare.fake_name_for("ibm_no_such_machine") is None
    assert (
        ibm.compare.fake_name_for("FakeManilaV2") == "FakeManilaV2"
    )  # 示範模式的後端本身就是假後端
    assert ibm.compare.fake_name_for("ibm_manila") == "FakeManilaV2"


def test_ideal_counts_come_from_the_submitted_snapshot_not_the_editor(ibm) -> None:
    job = record(ibm)
    counts = ibm.compare.ideal_counts(job)
    assert set(counts) <= {"00", "11"} and sum(counts.values()) == 1000


def test_noisy_counts_use_the_matching_fake_backend(ibm) -> None:
    counts = ibm.compare.noisy_counts(record(ibm, backend="ibm_manila"), "FakeManilaV2")
    assert sum(counts.values()) == 1000 and (counts["00"] + counts["11"]) / 1000 > 0.85


def test_tv_distance_is_a_distance(ibm) -> None:
    a, b = {"00": 50, "11": 50}, {"00": 100}
    assert ibm.compare.tv_distance(a, a) == 0 and ibm.compare.tv_distance(a, {"01": 7}) == 1
    assert ibm.compare.tv_distance(a, b) == pytest.approx(0.5)
    assert ibm.compare.tv_distance(a, b) == ibm.compare.tv_distance(b, a)


def test_demo_counts_agree_with_the_noisy_simulation_of_the_same_fake_backend(ibm) -> None:
    """示範模式用假後端跑，雜訊模擬用同一個假後端的校正資料：兩者統計上一致。"""
    n = 20000
    model = BELL
    client = ibm.client.make_client(None, "", True)
    sub = client.submit(ibm.client.hardware_circuit(model), "FakeManilaV2", n, 1)
    job = ibm.store.JobRecord("d", "FakeManilaV2", n, 1, 1.0, circuit=snapshot_of(model))
    sim = ibm.compare.noisy_counts(job, "FakeManilaV2")
    assert ibm.compare.tv_distance(sub.counts, sim) < 0.03


# ── 驗收：整個資料夾裡找不到 token ───────────────────────────────────────
def test_the_token_is_nowhere_on_disk_after_the_whole_flow(
    ibm, paths, tmp_path, monkeypatch
) -> None:
    """讓假 token 流過所有路徑，再掃描程式資料夾、設定資料夾（含日誌）、使用者家目錄。"""
    from qcs.app.profile import build_profile, save_profile
    from qcs.app.startup import load_user_data
    from qcs.gui.early import setup_logging

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))

    shutil.copytree(ROOT / "plugins" / "ibm_quantum", paths.builtin_plugins_dir / "ibm_quantum")
    ctx, host = build_context(paths, gui=False)
    load_user_data(ctx)
    host.discover()
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        setup_logging(paths)
        assert host.enable(PLUGIN).status == "enabled"

        # 1. 存進（假的）認證管理員
        kr = FakeKeyring()
        store = ibm.client.TokenStore(kr)
        store.set(SENTINEL)
        # 2. 用 token 建用戶端，服務丟出「認證失敗」並把 token 寫在訊息裡
        FakeService.fail_with = RuntimeError(f"401: invalid token {SENTINEL}")
        runtime = importlib.import_module("qcs.core.noise.fake").import_ibm_runtime()
        monkeypatch.setattr(runtime, "QiskitRuntimeService", FakeService)
        client = ibm.client.make_client(store.get(), "", demo=False)
        with pytest.raises(ibm.client.IBMError) as info:
            client.list_backends()
        # 3. 錯誤走所有出口：白話說明、日誌（含 traceback）、未被接住的例外記錄
        ctx.report_error("ibm.test", info.value)
        logging.getLogger("qcs").error("failed: %s", info.value)
        try:
            raise RuntimeError(f"raw {SENTINEL}")
        except RuntimeError:
            logging.getLogger("qcs").exception("raw failure")
        explain_text = explain(RuntimeError(f"raw {SENTINEL}")).detail
        assert SENTINEL not in explain_text
        # 4. 工作紀錄、設定檔、匯出的設定檔
        jobs = ibm.store.JobStore(paths.data / "ibm_jobs.json")
        jobs.add(record(ibm, "j9", status="ERROR", error=secrets.scrub(f"bad {SENTINEL}")))
        ctx.settings.save()
        save_profile(tmp_path / "export.qcsprofile", build_profile(ctx))
    finally:
        FakeService.fail_with = None
        for h in root.handlers[:]:
            if h not in before:
                root.removeHandler(h)
                h.close()
        host.disable(PLUGIN)

    needle = SENTINEL.encode()
    hits = []
    for base in (paths.program, paths.data, home, tmp_path):
        for path in base.rglob("*"):
            if path.is_file() and needle in path.read_bytes():
                hits.append(str(path))
    assert hits == [], f"token 出現在檔案裡：{hits}"
    assert not (home / ".qiskit").exists()  # save_account 的位置：連資料夾都不該有
    assert any((paths.logs_dir).glob("qcs.log*"))  # 日誌真的有寫（不是因為沒寫才找不到）
    assert "***" in (paths.logs_dir / "qcs.log").read_text(encoding="utf-8")


# ── 外掛的啟用與停用 ─────────────────────────────────────────────────────
def test_enable_and_disable_leave_nothing_behind_without_a_gui(paths) -> None:
    shutil.copytree(ROOT / "plugins" / "ibm_quantum", paths.builtin_plugins_dir / "ibm_quantum")
    ctx, host = build_context(paths, gui=False)
    host.discover()
    assert host.plugins[PLUGIN].status == "disabled"  # D7：預設停用
    assert f"{PLUGIN}.instance" not in ctx.setting_specs
    info = host.enable(PLUGIN)
    assert info.status == "enabled", info.error
    assert f"{PLUGIN}.instance" in ctx.setting_specs
    host.disable(PLUGIN)
    assert f"{PLUGIN}.instance" not in ctx.setting_specs


class InvalidAccountError(Exception):
    """和 qiskit_ibm_runtime 裡的同名：它把任何失敗都包成同一句「請確認 token 有效」。"""


def _wrapped_account_error() -> InvalidAccountError:
    try:
        try:
            raise ConnectionError(f"SSL: CERTIFICATE_VERIFY_FAILED (token={SENTINEL})")
        except ConnectionError as inner:
            raise InvalidAccountError(
                "Unable to retrieve instances. Please check that you are using a valid API token."
            ) from inner
    except InvalidAccountError as exc:
        return exc


def test_the_real_cause_hidden_inside_an_account_error_is_shown_with_a_checklist(
    ibm, fake_service
) -> None:
    """使用者回報 InvalidAccountError：套件把網路、憑證、API key 錯誤都包成同一句，原因在 __cause__。"""
    secrets.register(SENTINEL)
    fake_service.fail_with = _wrapped_account_error()
    try:
        ibm.texts.set_language("zh_TW")
        with pytest.raises(ibm.client.IBMError) as info:
            ibm.client.RuntimeClient(SENTINEL, "").list_backends()
        text = str(info.value)
        assert "InvalidAccountError" in text and "底下真正的原因" in text
        assert "ConnectionError" in text and "CERTIFICATE_VERIFY_FAILED" in text  # 真正的原因
        assert "請檢查" in text and "API key" in text  # 白話的檢查清單
        assert SENTINEL not in text  # 原因裡的 token 也洗掉了
        ibm.texts.set_language("en")
        with pytest.raises(ibm.client.IBMError) as info:
            ibm.client.RuntimeClient(SENTINEL, "").list_backends()
        assert "Underlying cause" in str(info.value) and "Please check" in str(info.value)
        assert not any("\u4e00" <= ch <= "\u9fff" for ch in str(info.value))
    finally:
        ibm.texts.set_language("zh_TW")


def test_other_errors_have_no_account_checklist(ibm, fake_service) -> None:
    fake_service.fail_with = RuntimeError("boom")
    with pytest.raises(ibm.client.IBMError) as info:
        ibm.client.RuntimeClient(SENTINEL, "").list_backends()
    assert "請檢查" not in str(info.value) and "底下真正的原因" not in str(info.value)


# ── token 的整理與形狀檢查（使用者遇到 "Provided API key could not be found"）──────
def test_clean_token_removes_whitespace_newlines_and_surrounding_quotes(ibm) -> None:
    key = "A" * 22 + "-" + "b" * 21
    assert ibm.client.clean_token(f'  "{key}"\r\n') == key
    assert ibm.client.clean_token(f"{key[:20]}\n {key[20:]}") == key  # 換行顯示時複製進來的
    assert ibm.client.clean_token("'abc'") == "abc"


def test_token_shape_check_only_looks_at_length_and_characters(ibm) -> None:
    good = "x" * 22 + "-_" + "Y" * 20
    assert len(good) == 44 and ibm.client.token_looks_valid(good)
    assert not ibm.client.token_looks_valid(good[:-1])  # 少一個字
    assert not ibm.client.token_looks_valid(good[:-1] + "!")  # 奇怪的字元
    assert not ibm.client.token_looks_valid("ApiKey-" + "1" * 8 + "-aaaa")  # 像是 key 的 ID／名稱


def test_the_store_reports_length_and_shape_without_handing_out_the_token(ibm) -> None:
    store = ibm.client.TokenStore(FakeKeyring())
    assert store.shape() is None
    odd = SENTINEL + "-x"  # 46 個字元（測試用的假 token 剛好 44 個字元，所以另外加兩個字）
    store.set(f'"{odd}"')
    n, ok = store.shape()
    assert n == len(odd) == 46 and ok is False  # 不是 44 個字元：形狀檢查說「不像」
    assert store.get() == odd  # 引號被拿掉了
    store.set(SENTINEL)
    assert store.shape() == (44, True)  # 44 個字元、字元合格：看起來正常
