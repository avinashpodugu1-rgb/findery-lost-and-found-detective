"""Findery command-line entry point. Run with python -m findery."""

import argparse
import getpass
import os
import re
import tempfile
import threading
import webbrowser
from pathlib import Path

from . import demo
from .hosting import HostedWorkspaces
from .http_api import CampusServer
from .store import Problem, Store
from .workflow import Workflow


def background_agent(workflow, halt):
    while not halt.is_set():
        workflow.wake.wait(0.7)
        workflow.wake.clear()
        try:
            while not halt.is_set() and workflow.process_job():
                pass
        except Exception as error:
            print(f"Matching paused after {type(error).__name__}. Queued work will retry.", flush=True)
            halt.wait(2)


def parse_options():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="enable isolated, fictional demo roles")
    parser.add_argument("--cloud-demo", action="store_true", help="serve browser-isolated hosted demos")
    parser.add_argument("--models", type=Path, help="directory with the pinned optional inference models")
    parser.add_argument("--open", action="store_true", help="open the browser when the app is ready")
    parser.add_argument("--port", type=int, default=8765, help="local HTTP port (default 8765)")
    parser.add_argument("--data", type=Path, help="SQLite database path")
    parser.add_argument("--create-staff", metavar="USERNAME", help="provision a desk account and exit")
    return parser, parser.parse_args()


def load_encoders(model_path):
    if not model_path:
        return None
    from .encoders import Encoders

    return Encoders(Path(model_path))


def serve_hosted(options, encoders, parser):
    if options.data or options.open or options.demo or options.create_staff:
        parser.error("--cloud-demo is a standalone deployment mode.")
    host = os.environ.get("FINDERY_PUBLIC_HOST") or os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.(?:run\.app|onrender\.com)", host):
        parser.error("Set FINDERY_PUBLIC_HOST to the Cloud Run or Render hostname.")
    with tempfile.TemporaryDirectory(prefix="findery-cloud-") as directory:
        workspaces = HostedWorkspaces(Path(directory), encoders=encoders)
        port = int(os.environ.get("PORT", "8080"))
        with CampusServer(port, None, True, public_host=host, workspaces=workspaces) as server:
            print("Findery hosted demo is ready.", flush=True)
            server.serve_forever()


def provision_desk(workflow, username, parser):
    person = input("Display name: ").strip()
    password = getpass.getpass("Password (12+ characters): ")
    if password != getpass.getpass("Repeat password: "):
        parser.error("The passwords did not match.")
    workflow.account({"name": person, "username": username, "password": password}, role="staff")
    print(f"Desk account {username} created.")


def serve_local(options, encoders, parser):
    if options.demo and options.create_staff:
        parser.error("Use --create-staff with a regular database.")
    if not 0 <= options.port <= 65535:
        parser.error("--port must be between 0 and 65535.")
    filename = "demo.sqlite3" if options.demo else "findery.sqlite3"
    database = options.data or Path.cwd() / "data" / filename
    store = Store(database)
    store.set_mode("demo" if options.demo else "standard")
    workflow = Workflow(store, encoders)
    if options.create_staff:
        provision_desk(workflow, options.create_staff, parser)
        return
    if options.demo:
        demo.seed(workflow)
    workflow.queue_unindexed()
    with CampusServer(options.port, workflow, options.demo) as server:
        halt = threading.Event()
        worker = threading.Thread(target=background_agent, args=(workflow, halt), daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Findery is ready at {url} ({'demo' if options.demo else 'standard'} mode)", flush=True)
        if options.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nFindery stopped.")
        finally:
            halt.set()
            workflow.wake.set()
            worker.join(timeout=6)


def main():
    parser, options = parse_options()
    try:
        encoders = load_encoders(options.models or os.environ.get("FINDERY_MODELS"))
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"Could not load Findery model profile: {error}\n")

    try:
        if options.cloud_demo:
            serve_hosted(options, encoders, parser)
        else:
            serve_local(options, encoders, parser)
    except (OSError, Problem, ValueError) as error:
        parser.exit(1, f"Findery could not start: {error}\n")


if __name__ == "__main__":
    main()
