"""A small local site for tests. Its markup is invented; it is not the real portal."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

LOGIN = """<h1>MCQ Training System</h1><form action="/check" method="post">
<input id="id" name="id"><select id="courseId" name="courseId"><option value="">Select</option>
<option value="1">SOA</option><option value="2">DB</option></select>
<input type="password" id="password" name="password"><input type="submit" name="OK" value="Sign In"></form>"""
RADIO = """<header><h1>Learning Assistant</h1></header><main><p>Course: SOA</p>
<form action="/answer" method="post"><div class="q">Which protocol does SOAP
 usually run over?<br>Pick one.</div>
<table><tr><td><input type="radio" name="ans" value="11"></td><td>HTTP</td></tr>
<tr><td><input type="radio" name="ans" value="12"></td><td>ARP</td></tr>
<tr><td><input type="radio" name="ans" value="13"></td><td>ICMP</td></tr></table>
<input type="submit" value="Submit Your Answer"></form></main>"""
DROPDOWN = """<main><form action="/answer" method="post"><div>What does WSDL describe?<br>
A) A web service interface<br>B) A database schema<br>C) A CSS theme</div>
<select name="choice"><option value="">Choose</option><option value="A">A</option>
<option value="B">B</option><option value="C">C</option></select>
<button type="submit">Submit Your Answer</button></form></main>"""
RESULT = """<main><p id="result">Correct! Well done.</p>
<form action="/q2"><button>Get Next Question</button></form></main>"""


class Handler(BaseHTTPRequestHandler):
    answers: list[dict[str, list[str]]] = []

    def _send(self, body: str, status: int = 200, **headers: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(f"<!DOCTYPE html><html><body>{body}</body></html>".encode())

    def do_GET(self) -> None:
        pages = {"/q1": RADIO, "/q2": DROPDOWN, "/result": RESULT}
        body = pages.get(urlsplit(self.path).path)
        logged_in = "JSESSIONID=ok" in self.headers.get("Cookie", "")
        self._send(body if body and logged_in else LOGIN)

    def do_POST(self) -> None:
        data = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if self.path == "/check":
            self._send("", 303, Location="/q1", Set_Cookie="JSESSIONID=ok; Path=/")
        else:
            self.answers.append(data)
            self._send("", 303, Location="/result")

    def log_message(self, *_: object) -> None:
        pass


def serve() -> ThreadingHTTPServer:
    Handler.answers = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    return server
