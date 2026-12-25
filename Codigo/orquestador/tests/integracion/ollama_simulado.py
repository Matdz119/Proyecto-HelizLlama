"""Ollama de mentira para probar sin GPU. Devuelve un vector real ya indexado."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VECTOR = json.load(open("/datos/vector.json"))


class H(BaseHTTPRequestHandler):
    def _json(self, d):
        b = json.dumps(d).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)

    def do_GET(self): self._json({"models": []})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/embed":
            lejos = "xyzzy" in str(d["input"])
            n = len(d["input"]) if isinstance(d["input"], list) else 0
            if n:   # el indexador: no debe guardarse un vector falso en un indice real
                self.send_error(503); return
            self._json({"embeddings": [[-x for x in VECTOR] if lejos else VECTOR]})
        else:
            p = d["prompt"]
            self._json({"response": "Respuesta simulada con el material del curso. "
                        f"docente={'ENTREGAS DEL CURSO' in p or 'MATRÍCULA' in p} calendario={'CALENDARIO OFICIAL' in p}",
                        "prompt_eval_count": len(p) // 4, "eval_count": 12})

    def log_message(self, *a): pass


ThreadingHTTPServer(("0.0.0.0", 11434), H).serve_forever()
