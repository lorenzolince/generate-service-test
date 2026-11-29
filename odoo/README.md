# Demo Odoo → Generate Service → Oracle → Torre de control

Caso de uso de integración entre dos sistemas que no se conocen: **Odoo** (ventas) y el sistema
de un **operador logístico** en **Oracle**. Generate Service los conecta con tres microservicios
generados, sin programar la integración, y el resultado se ve en vivo en una pantalla web.

```
Odoo ──webhook──▶ ① REST ──▶ RabbitMQ odoo.ventas ──▶ ② listener ──▶ Oracle (PL)
                                                         │ respuesta del PL
                                                         ▼ WebSocket
                         Torre de control (Next.js) ◀── ③ WebSocket (STOMP)
```

| Pieza | Qué hace |
|---|---|
| Odoo | Una regla de automatización envía un webhook al confirmar un pedido de venta |
| ① REST | Recibe el webhook (contrato `schemas/odooPedidoEvento.json`) y lo deja en la cola `odoo.ventas` |
| ② Listener RabbitMQ | Llama a `LG_REGISTRAR_PEDIDO`: registra el pedido y decide prioridad, ruta y fecha de despacho. Envía la respuesta al ③ por WebSocket |
| ③ WebSocket | `LG_TABLERO_PEDIDOS` devuelve el tablero (pedidos con su ruta y su historial) y lo publica a todas las pantallas |
| `torre-control/` | Pantalla Next.js que se suscribe al ③ |

## Contenido

| Carpeta / archivo | Uso |
|---|---|
| `docker-compose.yml` | Odoo 19 + PostgreSQL para la demo |
| `oracle/01_usuario.sql` | Crea el esquema `ODOO_DEMO` (ejecutar como `SYSTEM`) |
| `oracle/02_logistica.sql` | Tablas, tipos (`LG_PEDIDO_OBJ` con `RUTA` y `HISTORIAL`) y procedimientos (ejecutar como `ODOO_DEMO`; recrea todo) |
| `oracle/03_limpiar_demo.sql` | Deja la demo sin pedidos entre ensayos |
| `schemas/odooPedidoEvento.json` | Contrato del webhook de Odoo para el micro ① (REST) |
| `schemas/Procedure/LG_REGISTRAR_PEDIDO.json` | Esquema del PL del micro ②, para generar **por archivo** sin datasource |
| `schemas/Procedure/LG_TABLERO_PEDIDOS.json` | Esquema del PL del micro ③, para generar **por archivo** sin datasource |
| `schemas/odooPedidosConfirmados.json`, `odooPedidosCsv.json` | Variante anterior: job que consulta Odoo por JSON-2, CSV por SFTP y PDF por correo |
| `torre-control/` | Pantalla Next.js (`npm install && npm run dev`, puerto 3040) |

## 1. Oracle

```bash
# como SYSTEM
@oracle/01_usuario.sql
# como ODOO_DEMO / OdooDemo2026
@oracle/02_logistica.sql
```

Los parámetros de entrada de `LG_REGISTRAR_PEDIDO` van **sin prefijo** (`AMOUNT_TOTAL`, no
`P_AMOUNT_TOTAL`): Generate Service los convierte a camelCase (`amountTotal`) y así coinciden
con el mensaje de la cola. Las fechas con hora de los tipos de salida son `TIMESTAMP`, porque
Generate Service genera `DATE` como fecha sin hora.

## 2. Odoo: regla de automatización

Con el modo desarrollador (`/odoo?debug=1`): **Ajustes → Técnico → Automatización → Reglas de
automatización → Nuevo**.

- **Modelo:** Orden de venta (`sale.order`)
- **Disparador:** El estado está establecido como → Orden de venta
- **Acción:** Enviar notificación webhook, URL del micro ① (`http://<host>:8085/api/odooPedidoEvento`)
- **Campos:** Referencia de la orden, Estado, Cliente, Total, Fecha de la orden, Estado de la
  factura, Vendedor, Moneda

Para ver todo el ciclo, agregar dos reglas más con la misma acción: «Al crear» (cotización) y
«El estado está establecido como → Cancelado». Odoo agrega siempre `_action`, `_id` y `_model`;
el contrato no los incluye y la API generada los ignora.

## 3. Micros generados (Generate Service)

| Micro | Configuración |
|---|---|
| ① `DemoOdoo` | REST, origen REST sin endpoint (reenvía el request), envío RabbitMQ a `odoo.ventas`, contrato `schemas/odooPedidoEvento.json`. En su `.env`: `ODOOPEDIDOEVENTO_SEND_NAMING='camel'` para enviar en camelCase |
| ② `LogisticaPedidos` | RABBIT_MQ `registrarPedido`, cola `odoo.ventas` (`RABBIT_QUEUE_REGISTRARPEDIDO`), origen Oracle `LG_REGISTRAR_PEDIDO`, envío WEB_SOCKET de la respuesta a `http://<host>:8087/torrecontrol`, canal `/app/lgTableroPedidos` |
| ③ `TorreControl` | Pestaña WebSocket, origen Oracle `LG_TABLERO_PEDIDOS`. Servidor STOMP `/torrecontrol` (nombre del proyecto en minúsculas), destino `/app/lgTableroPedidos`, tópico `/topic/lgTableroPedidos` |

El listener ② declara su propia cola `odoo.ventas` (con su exchange para reintentos): no crearla
a mano antes, o RabbitMQ rechaza la declaración por argumentos distintos.

Variables de RabbitMQ en ① y ②: `AMQP_HOST`, `AMQP_PORT`, `AMQP_USER`, `AMQP_PASSWORD` y, si se
usa un vhost propio, `SPRING_RABBITMQ_VIRTUALHOST`.

## 4. Torre de control

```bash
cd torre-control
cp .env.example .env.local   # URL del micro ③ y método
npm install
npm run dev                  # http://localhost:3040
```

Confirmar una cotización con productos en Odoo: la tarjeta aparece en segundos con su prioridad,
ruta, transportista, fecha de despacho e historial.
