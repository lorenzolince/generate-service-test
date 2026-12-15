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
  POST /soap/inventario             SOAP 1.1; con token inválido responde 500 con un Fault
                                    faultcode wsse:InvalidSecurityToken (como WS-Security)
       ConsultarStockRequest{sku}          -> ConsultarStockResponse   token del login compartido
       RegistrarMovimientoRequest{...}     -> RegistrarMovimientoResponse  token del login de facturas
                                           (destino de un envío SOAP con login propio)
gRPC (opcional, puerto 9096; necesita grpcio y grpcio-tools, ver README):
  StockService/consultarStock            token del login compartido   (contratos/consultarStockGrpc.proto)
  MovimientoService/registrarMovimiento  token del login de facturas  (contratos/registrarMovimientoGrpc.proto)
  Con token inválido responde el estado UNAUTHENTICATED.
Administración (sin token):
  GET  /admin/stats     logins y peticiones (ok / 401)
  POST /admin/revocar   invalida todos los tokens (para probar la renovación ante 401)

Uso: python3 mock_auth_server.py [puerto] [puerto_grpc]   (por defecto 8096 y 9096)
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
stats = {"logins": {"compartido": 0, "facturas": 0}, "ok": 0, "401": 0, "graphql_unauthenticated": 0, "soap_fault": 0,
         "grpc_unauthenticated": 0, "login_rechazado": 0}
NS = "http://demo.generate-service.com/inventario"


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

    def send_xml(self, status, inner):
        body = ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">'
                f'<soapenv:Body>{inner}</soapenv:Body></soapenv:Envelope>').encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/xml; charset=utf-8")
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
        if path == "/soap/inventario":
            op = "RegistrarMovimiento" if "RegistrarMovimientoRequest" in raw else "ConsultarStock"
            login = "facturas" if op == "RegistrarMovimiento" else "compartido"
            action = self.headers.get("SOAPAction")
            if not valido(self.headers.get("Authorization"), login):
                with lock:
                    stats["soap_fault"] += 1
                log(f"500 SOAP {op} Fault wsse:InvalidSecurityToken (token ausente, vencido o de otro login)")
                self.send_xml(500, '<soapenv:Fault><faultcode xmlns:wsse="http://docs.oasis-open.org/wss/2004/01/'
                              'oasis-200401-wss-wssecurity-secext-1.0.xsd">wsse:InvalidSecurityToken</faultcode>'
                              '<faultstring>token no valido</faultstring></soapenv:Fault>')
                return
            with lock:
                stats["ok"] += 1
            def campo(n):
                m = re.search(rf"<(?:\w+:)?{n}>([^<]*)<", raw)
                return m.group(1) if m else ""
            if op == "ConsultarStock":
                sku = campo("sku")
                log(f"200 SOAP ConsultarStock sku={sku} SOAPAction={action}")
                self.send_xml(200, f'<inv:ConsultarStockResponse xmlns:inv="{NS}"><inv:sku>{sku}</inv:sku>'
                              '<inv:cantidad>42</inv:cantidad><inv:bodega>PANAMA-01</inv:bodega></inv:ConsultarStockResponse>')
            else:
                log(f"200 SOAP RegistrarMovimiento pedidoId={campo('pedidoId')} estado={campo('estado')} "
                    f"total={campo('total')} SOAPAction={action}")
                self.send_xml(200, f'<inv:RegistrarMovimientoResponse xmlns:inv="{NS}">'
                              '<inv:resultado>REGISTRADO</inv:resultado></inv:RegistrarMovimientoResponse>')
            return
        self.send(404, {"error": "not found"})


def start_grpc(port):
    """Servidor gRPC con los .proto de contratos/ (mismos tokens que el login HTTP)."""
    try:
        import grpc
        from grpc_tools import protoc
    except ImportError:
        log("gRPC desactivado: falta grpcio/grpcio-tools (ver README)")
        return
    import importlib
    import os
    import tempfile
    from concurrent import futures
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "contratos")
    out = tempfile.mkdtemp()
    for proto in ("consultarStockGrpc.proto", "registrarMovimientoGrpc.proto"):
        if protoc.main(["protoc", f"-I{here}", f"--python_out={out}", os.path.join(here, proto)]) != 0:
            raise RuntimeError(f"no compila {proto}")
    sys.path.insert(0, out)
    stock = importlib.import_module("consultarStockGrpc_pb2")
    mov = importlib.import_module("registrarMovimientoGrpc_pb2")

    def protegido(context, login, op):
        md = {k.lower(): v for k, v in context.invocation_metadata()}
        if valido(md.get("authorization"), login):
            with lock:
                stats["ok"] += 1
            return True
        with lock:
            stats["grpc_unauthenticated"] += 1
        log(f"gRPC {op} UNAUTHENTICATED (token ausente, vencido o de otro login)")
        context.abort(grpc.StatusCode.UNAUTHENTICATED, "token no valido")

    def consultar(req, context):
        protegido(context, "compartido", "consultarStock")
        log(f"gRPC consultarStock sku={req.sku}")
        return stock.ConsultarStockResponse(sku=req.sku, cantidad=42, bodega="PANAMA-01")

    def registrar(req, context):
        protegido(context, "facturas", "registrarMovimiento")
        log(f"gRPC registrarMovimiento pedidoId={req.pedidoId} estado={req.estado} total={req.total}")
        return mov.RegistrarMovimientoResponse(resultado="REGISTRADO")

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    server.add_generic_rpc_handlers((
        grpc.method_handlers_generic_handler("StockService", {"consultarStock": grpc.unary_unary_rpc_method_handler(
            consultar, request_deserializer=stock.ConsultarStockRequest.FromString,
            response_serializer=stock.ConsultarStockResponse.SerializeToString)}),
        grpc.method_handlers_generic_handler("MovimientoService", {"registrarMovimiento": grpc.unary_unary_rpc_method_handler(
            registrar, request_deserializer=mov.RegistrarMovimientoRequest.FromString,
            response_serializer=mov.RegistrarMovimientoResponse.SerializeToString)}),
    ))
    server.add_insecure_port(f"0.0.0.0:{port}")
    server.start()
    log(f"gRPC en 0.0.0.0:{port} (texto plano)")
    return server


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8096
    grpc_server = start_grpc(int(sys.argv[2]) if len(sys.argv) > 2 else 9096)
    log(f"mock de token dinámico en http://0.0.0.0:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
