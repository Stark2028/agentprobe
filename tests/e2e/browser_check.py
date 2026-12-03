import argparse
import json
import os
import socket
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright

from agentprobe.store import Store

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def service(command, name, env, cwd=ROOT):
    logs = ROOT / ".agentprobe" / "browser-check"
    logs.mkdir(parents=True, exist_ok=True)
    with (logs / f"{name}.log").open("wb") as log:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(url):
    deadline = monotonic() + 35
    while monotonic() < deadline:
        try:
            response = httpx.get(url, timeout=2, trust_env=False)
            if response.is_success:
                return
        except httpx.HTTPError:
            pass
        sleep(0.25)
    raise RuntimeError(f"Service did not become ready: {url}")


def verify(frontend_url, screenshots):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        page.goto(frontend_url)
        expect(page.get_by_text("API connected")).to_be_visible()
        expect(page.get_by_role("heading", name="Overview")).to_be_visible()
        if screenshots:
            screenshots.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=screenshots / "overview.png")
        page.get_by_role("link", name="Agent registry").click()
        page.get_by_role("button", name="Register agent").click()
        expect(page.get_by_role("row", name="Local variant local-variant 1.0.0 Synthetic fixture")).to_be_visible()

        page.get_by_role("link", name="Dataset studio").click()
        page.get_by_role("button", name="Save dataset version").click()
        expect(page.get_by_text("My quotation suite").first).to_be_visible()
        page.get_by_role("button", name="Validate assertions").click()
        expect(page.locator("pre").last).to_contain_text("no_duplicate_effects")

        page.get_by_role("link", name="Evaluation runs").click()
        page.get_by_label("Agent", exact=True).select_option("local-variant")
        page.get_by_label("Dataset", exact=True).select_option("my-suite")
        page.get_by_role("button", name="Start evaluation").click()
        expect(page.get_by_text("1 of 1 executions resolved")).to_be_visible(timeout=10000)
        page.get_by_role("button", name="Inspect").first.click()
        expect(page.get_by_role("heading", name="Execution timeline")).to_be_visible()
        expect(page.get_by_role("heading", name="Assertion results")).to_be_visible()

        page.get_by_role("link", name="Chaos Studio").click()
        page.get_by_role("button", name="Run guided demo").click()
        expect(page.get_by_role("button", name="Compare results")).to_be_enabled(timeout=12000)
        page.get_by_role("button", name="Compare results").click()
        expect(page.get_by_role("heading", name="Comparison report")).to_be_visible()
        expect(page.get_by_text("Candidate exceeds the configured critical failure limit.")).to_be_visible()
        with page.expect_download() as exported:
            page.get_by_role("button", name="Export").click()
        assert exported.value.suggested_filename == "agentprobe-comparison.json"
        page.get_by_role("button", name="crm-lost-response").click()
        page.get_by_role("button", name="Investigate").click()
        expect(page.get_by_role("heading", name="Failure investigation")).to_be_visible()
        expect(page.get_by_text("Verify provider state after an ambiguous write", exact=False)).to_be_visible()
        if screenshots:
            page.screenshot(path=screenshots / "failed-trace.png", full_page=True)

        page.get_by_role("link", name="Failure memory").click()
        expect(page.get_by_role("button", name="CRM response lost after commit")).to_be_visible()
        page.get_by_role("link", name="Knowledge graph").click()
        expect(page.get_by_text("Observed relationships")).to_be_visible()
        page.get_by_role("link", name="Benchmark lab").click()
        expect(page.get_by_role("heading", name="Fixture results")).to_be_visible()
        if screenshots:
            page.get_by_role("link", name="Overview").click()
            expect(page.get_by_role("button", name="All runs")).to_be_visible()
            expect(page.get_by_text("Blind retry fixture", exact=True)).to_be_visible()
            page.screenshot(path=screenshots / "overview.png")

        mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        mobile.goto(frontend_url)
        expect(mobile.get_by_role("heading", name="Overview")).to_be_visible()
        assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth")
        mobile.get_by_role("button", name="Switch theme").click()
        expect(mobile.locator(".shell")).to_have_class("shell light")
        if screenshots:
            mobile.get_by_role("button", name="Switch theme").click()
            mobile.screenshot(path=screenshots / "mobile.png", full_page=True)
        browser.close()


def verify_cli(backend_url, env):
    command = [sys.executable, "-m", "agentprobe.cli", "--json"]
    cli_env = {**env, "AGENTPROBE_API_URL": backend_url, "AGENTPROBE_SESSION": uuid4().hex + uuid4().hex[:16]}

    def run(args, expected_code):
        result = subprocess.run(command + args, env=cli_env, cwd=ROOT, check=False, capture_output=True,
                                text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        assert result.returncode == expected_code, result.stderr
        return json.loads(result.stdout)

    baseline = run(["run", "--dataset", "quotation-demo", "--agent", "reliable"], 0)
    candidate = run(["run", "--dataset", "quotation-demo", "--agent", "blind-retry"], 1)
    comparison = run(["compare", "--baseline", baseline["id"], "--candidate", candidate["id"]], 1)
    assert not comparison["quality_gate"]["passed"]
    assert run(["export", "--run-id", candidate["id"]], 0)["id"] == candidate["id"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    database = ROOT / ".agentprobe" / "browser-check" / (uuid4().hex + ".db")
    db = Store(f"sqlite:///{database.as_posix()}")
    db.initialize()
    db.seed()
    db.engine.dispose()
    backend_port, frontend_port = free_port(), free_port()
    backend_url = f"http://127.0.0.1:{backend_port}"
    frontend_url = f"http://127.0.0.1:{frontend_port}"
    env = {
        **os.environ, "AGENTPROBE_DATABASE_URL": str(db.engine.url),
        "AGENTPROBE_BACKEND_URL": backend_url, "AGENTPROBE_ORIGINS": frontend_url,
    }
    env.pop("AGENTPROBE_API_TOKEN", None)
    env.pop("AGENTPROBE_HOSTED", None)
    env.pop("AGENTPROBE_EMBEDDED_WORKER", None)
    with ExitStack() as stack:
        stack.enter_context(service([sys.executable, "-m", "uvicorn", "agentprobe.main:app",
                                     "--host", "127.0.0.1", "--port", str(backend_port),
                                     "--no-proxy-headers"], "api", env))
        wait_for(backend_url + "/ready")
        stack.enter_context(service([sys.executable, "-m", "agentprobe.worker"], "worker", env))
        next_bin = ROOT / "frontend" / "node_modules" / "next" / "dist" / "bin" / "next"
        stack.enter_context(service(["node", str(next_bin), "dev", "--hostname", "127.0.0.1",
                                     "--port", str(frontend_port)], "frontend", env, ROOT / "frontend"))
        wait_for(frontend_url)
        verify(frontend_url, args.screenshots)
        verify_cli(backend_url, env)
    print("Browser workflow passed at desktop and mobile widths. CLI run, compare and export passed.")


if __name__ == "__main__":
    main()
