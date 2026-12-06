import base64
import hashlib
import json
from pathlib import Path

from logic.core import server
from logic import team_http

format_suffixes = {
    "exe": ".exe",
    "dll": ".dll",
    "shellcode": ".bin",
    "elf": ".elf",
    "so": ".so",
    "app": ".app",
}

def parse_implant_request(raw):
    # Validates implant POST JSON before forwarding to the builder router
    if isinstance(raw, dict):
        body = raw
    else:
        text = str(raw or "").strip()

        if not text:
            raise ValueError("implant_body must be a non-empty JSON object string")

        try:
            body = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"implant_body must be valid JSON: {exc}") from exc

        if not isinstance(body, dict):
            raise ValueError("implant_body must decode to a JSON object")

    req_type = str(body.get("type") or "").strip()

    if req_type != "build":
        raise ValueError('implant_body.type must be "build"')

    base = str(body.get("implant_base") or "").strip()

    if base not in ("stageless", "loader"):
        raise ValueError('implant_body.implant_base must be "stageless" or "loader"')

    config = body.get("config")

    if not isinstance(config, dict):
        raise ValueError("implant_body.config must be a JSON object")

    return body

def artifact_name(body):
    # Derives a default artifact file name from the requested format
    config = body.get("config") if isinstance(body, dict) else {}
    fmt = str((config or {}).get("format") or "").strip().lower()
    return f"implant{format_suffixes.get(fmt, '.bin')}"

def artifact_summary(raw):
    # Builds a small artifact summary without exposing the bytes
    return {
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }

def resolve_save_path(save_path):
    # Resolves and validates a destination in the MCP worker filesystem
    target = Path(str(save_path).strip()).expanduser()

    if not target.is_absolute():
        target = (Path.cwd() / target).resolve()

    if not target.parent.is_dir():
        raise ValueError(f"save_path parent directory does not exist: {target.parent}")

    return target

def save_artifact(raw, target):
    # Writes the artifact into the MCP worker filesystem and returns its path
    target.write_bytes(raw)
    return str(target)

def upload_artifact(raw, listener_tag, file_name):
    # Uploads the artifact to a file-server listener and returns its location
    tag = team_http.validate_host_tag(listener_tag)
    name = team_http.validate_file_name(file_name)
    segment = f"/api/file_server/{team_http.quote_path_segment(tag)}"
    segment = f"{segment}/files/{team_http.quote_path_segment(name)}"
    payload = team_http.team_post_binary(segment, raw)
    status = str(payload.get("status", "")).strip().lower()

    if status == "failure":
        raise RuntimeError(str(payload.get("message") or "file_server upload failed"))

    if status and status != "success":
        raise RuntimeError(f"unexpected file_server upload status: {status}")

    return {"listener_tag": tag, "file_name": name}

@server.tool(
    name="nukerat_build_implant",
    description=(
        "Builds a stageless or loader implant via POST /api/implants/. "
        "Pass implant_body as a JSON string with type build, implant_base, and config "
        "(same shape as the REST API and GUI builder). With save_path and/or "
        "file_server_tag, the artifact is written to the MCP worker filesystem "
        "and/or a file-server listener, and the base64 bytes are omitted."
    ),
    annotations={"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False},
)
def nukerat_build_implant(implant_body, save_path="", file_server_tag="", file_name=""):
    # Forwards a full implant build request; can store the artifact server-side
    save = str(save_path or "").strip()
    listener = str(file_server_tag or "").strip()

    try:
        body = parse_implant_request(implant_body)
        target = resolve_save_path(save) if save else None

        if listener:
            team_http.validate_host_tag(listener)

        payload = team_http.team_request("POST", "/api/implants/", body=body)
    except Exception as exc:
        return team_http.format_team_response(
            {"status": "failure", "message": str(exc)},
        )

    status = str(payload.get("status", "")).strip().lower()

    if status == "failure":
        message = str(payload.get("message", "implant build failed"))
        return team_http.format_team_response({"status": "failure", "message": message})

    if status and status != "success":
        return team_http.format_team_response(
            {"status": "failure", "message": f"unexpected implant build status: {status}"},
        )

    if not save and not listener:
        return team_http.format_team_response(payload)

    encoded = str(payload.get("bytes") or "").strip()

    if not encoded:
        return team_http.format_team_response(
            {"status": "failure", "message": "implant build returned no artifact bytes"},
        )

    try:
        raw = base64.b64decode(encoded)
        artifact = artifact_summary(raw)

        if save:
            artifact["path"] = save_artifact(raw, target)

        if listener:
            name = str(file_name or "").strip()

            if not name and save:
                name = Path(artifact["path"]).name

            if not name:
                name = artifact_name(body)

            artifact["file_server"] = upload_artifact(raw, listener, name)

        response = {
            "status": "success",
            "message": str(payload.get("message") or "Implant built successfully"),
            "artifact": artifact,
        }

        for key in ("stdout", "stderr"):
            if payload.get(key):
                response[key] = payload[key]

        return team_http.format_team_response(response)
    except Exception as exc:
        return team_http.format_team_response(
            {"status": "failure", "message": str(exc)},
        )
