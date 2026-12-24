"""One foreground Copilot conversation paired to a running loopback viewer."""
import json
import os
from pathlib import Path
import re
import secrets
import time

from .answer_tool import answer_call


class Desktop:
    """All state transitions, including stream writes, run under the live review lock."""
    def __init__(self, launcher):
        self.launcher = launcher
        self.code = self.connection = self.turn = None

    def preview(self, port):
        if self.connection:
            return dict(id=self.connection,session=self.session,busy=bool(self.turn))
        if not self.code or time.monotonic() >= self.expires:
            self.code = secrets.token_urlsafe(24)
            self.expires = time.monotonic()+300
        preview = dict(command=f"/review-desk {port} {self.code}")
        extensions = Path(os.environ.get("COPILOT_HOME") or Path.home()/".copilot").expanduser()/"extensions"
        project = Path(self.launcher.repo)/".github"/"extensions"
        if not any(all((root/"review-desk"/name).is_file() for name in ("extension.mjs","bridge.mjs"))
                   for root in (extensions,project)):
            source = Path(__file__).resolve().parents[1]/".github"/"extensions"/"review-desk"
            preview["setup"] = dict(source=str(source),destination=str(extensions))
        return preview

    def pair(self, code, data, stream):
        if (not self.code or not secrets.compare_digest(code,self.code) or time.monotonic() >= self.expires
                or self.connection):
            raise ValueError("Invalid or expired connection. Reopen Continue with agent.")
        self.launcher.check_checkout()
        if (data.get("repo") != self.launcher.repo or not isinstance(data.get("session"),str)
                or not re.fullmatch("[a-f0-9]{8}",data["session"])):
            raise ValueError("Use a local Copilot conversation in the exact displayed checkout.")
        self.code = None
        self.connection = secrets.token_urlsafe(16)
        self.session = data["session"]
        self.stream = stream
        return self.connection

    def disconnect(self):
        self.connection = self.stream = self.code = None
        if self.turn:
            self.finish("Copilot disconnected. Check the conversation before retrying.")

    def send(self, connection, request, context):
        if not self.connection or connection != self.connection:
            raise ValueError("The conversation changed. Reopen Continue with agent.")
        if self.turn:
            raise ValueError("Finish the active Copilot request first.")
        self.launcher.check_checkout()
        self.launcher.validate_request(request,context)
        self.target = request.get("pushTarget")
        if self.target:
            self.launcher.start_push(self.target)
            self.launcher.push_status = dict(state="running",message="Check the connected Copilot conversation.")
        self.turn = secrets.token_urlsafe(24)
        self.context = context
        message = dict(token=self.turn,prompt=request["prompt"],answer=request["answersOnly"])
        try:
            self.stream.write(json.dumps(message).encode()+b"\n")
        except OSError as exc:
            self.disconnect()
            raise ValueError("Connection lost. Check Copilot before retrying.") from exc

    def finish(self, error):
        self.turn = self.context = None
        if self.target:
            self.launcher.record_push(self.target,error)
        if error:
            print(f"Review Desk: {error}",flush=True)

    def call(self, token, data):
        if not self.turn or not secrets.compare_digest(token,self.turn):
            raise ValueError("No matching active request.")
        name = data.get("name")
        if name in ("complete","failed"):
            self.finish("" if name=="complete" else "Request failed. Check the Copilot conversation.")
            return {}
        return answer_call(Path(self.launcher.out)/"review.sqlite3",self.context,name,data.get("arguments"))
