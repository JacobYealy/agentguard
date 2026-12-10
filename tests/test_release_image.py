import argparse

import pytest

from lab import kind_lab

DIGEST = "sha256:" + "a" * 64
IMAGE = f"ghcr.io/jacobyealy/agentguard@{DIGEST}"


@pytest.mark.parametrize("value", [IMAGE, f"127.0.0.1:5000/agentguard@{DIGEST}"])
def test_registry_image_requires_and_accepts_digest(value):
    assert kind_lab.digest_reference(value) == value


@pytest.mark.parametrize("value", ["agentguard:latest", "ghcr.io/test/app:v1", "ghcr.io/test/app@sha256:123"])
def test_moving_or_incomplete_reference_is_rejected(value):
    with pytest.raises(argparse.ArgumentTypeError):
        kind_lab.digest_reference(value)


def test_kind_pulls_digest_and_loads_the_same_image_without_building(monkeypatch):
    calls = []

    def run(*args, capture=False):
        calls.append(args)
        if capture:
            return "sha256:config-id"

    monkeypatch.setattr(kind_lab, "run", run)
    kind_lab.stage_image(IMAGE)

    assert calls[0] == ("docker", "pull", IMAGE)
    assert calls[1] == ("docker", "image", "tag", IMAGE, kind_lab.APP_IMAGE)
    assert calls[-1] == ("kind", "load", "docker-image", kind_lab.APP_IMAGE, "--name", kind_lab.NAME)
    assert not any(call[:2] == ("docker", "build") for call in calls)


def test_kind_refuses_to_load_a_mismatched_alias(monkeypatch):
    calls = []

    def run(*args, capture=False):
        calls.append(args)
        if capture:
            return "matching-registry-image" if args[-1] == IMAGE else "different-image"

    monkeypatch.setattr(kind_lab, "run", run)
    with pytest.raises(RuntimeError, match="local alias"):
        kind_lab.stage_image(IMAGE)
    assert all(call[0] != "kind" for call in calls)


def test_kind_defaults_to_building_locally(monkeypatch):
    calls = []
    monkeypatch.setattr(kind_lab, "run", lambda *args: calls.append(args))
    kind_lab.stage_image(None)
    assert calls[0] == ("docker", "build", "--provenance=false", "-t", kind_lab.APP_IMAGE, ".")
    assert calls[1][0:3] == ("kind", "load", "docker-image")
