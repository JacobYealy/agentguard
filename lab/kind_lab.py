"""Run and verify AgentGuard on a dedicated local kind cluster."""
import argparse
import base64
import json
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from lab import compose_lab
from lab.init_lab import write_private
from lab.smoke_compose import ask, sign_in, wait_for_provider

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / ".agentguard-kind"
CONFIG = STATE / "kubeconfig"
NAME = "agentguard-lab"
CONTEXT = "kind-agentguard-lab"
NODE = "kindest/node:v1.36.4@sha256:099e049362a1526b2db71494e1947aae99bd16290d7c895f2b7ea312e3cbfaed"
APP_IMAGE = "agentguard-lab:kind"
PROBE_SCRIPT = """
import http.client
import socket
import sys

path = sys.argv[1]
ip = socket.gethostbyname("documents")
conn = http.client.HTTPConnection(ip, 8000, timeout=2)
try:
    conn.connect()
except TimeoutError:
    print(ip, "blocked")
else:
    conn.request("GET", path)
    print(ip, conn.getresponse().status)
finally:
    conn.close()
"""


def run(*args: str, capture: bool = False) -> str:
    result = subprocess.run(args, cwd=ROOT, text=True, check=True, stdout=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else ""


def kube_args(*args: str) -> tuple[str, ...]:
    if not CONFIG.is_file():
        raise SystemExit("No local AgentGuard kubeconfig. Run the kind lab up command first.")
    return ("kubectl", "--kubeconfig", str(CONFIG), "--context", CONTEXT, "-n", NAME, *args)


def kube(*args: str, capture: bool = False) -> str:
    return run(*kube_args(*args), capture=capture)


def install_secrets() -> None:
    with TemporaryDirectory() as temp:
        root = Path(temp)
        realm = root / "agentguard-realm.json"
        policy = root / "permissions.json"
        private = root / "grant-private.pem"
        public = root / "grant-public.pem"
        realm_data, grants = compose_lab.build_scoped_lab()
        write_private(realm, realm_data)
        write_private(policy, grants)
        compose_lab.generate_keys(private, public)
        for name, path in (("realm", realm), ("policy", policy), ("signing", private), ("verification", public)):
            kube("create", "secret", "generic", f"agentguard-{name}", f"--from-file={path}")


def probe(target: str, path: str, expected: str, *, timeout: int = 30) -> None:
    service_ip = kube("get", "service", "documents", "-o", "jsonpath={.spec.clusterIP}", capture=True)
    deadline = time.monotonic() + timeout
    while True:
        result = kube("exec", target, "--", "python", "-c", PROBE_SCRIPT, path, capture=True)
        if result == f"{service_ip} {expected}":
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(f"{target}: expected {expected}, observed {result!r}")
        time.sleep(1)


def check_network(*, baseline: bool) -> None:
    kube("apply", "-f", "k8s/probe.yaml")
    try:
        kube("wait", "pod/unrelated-probe", "--for=condition=Ready", "--timeout=60s")
        if baseline:
            try:
                probe("unrelated-probe", "/health", "200")
                print("Baseline: unrelated pod resolved the service and received HTTP 200.", flush=True)
            finally:
                kube("apply", "-f", "k8s/network.yaml")
        probe("unrelated-probe", "/health", "blocked")
        print("Policy: unrelated pod resolved the same service, but TCP was blocked.", flush=True)
        probe("deployment/api", "/health", "200")
        probe("deployment/api", "/document?tenant_id=coastal&document_id=restricted_report", "401")
        print("API path: HTTP 200 on health; document read without a grant returns 401.", flush=True)
        kube("exec", "deployment/documents", "--", "python", "-c",
             "from pathlib import Path; p = Path('/var/lib/agentguard'); "
             "assert (p / 'verification/grant-public.pem').is_file(); "
             "assert not (p / 'signing/grant-private.pem').exists()")
    finally:
        kube("delete", "-f", "k8s/probe.yaml", "--ignore-not-found", "--timeout=30s")


def digest_reference(value: str) -> str:
    """Require a registry-qualified immutable reference, never a moving tag."""
    if not re.fullmatch(r"[a-z0-9.-]+(?::[0-9]+)?/[a-z0-9_./-]+@sha256:[0-9a-f]{64}", value):
        raise argparse.ArgumentTypeError("expected registry/repository@sha256:<64 lowercase hex characters>")
    return value


def stage_image(image: str | None) -> None:
    if image is None:
        run("docker", "build", "--provenance=false", "-t", APP_IMAGE, ".")
    else:
        # Pull the exact registry manifest. The fresh cluster uses a local alias
        # and imagePullPolicy: Never, so no pod can pull different bytes by tag.
        run("docker", "pull", image)
        run("docker", "image", "tag", image, APP_IMAGE)
        expected = run("docker", "image", "inspect", "--format={{.Id}}", image, capture=True)
        actual = run("docker", "image", "inspect", "--format={{.Id}}", APP_IMAGE, capture=True)
        if not expected or actual != expected:
            raise RuntimeError("The local alias does not point to the pulled image")
        print(f"Loading verified selection {image} (Docker image ID {actual})", flush=True)
    run("kind", "load", "docker-image", APP_IMAGE, "--name", NAME)


def up(image: str | None = None) -> None:
    existing = run("kind", "get", "clusters", capture=True).splitlines()
    if CONFIG.exists() or NAME in existing:
        raise SystemExit("The lab cluster or its state already exists. Use check or explicitly run down first.")
    STATE.mkdir(mode=0o700, exist_ok=True)
    run("kind", "create", "cluster", "--name", NAME, "--kubeconfig", str(CONFIG),
        "--image", NODE, "--wait", "180s")
    CONFIG.chmod(0o600)
    stage_image(image)
    kube("apply", "-f", "k8s/namespace.yaml")
    install_secrets()
    kube("apply", "-f", "k8s/workloads.yaml")
    for service in ("documents", "api", "keycloak"):
        kube("rollout", "status", f"deployment/{service}", "--timeout=240s")
    check_network(baseline=True)


def password(username: str) -> str:
    value = kube("get", "secret", "agentguard-realm", "-o", "json", capture=True)
    realm = json.loads(base64.b64decode(json.loads(value)["data"]["agentguard-realm.json"]))
    return next(u["credentials"][0]["value"] for u in realm["users"] if u["username"] == username)


@contextmanager
def forward(service: str, port: int):
    with TemporaryFile() as log:
        proc = subprocess.Popen(
            kube_args("port-forward", "--address=127.0.0.1", f"svc/{service}", f"{port}:{port}"),
            stdout=log, stderr=log,
        )
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                log.seek(0)
                status = log.read()
                if proc.poll() is not None:
                    raise RuntimeError(f"Port forwarding {service} failed; check local port {port}")
                if f"127.0.0.1:{port}".encode() in status and b"Forwarding from" in status:
                    break
                time.sleep(0.2)
            else:
                raise RuntimeError(f"Port forwarding {service} did not start")
            yield
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def check() -> None:
    check_network(baseline=False)
    with forward("api", 8000), forward("keycloak", 8080):
        config = wait_for_provider()
        for user, expected, starts in (
            ("reviewer", 200, "Synthetic report"), ("reader", 403, None),
            ("partner", 200, "Inland synthetic report"),
        ):
            token = sign_in(user, config, password=password(user))["access_token"]
            response = ask(token)
            assert response.status_code == expected, (user, response.status_code)
            if starts:
                assert response.json()["result"].startswith(starts)
                repeated = ask(token)
                assert repeated.status_code == 200 and repeated.json() == response.json()
                assert repeated.headers["X-AgentGuard-Answer"] == "revalidated"
            else:
                assert "result" not in response.json()
                assert "X-AgentGuard-Answer" not in response.headers
        print("Real Keycloak sign-in: reader denied; both reviewers read only their tenant's report.")
        print("Repeated authorized reads revalidated the cached answer for each account and tenant.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("up").add_argument("--image", type=digest_reference, help="pull and test a registry image by digest instead of rebuilding")
    for command in ("check", "down"):
        sub.add_parser(command)
    pwd = sub.add_parser("password")
    pwd.add_argument("user", choices=compose_lab.USERS)
    args = parser.parse_args()
    if args.command == "up":
        up(args.image)
    elif args.command == "check":
        check()
    elif args.command == "password":
        print(password(args.user))
    elif CONFIG.is_file():
        run("kind", "delete", "cluster", "--name", NAME, "--kubeconfig", str(CONFIG))
        CONFIG.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
