#!/usr/bin/env python3
"""Servidor de prueba del token dinámico (origen REST de Generate Service).

Dos logins y tres endpoints protegidos:
  POST /auth/login  JSON {"usuario":"gs","clave":"demo123"}
       -> {"access_token":"...","token_type":"Bearer","expires_in":60}     (login compartido)
  POST /auth/token  form grant_type=client_credentials&client_id=facturas&client_secret=demo456
       -> {"token":"Bearer ..."}  (sin expires_in: el micro usa AUTH_TTL)   (login propio de facturas)
  POST /api/pedidos                 token del login compartido
  GET  /api/clientes/{clienteId}    token del login compartido
  POST /api/facturas                token del login de facturas
  POST /api/notificaciones          token del login de facturas (destino de un envío REST con login propio)
  POST /graphql                     token del login compartido; con token inválido responde 200 con
                                    errors[].extensions.code = UNAUTHENTICATED (como Apollo)
       query    consultarSaldo(request:{clienteId}) -> {clienteId, saldo, moneda}
       mutation registrarEvento(request:{...})      -> {__typename}   (destino de un envío GraphQL)
Administración (sin token):
  GET  /admin/stats     logins y peticiones (ok / 401)
  POST /admin/revocar   invalida todos los tokens (para probar la renovación ante 401)

Uso: python3 mock_auth_server.py [puerto]   (por defecto 8096)
"""
import json
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

LOGIN_TTL = 60          # vida del token del login compartido (s)
FACTURAS_TTL = 120      # vida real del token de facturas (s); no se anuncia
lock = threading.Lock()
tokens = {}             # token -> (login, vence)
stats = {"logins": {"compartido": 0, "facturas": 0}, "ok": 0, "401": 0, "graphql_unauthenticated": 0, "login_rechazado": 0}


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def emitir(login, ttl):
    t = secrets.token_urlsafe(24)
    with lock:
        tokens[t] = (login, time.time() + ttl)
        stats["logins"][login] += 1
    return t


def valido(auth, login):
    if not auth or not auth.startswith("Bearer "):
        return False
    with lock:
        v = tokens.get(auth[7:])
    return v is not None and v[0] == login and v[1] > time.time()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n).decode() if n else ""

    def protegido(self, login):
        if valido(self.headers.get("Authorization"), login):
            with lock:
                stats["ok"] += 1
            return True
        with lock:
            stats["401"] += 1
        log(f"401 {self.command} {self.path} (token ausente, vencido o de otro login)")
        self.send(401, {"error": "unauthorized"})
        return False

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/admin/stats":
            with lock:
                self.send(200, {**stats, "tokens_vigentes": sum(1 for v in tokens.values() if v[1] > time.time())})
            return
        if path.startswith("/api/clientes/"):
            if not self.protegido("compartido"):
                return
            cid = path.rsplit("/", 1)[-1]
            log(f"200 GET /api/clientes/{cid}")
            self.send(200, {"clienteId": int(cid) if cid.isdigit() else cid, "nombre": f"Cliente {cid}", "saldo": 250.5})
            return
        self.send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        raw = self.body()
        if path == "/auth/login":
            try:
                d = json.loads(raw or "{}")
            except ValueError:
                d = {}
            if d.get("usuario") == "gs" and d.get("clave") == "demo123":
                t = emitir("compartido", LOGIN_TTL)
                log(f"login compartido #{stats['logins']['compartido']} (expires_in {LOGIN_TTL})")
                self.send(200, {"access_token": t, "token_type": "Bearer", "expires_in": LOGIN_TTL})
            else:
                stats["login_rechazado"] += 1
                log("login compartido RECHAZADO")
                self.send(401, {"error": "credenciales invalidas"})
            return
        if path == "/auth/token":
            f = {k: v[0] for k, v in parse_qs(raw).items()}
            ok = f.get("grant_type") == "client_credentials" and f.get("client_id") == "facturas" and f.get("client_secret") == "demo456"
            if ok and "x-www-form-urlencoded" in (self.headers.get("Content-Type") or ""):
                t = emitir("facturas", FACTURAS_TTL)
                log(f"login facturas #{stats['logins']['facturas']}")
                self.send(200, {"token": "Bearer " + t})
            else:
                stats["login_rechazado"] += 1
                log("login facturas RECHAZADO")
                self.send(401, {"error": "invalid_client"})
            return
        if path == "/admin/revocar":
            with lock:
                n = len(tokens)
                tokens.clear()
            log(f"revocados {n} tokens")
            self.send(200, {"revocados": n})
            return
        if path == "/api/pedidos":
            if not self.protegido("compartido"):
                return
            d = json.loads(raw or "{}")
            log(f"200 POST /api/pedidos pedidoId={d.get('pedidoId')}")
            self.send(200, {"pedidoId": d.get("pedidoId"), "estado": "REGISTRADO", "total": d.get("monto"), "atendidoPor": "api-pedidos"})
            return
        if path == "/api/facturas":
            if not self.protegido("facturas"):
                return
            d = json.loads(raw or "{}")
            log(f"200 POST /api/facturas pedidoId={d.get('pedidoId')}")
            self.send(200, {"facturaId": f"F-{d.get('pedidoId')}", "estado": "EMITIDA"})
            return
        if path == "/api/notificaciones":
            if not self.protegido("facturas"):
                return
            log(f"200 POST /api/notificaciones cuerpo={raw[:200]}")
            self.send(200, {"recibido": True})
            return
        if path == "/graphql":
            try:
                q = json.loads(raw or "{}").get("query", "")
            except ValueError:
                q = ""
            if not valido(self.headers.get("Authorization"), "compartido"):
                with lock:
                    stats["graphql_unauthenticated"] += 1
                log("200 POST /graphql con UNAUTHENTICATED (token ausente, vencido o de otro login)")
                self.send(200, {"errors": [{"message": "no autenticado", "extensions": {"code": "UNAUTHENTICATED"}}], "data": None})
                return
            with lock:
                stats["ok"] += 1
            m = re.search(r"(query|mutation)\s*\{\s*(\w+)", q)
            op = m.group(2) if m else ""
            if op == "consultarSaldo":
                c = re.search(r"clienteId\s*:\s*(\d+)", q)
                cid = int(c.group(1)) if c else None
                log(f"200 POST /graphql consultarSaldo clienteId={cid}")
                self.send(200, {"data": {"consultarSaldo": {"clienteId": cid, "saldo": 250.5, "moneda": "USD"}}})
            else:
                log(f"200 POST /graphql {op} {q[:200]}")
                self.send(200, {"data": {op: {"__typename": "Evento"}}})
            return
        self.send(404, {"error": "not found"})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8096
    log(f"mock de token dinámico en http://0.0.0.0:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
