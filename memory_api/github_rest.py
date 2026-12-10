"""GitHub REST response adapter for review-only EARO repository intake.

Authentication and HTTP transport remain caller-owned. The adapter consumes an
injected JSON request callable, validates GitHub response shapes, and implements
the ``GitHubRepositoryFetcher`` protocol without touching SQLite.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol
from urllib.parse import quote

from .github_intake import GitHubDocument, GitHubRevision, normalize_document_path

DEFAULT_MAX_DOCUMENT_BYTES = 256 * 1024
SHA_PATTERN = re.compile(r"^[0-9a-fA-F]{40,64}$")


class GitHubRestError(ValueError):
    """Raised when a GitHub REST response cannot satisfy the intake contract."""


@dataclass(frozen=True)
class GitHubJsonResponse:
    status_code: int
    data: Any
    headers: Mapping[str, str] = field(default_factory=dict)


class GitHubJsonRequest(Protocol):
    def __call__(self, path: str, query: Mapping[str, str]) -> GitHubJsonResponse: ...


class GitHubRestFetcher:
    """Adapt injected GitHub REST JSON responses to repository intake records."""

    def __init__(
        self,
        request_json: GitHubJsonRequest,
        max_document_bytes: int = DEFAULT_MAX_DOCUMENT_BYTES,
    ) -> None:
        if max_document_bytes <= 0:
            raise ValueError("max_document_bytes must be positive")
        self.request_json = request_json
        self.max_document_bytes = max_document_bytes

    def resolve_revision(self, owner: str, repository: str, revision: str) -> GitHubRevision:
        endpoint = f"/repos/{path_part(owner)}/{path_part(repository)}/commits/{path_part(revision)}"
        response = self.request(endpoint, {})
        require_success(response, "commit")
        return parse_revision(response.data)

    def fetch_document(
        self,
        owner: str,
        repository: str,
        commit_sha: str,
        path: str,
    ) -> GitHubDocument | None:
        require_sha(commit_sha, "commit SHA")
        normalized = normalize_document_path(path)
        if not normalized:
            raise GitHubRestError("invalid selected document path")
        endpoint = f"/repos/{path_part(owner)}/{path_part(repository)}/contents/{content_path(normalized)}"
        response = self.request(endpoint, {"ref": commit_sha})
        if response.status_code == 404:
            return None
        require_success(response, "content")
        return parse_document(response.data, normalized, commit_sha, self.max_document_bytes)

    def request(self, path: str, query: Mapping[str, str]) -> GitHubJsonResponse:
        try:
            response = self.request_json(path, query)
        except GitHubRestError:
            raise
        except Exception as exc:
            raise GitHubRestError(f"GitHub JSON request failed: {exc}") from exc
        if not isinstance(response, GitHubJsonResponse):
            raise GitHubRestError("GitHub JSON request returned an invalid response object")
        if type(response.status_code) is not int:
            raise GitHubRestError("GitHub JSON response status must be an integer")
        if not isinstance(response.headers, Mapping):
            raise GitHubRestError("GitHub JSON response headers must be a mapping")
        return response


def parse_revision(data: Any) -> GitHubRevision:
    payload = require_mapping(data, "commit response")
    commit_sha = require_sha(payload.get("sha"), "commit response SHA")
    return GitHubRevision(commit_sha, optional_string(payload, "html_url"))


def parse_document(
    data: Any,
    selected_path: str,
    commit_sha: str,
    max_document_bytes: int,
) -> GitHubDocument:
    payload = require_mapping(data, "content response")
    if payload.get("type") != "file":
        raise GitHubRestError("GitHub content response is not a file")
    response_path = payload.get("path")
    if not isinstance(response_path, str) or normalize_document_path(response_path) != selected_path:
        raise GitHubRestError("GitHub content response path does not match the selected document")
    blob_sha = require_sha(payload.get("sha"), "content response blob SHA")
    declared_size = validate_declared_size(payload.get("size"), max_document_bytes)
    content = decode_content(payload, declared_size, max_document_bytes)
    return GitHubDocument(selected_path, content, blob_sha, commit_sha, optional_string(payload, "html_url"))


def decode_content(payload: Mapping[str, Any], declared_size: int, max_document_bytes: int) -> str:
    if payload.get("encoding") != "base64":
        raise GitHubRestError("GitHub content response must use base64 encoding")
    encoded = payload.get("content")
    if not isinstance(encoded, str):
        raise GitHubRestError("GitHub content response is missing base64 content")
    compact = "".join(encoded.split())
    try:
        raw = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise GitHubRestError("GitHub content response contains invalid base64") from exc
    if len(raw) > max_document_bytes:
        raise GitHubRestError(f"GitHub document exceeds {max_document_bytes} byte limit")
    if len(raw) != declared_size:
        raise GitHubRestError("GitHub content size metadata does not match decoded content")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GitHubRestError("GitHub document is not valid UTF-8 text") from exc


def validate_declared_size(size: Any, max_document_bytes: int) -> int:
    if type(size) is not int or size < 0:
        raise GitHubRestError("GitHub content response has invalid size metadata")
    if size > max_document_bytes:
        raise GitHubRestError(f"GitHub document exceeds {max_document_bytes} byte limit")
    return size


def require_success(response: GitHubJsonResponse, context: str) -> None:
    if 200 <= response.status_code < 300:
        return
    if is_rate_limited(response):
        raise GitHubRestError(f"GitHub {context} request was rate limited")
    message = response_message(response.data)
    suffix = f": {message}" if message else ""
    raise GitHubRestError(f"GitHub {context} request failed with status {response.status_code}{suffix}")


def is_rate_limited(response: GitHubJsonResponse) -> bool:
    if response.status_code == 429:
        return True
    headers = {str(key).lower(): str(value) for key, value in response.headers.items()}
    message = response_message(response.data).lower()
    return response.status_code == 403 and (headers.get("x-ratelimit-remaining") == "0" or "rate limit" in message)


def response_message(data: Any) -> str:
    if isinstance(data, Mapping) and isinstance(data.get("message"), str):
        return data["message"].strip()[:200]
    return ""


def require_mapping(data: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise GitHubRestError(f"GitHub {label} must be a JSON object")
    return data


def require_sha(value: Any, label: str) -> str:
    if not isinstance(value, str) or not SHA_PATTERN.fullmatch(value):
        raise GitHubRestError(f"GitHub {label} is invalid")
    return value.lower()


def optional_string(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key, "")
    if not isinstance(value, str):
        raise GitHubRestError(f"GitHub response field {key} must be a string")
    return value


def path_part(value: str) -> str:
    return quote(value, safe="")


def content_path(path: str) -> str:
    return "/".join(path_part(part) for part in path.split("/"))
