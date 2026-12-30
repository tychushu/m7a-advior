"""已存在的本机 advisor.sock 客户端。每次交换使用独立连接和绝对截止时间。"""

from collections.abc import Callable
import json
import os
import socket
import stat
import struct
import time

from . import AdvisorError

HEADER = struct.Struct("<I")
MAX_FRAME = 2 * 1024 * 1024
ERRORS = {
    "advisor_model_unavailable": "未能选中 Neon Medium，请核对模型菜单，未发送请求",
    "advisor_model_changed": "顾问模型变化或无法核实，已丢弃回复",
    "advisor_not_connected": "顾问未连接",
    "advisor_busy": "顾问正在处理其他请求",
    "advisor_timeout": "顾问响应超时",
    "advisor_cancelled": "顾问请求已取消",
    "advisor_bad_request": "宿主拒绝了请求格式",
    "advisor_bad_prompt": "宿主拒绝了提示内容",
    "advisor_image_rejected": "宿主拒绝了图片",
    "advisor_send_failed": "宿主发送请求失败",
    "advisor_bad_decision": "扩展未获得有效建议",
    "advisor_not_ready": "顾问页面尚未就绪，请检查原对话的草稿、附件和生成状态",
    "advisor_stopped": "顾问连接已停止，请在原 Notebook 对话中重新连接",
    "advisor_stale_reset": "等待顾问回复超时，扩展已结束本次等待",
    "advisor_upload_consent": "截图上传需要在原顾问页面确认授权",
    "advisor_upload_failed": "顾问截图上传失败",
    "advisor_not_json": "顾问未返回 JSON 决策，本轮已停止。请核对原 Notebook 对话的初始化消息和最新回复",
    "advisor_bad_json": "顾问回复未通过 V4 校验，请核对回合和允许的动作",
    "advisor_protocol": "宿主与客户端协议不匹配",
}


def _remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise AdvisorError("等待顾问超时")
    return seconds


def _read(sock, size, deadline, check):
    data = bytearray()
    while len(data) < size:
        check()
        sock.settimeout(min(0.2, _remaining(deadline)))
        try:
            part = sock.recv(size - len(data))
        except TimeoutError:
            continue
        if not part:
            raise AdvisorError("顾问连接提前关闭")
        data.extend(part)
    return bytes(data)


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AdvisorError("顾问回复含重复字段")
        result[key] = value
    return result


def exchange(path: str, message: dict, *, deadline: float, check: Callable[[], None]) -> dict:
    if not path or not hasattr(socket, "AF_UNIX") or not hasattr(os, "getuid"):
        raise AdvisorError("请在支持 Unix Socket 的环境中设置 M7A_ADVISOR_SOCKET")
    payload = json.dumps(message, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(payload) > MAX_FRAME:
        raise AdvisorError("顾问请求过大")
    try:
        info = os.lstat(path)
        if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise AdvisorError("顾问 Socket 必须归当前用户所有且权限为 0600")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            check()
            sock.settimeout(min(1.0, _remaining(deadline)))
            sock.connect(path)
            check()
            sock.settimeout(min(1.0, _remaining(deadline)))
            sock.sendall(HEADER.pack(len(payload)) + payload)
            size, = HEADER.unpack(_read(sock, HEADER.size, deadline, check))
            if not 0 < size <= MAX_FRAME:
                raise AdvisorError("顾问返回帧长度无效")
            data = _read(sock, size, deadline, check)
    except TimeoutError:
        raise AdvisorError("连接顾问超时") from None
    except (OSError, ValueError):
        raise AdvisorError("无法连接本机顾问，请检查宿主和 Socket 路径") from None
    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise AdvisorError("顾问回复不是有效的 UTF-8 JSON") from None
    check()
    _remaining(deadline)
    if not isinstance(result, dict) or result.get("ok") is not True:
        code = result.get("error") if isinstance(result, dict) else None
        reason = ERRORS.get(code) if isinstance(code, str) else None
        error = AdvisorError(reason or "顾问请求未成功，已停止分析")
        error.code = code if reason else "advisor_protocol"
        raise error
    return result


class SocketAdvisor:
    """可直接替换为任何实现 ports.Advisor 的本地或远端决策源。"""

    def __init__(self, path: str):
        self.path = path

    def exchange(self, message, *, deadline, check):
        result = exchange(self.path, message, deadline=deadline, check=check)
        if message.get("kind") == "advisor_health" and result.get("model_guard") != "neon_medium":
            raise AdvisorError("未连接新版 Neon Medium 顾问，请重新加载扩展并连接")
        if message.get("kind") == "advise" and result.get("model") == "neon_medium_submit_only":
            if os.environ.get("M7A_ADVISOR_ALLOW_SUBMIT_ONLY") == "1":
                return result
            error = AdvisorError("提交时为 Neon Medium，提交后档位重置，实际生成档位无法确认，未执行")
            error.code = "advisor_model_changed"
            raise error
        if message.get("kind") == "advise" and result.get("model") not in ("neon_medium", "neon_medium_restored"):
            raise AdvisorError(ERRORS["advisor_model_changed"])
        return result
