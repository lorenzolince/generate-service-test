# Token dinámico (login automático)

Contratos y un servidor de prueba para probar la autenticación **«Token dinámico (login automático)»** de Generate Service. La API generada hace login sola, guarda el token en memoria, lo renueva antes de que venza y vuelve a hacer login cuando el servicio rechaza el token (HTTP 401, o un 200 de GraphQL con `UNAUTHENTICATED`).

## Servidor de prueba

Necesita solo Python 3:

```bash
python3 -I mock_auth_server.py 8096
```

Con gRPC (puerto 9096) necesita `grpcio` y `grpcio-tools`. Sin instalarlos en el equipo, con Docker:

```bash
docker run -d --name gs-mock-token --network host -v "$PWD":/mock:ro python:3.12-slim \
  sh -c "pip install -q grpcio grpcio-tools && python -u /mock/mock_auth_server.py 8096 9096"
```

| Ruta | Para qué | Login que exige |
|---|---|---|
| `POST /auth/login` | login JSON `{"usuario":"gs","clave":"demo123"}`; responde `access_token` con `expires_in: 60` | — |
| `POST /auth/token` | login OAuth2 *client credentials* (formulario) `grant_type=client_credentials&client_id=facturas&client_secret=demo456`; responde `{"token":"Bearer …"}` sin duración | — |
| `POST /api/pedidos` | origen REST | `/auth/login` |
| `GET /api/clientes/{clienteId}` | origen REST con path parameters | `/auth/login` |
| `POST /api/facturas` | origen REST | `/auth/token` |
| `POST /api/notificaciones` | destino de un envío REST | `/auth/token` |
| `POST /graphql` | origen y envío GraphQL; con un token inválido responde 200 con `UNAUTHENTICATED` | `/auth/login` |
| `POST /soap/inventario` | SOAP 1.1: `ConsultarStock` (origen) y `RegistrarMovimiento` (destino de un envío); con un token inválido responde 500 con el Fault `wsse:InvalidSecurityToken` | `/auth/login` (consulta), `/auth/token` (movimiento) |
| gRPC `localhost:9096` | `StockService/consultarStock` (origen) y `MovimientoService/registrarMovimiento` (destino de un envío); con un token inválido responde `UNAUTHENTICATED` | `/auth/login` (consulta), `/auth/token` (movimiento) |
| `GET /admin/stats` | cuenta logins y respuestas | — |
| `POST /admin/revocar` | invalida todos los tokens, para ver la renovación | — |

## Contratos (`contratos/`)

| Contrato | Origen | Llamada |
|---|---|---|
| `crearPedido.json` | REST | `POST` JSON a `http://localhost:8096/api/pedidos` |
| `consultarCliente.json` | REST | `GET`, path parameters: servidor `http://localhost:8096`, ruta `/api/clientes/{clienteId}` |
| `emitirFactura.json` | REST | `POST` JSON a `http://localhost:8096/api/facturas` |
| `consultarSaldo.graphqls` | GraphQL | `http://localhost:8096/graphql` (query `consultarSaldo`) |
| `consultarStock.xsd` | SOAP | `http://localhost:8096/soap/inventario` |
| `consultarStockGrpc.proto` | gRPC | `localhost:9096` |

Envíos de ejemplo (Multi Tech):
- REST a `http://localhost:8096/api/notificaciones`.
- GraphQL a `http://localhost:8096/graphql`, con la mutation `registrarEvento`.
- SOAP a `http://localhost:8096/soap/inventario`, contrato `registrarMovimiento.xsd`.
- gRPC a `localhost:9096`, contrato `registrarMovimientoGrpc.proto`.

En SOAP, `…_AUTH_FAULTS` agrega códigos de Fault que también disparan el login, y `SOAP_<MÉTODO>_ACTION` / `SEND_<MÉTODO>_SOAP_ACTION` fijan el encabezado `SOAPAction`. En gRPC, `GRPC_<MÉTODO>_TLS` / `SEND_<MÉTODO>_GRPC_TLS` = `true` usa TLS.

## Variables del `.env` de la API generada

Con la casilla **«Compartir el login con los demás métodos»** marcada, los métodos usan las variables `API_AUTH_*`. Sin marcar, el origen usa `API_<MÉTODO>_AUTH_*` y el envío `SEND_<MÉTODO>_AUTH_*`.

Login compartido contra este servidor:

```
API_AUTH_URL=http://localhost:8096/auth/login
API_AUTH_BODY={"usuario":"gs","clave":"demo123"}
```

Login propio (por ejemplo `emitirFactura`) con OAuth2 *client credentials*:

```
API_EMITIRFACTURA_AUTH_URL=http://localhost:8096/auth/token
API_EMITIRFACTURA_AUTH_BODY=grant_type=client_credentials&client_id=facturas&client_secret=demo456
API_EMITIRFACTURA_AUTH_HEADERS=Content-Type:application/x-www-form-urlencoded
API_EMITIRFACTURA_AUTH_TOKEN_FIELD=token
```

Valores por defecto de las demás variables: `…_AUTH_METHOD=POST`, `…_AUTH_HEADERS=Content-Type:application/json` (varios encabezados separados por `|`), `…_AUTH_TOKEN_FIELD=access_token` (admite rutas con puntos, como `data.login.token`), `…_AUTH_TOKEN_PREFIX=Bearer` (si el token ya lo trae, no se duplica; vacío = el valor tal cual), `…_AUTH_HEADER=Authorization` y `…_AUTH_TTL=300` (segundos, si la respuesta no trae `expires_in` ni el JWT `exp`). El cuerpo del login acepta texto plano o `base64:…`.

Las credenciales de este servidor son de prueba.
