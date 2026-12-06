from logic.core import server
from logic import team_http


def tree_for_path(payload, path):
    # Restricts the cached folder tree to the requested path
    folders = payload.get("folders")

    if not isinstance(folders, list) or not folders:
        return payload

    parts = [part for part in str(path or "/").replace("\\", "/").split("/") if part]

    if not parts:
        return payload

    node = folders[0]

    for part in parts:
        if not isinstance(node, dict) or part not in node:
            return {**payload, "folders": [], "path": "/" + "/".join(parts)}
        node = node[part]

    if not isinstance(node, dict):
        return {**payload, "folders": [], "path": "/" + "/".join(parts)}

    return {**payload, "folders": [node], "path": "/" + "/".join(parts)}

@server.tool(
    name="nukerat_explorer_list",
    description=(
        "Lists a folder on an implant via POST /api/explorer/. Refreshes the "
        "given path on the implant by default and returns only that subtree "
        "from the cached folder tree."
    ),
    annotations={"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
)
def nukerat_explorer_list(host_tag, path="/", auto_refresh=True):
    # Browses remote directories without downloading file contents
    tag = team_http.validate_host_tag(host_tag)
    folder_path = str(path or "/").strip() or "/"
    body = {
        "host": tag,
        "path": folder_path,
        "getContent": False,
        "autoRefresh": team_http.to_bool(auto_refresh, True),
    }
    payload = team_http.team_request("POST", "/api/explorer/", body=body)
    status = str(payload.get("status", "")).strip().lower()

    if status == "failure":
        message = str(payload.get("message") or payload.get("error") or "explorer list failed")
        raise RuntimeError(message)

    if status and status != "success":
        raise RuntimeError(f"unexpected explorer list status: {status}")

    return team_http.format_team_response(tree_for_path(payload, folder_path))

@server.tool(
    name="nukerat_explorer_download_file",
    description="Downloads a remote file via POST /api/explorer/ with getContent true.",
    annotations={"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
)
def nukerat_explorer_download_file(host_tag, path, file_name):
    # Returns base64 file bytes in the explorer response when the implant succeeds
    tag = team_http.validate_host_tag(host_tag)
    file_path = str(path or "").strip()

    if not file_path or file_path == "/":
        raise ValueError("path must name the remote file to download")

    name = str(file_name or "").strip()

    if not name:
        raise ValueError("file_name is required")

    body = {
        "host": tag,
        "path": file_path,
        "getContent": True,
        "autoRefresh": False,
        "fileName": name,
    }
    payload = team_http.team_request("POST", "/api/explorer/", body=body)
    status = str(payload.get("status", "")).strip().lower()

    if status == "failure":
        message = str(payload.get("message") or payload.get("error") or "explorer download failed")
        raise RuntimeError(message)

    if status and status != "success":
        raise RuntimeError(f"unexpected explorer download status: {status}")

    return team_http.format_team_response(payload)