"""部署 workflow 的安全條件。repo 是公開的：任何人都能開 PR、看 Actions log。

- PR（含 fork）只跑測試，拿不到 secrets，也不能推 image
- 推 image 需要 packages: write，只在 push 到 main 或推版號 tag 時給
- 第三方 action 一律釘 commit SHA：tag 被改寫就能換掉 VPS 會拉的 image
- 部署要手動打開（DEPLOY_ENABLED），SSH 一律驗證主機金鑰
"""

import re
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "deploy-vps.yml"
SHA_PIN = re.compile(r"^[\w.-]+/[\w.-]+(/[\w./-]+)?@[0-9a-f]{40}$")


@pytest.fixture(scope="module")
def wf() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def raw() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _on(wf: dict) -> dict:
    # PyYAML 把 on 當成布林 True
    return wf.get("on", wf.get(True))


def test_triggers_are_push_to_main_version_tags_and_pull_request(wf):
    on = _on(wf)
    assert on["push"]["branches"] == ["main"]
    assert on["push"]["tags"] == ["v[0-9]+.[0-9]+.[0-9]+"]
    assert "pull_request" in on


def test_never_uses_pull_request_target(raw):
    # pull_request_target 會在 fork 的 PR 上拿到 secrets 與寫入權限
    assert "pull_request_target" not in raw


def test_default_token_is_read_only(wf):
    assert wf["permissions"] == {"contents": "read"}


def test_every_action_is_pinned_to_a_commit_sha(wf):
    uses = [
        step["uses"]
        for job in wf["jobs"].values()
        for step in job.get("steps", [])
        if "uses" in step
    ]
    assert uses
    assert [u for u in uses if not SHA_PIN.match(u)] == []


def test_checkout_does_not_keep_the_token_on_disk(wf):
    # 預設會把 GITHUB_TOKEN 寫進 .git/config，之後任何步驟（含被汙染的依賴）都讀得到
    checkouts = [
        step
        for job in wf["jobs"].values()
        for step in job.get("steps", [])
        if step.get("uses", "").startswith("actions/checkout@")
    ]
    assert checkouts
    assert all(step.get("with", {}).get("persist-credentials") is False for step in checkouts)


def test_test_job_runs_backend_and_frontend_tests(wf):
    runs = " ".join(step.get("run", "") for step in wf["jobs"]["test"]["steps"])
    assert "pytest" in runs
    assert "yarn test" in runs
    assert "yarn build" in runs


def test_publish_only_on_push_after_tests(wf):
    job = wf["jobs"]["publish"]
    assert job["needs"] == "test"
    assert job["if"] == "github.event_name == 'push'"
    assert job["permissions"] == {"contents": "read", "packages": "write"}


def test_publish_builds_both_images_without_personal_values_in_repo(wf, raw):
    # 公開 repo 不寫死個人網域與帳號：image 路徑用 repo owner，網址用 repo 的 Variables（fork 各自設定）
    publish = yaml.safe_dump(wf["jobs"]["publish"], width=1000)
    assert "ghcr.io/${{ github.repository_owner }}/renthouse-backend" in publish
    assert "ghcr.io/${{ github.repository_owner }}/renthouse-frontend" in publish
    assert "VITE_API_URL=${{ vars.PUBLIC_URL }}" in publish
    # 不寫死任何網域與 GHCR 帳號（註解裡的範例只能用 example.com）
    assert set(re.findall(r"https://([A-Za-z0-9.-]+)", raw)) <= {"example.com"}
    assert re.findall(r"ghcr\.io/(?!\$\{\{)", raw) == []


def test_publish_fails_fast_when_public_url_is_missing(wf):
    steps = wf["jobs"]["publish"]["steps"]
    guard = next(i for i, s in enumerate(steps) if "PUBLIC_URL" in s.get("env", {}))
    first_build = next(i for i, s in enumerate(steps) if "build-push-action" in s.get("uses", ""))
    assert guard < first_build
    assert "exit 1" in steps[guard]["run"]


def test_image_tags_never_include_latest(wf):
    # VPS 一律釘版號。metadata-action 預設 flavor latest=auto，推版號 tag 時會多推一個 latest，要明確關掉
    metas = [s for s in wf["jobs"]["publish"]["steps"] if "metadata-action" in s.get("uses", "")]
    assert len(metas) == 2
    for step in metas:
        assert "latest" not in step["with"]["tags"]
        assert step["with"].get("flavor", "").strip() == "latest=false"


def test_deploy_is_opt_in_and_has_no_token_permissions(wf):
    job = wf["jobs"]["deploy"]
    assert job["needs"] == "publish"
    assert job["if"] == "vars.DEPLOY_ENABLED == 'true'"
    assert job["permissions"] == {}


def test_deploy_reads_credentials_from_secrets_and_checks_host_key(wf):
    step = wf["jobs"]["deploy"]["steps"][0]
    env = step["env"]
    assert env["SSH_KEY"] == "${{ secrets.DEPLOY_SSH_KEY }}"
    assert env["KNOWN_HOSTS"] == "${{ secrets.DEPLOY_KNOWN_HOSTS }}"
    assert env["HOST"] == "${{ secrets.DEPLOY_HOST }}"
    assert "StrictHostKeyChecking=yes" in step["run"]
    # 密鑰只經環境變數，不直接展開在指令裡（展開在 run 裡會進到 shell 指令與錯誤訊息）
    assert "secrets." not in step["run"]
