# Demo Odoo → Generate Service → Oracle → Torre de control

![Generate Service](img/00-generate-service.png)

🎬 **Video de la demo:** https://www.youtube.com/watch?v=mdBwD-1yBEw

En el video los micros ② y ③ se generan con el **datasource configurado en el servidor** de
Generate Service. Esta guía muestra paso a paso la otra forma, **por archivo de esquema**, para
que la repitas sin dar acceso a tu base de datos.

Caso de uso de integración entre dos sistemas que no se conocen:

- **Odoo** (ventas): un pedido de venta se confirma.
- **Operador logístico** (Oracle): recibe el pedido, decide prioridad, ruta, transportista y
  fecha de despacho, y guarda el historial.

Generate Service los conecta con **tres microservicios generados**, sin programar la
integración, y el resultado se ve **en vivo** en una pantalla web (torre de control).

```
                 webhook (POST JSON)
Odoo ─────────────────────────────▶ ① DemoOdoo (REST)            :8085
 (regla de automatización)                │ reenvía el request (camelCase)
                                          ▼
                                    RabbitMQ  cola odoo.ventas    :5672
                                          │
                                          ▼
                                    ② LogisticaPedidos (listener) :8086
                                          │ llama al PL
                                          ▼
                                    Oracle  LG_REGISTRAR_PEDIDO   :1521
                                          │ respuesta del PL (objeto con ruta e historial)
                                          ▼ WebSocket STOMP
                                    ③ TorreControl (WebSocket)    :8087
                                          │ LG_TABLERO_PEDIDOS → /topic/lgTableroPedidos
                                          ▼
                                    Torre de control (Next.js)    :3040
```

## Dos formas de levantar los micros

- **Prueba local con el cliente de Generate Service** (entrega «Local test»): el cliente local
  compila y despliega cada micro en Docker, detrás de su nginx en `http://localhost:8082`, con el
  nombre del proyecto como ruta (`/demoodoo`, `/logisticapedidos`, `/torrecontrol`). Es la forma
  de las capturas de esta guía.
- **Cada micro por su cuenta** (código fuente o binario): cada uno con su puerto (8085, 8086 y
  8087), como en el diagrama.

| Dirección | Local test (cliente local) | Cada micro por su cuenta |
|---|---|---|
| Webhook de Odoo → ① | `http://host.docker.internal:8082/demoodoo/api/odooPedidoEvento` | `http://<host del ①>:8085/api/odooPedidoEvento` |
| ② → ③ (URL del WebSocket) | `http://torrecontrol:8080/torrecontrol` (misma red Docker del cliente) | `http://<host del ③>:8087/torrecontrol` |
| Torre de control → ③ | `http://localhost:8082/torrecontrol/torrecontrol` | `http://<host del ③>:8087/torrecontrol` |

## Contenido de esta carpeta

| Carpeta / archivo | Uso |
|---|---|
| `docker-compose.yml` | Odoo 19 + PostgreSQL para la demo |
| `oracle/01_usuario.sql` | Crea el esquema `ODOO_DEMO` (ejecutar como `SYSTEM`) |
| `oracle/02_logistica.sql` | Tablas, tipos y procedimientos del operador logístico (ejecutar como `ODOO_DEMO`; **recrea todo**) |
| `oracle/03_limpiar_demo.sql` | Deja la demo sin pedidos entre ensayos |
| `schemas/odooPedidoEvento.json` | Contrato del webhook de Odoo para el micro ① |
| `schemas/Procedure/LG_REGISTRAR_PEDIDO.json` | Esquema del PL del micro ②, para generar **por archivo** (sin datasource) |
| `schemas/Procedure/LG_TABLERO_PEDIDOS.json` | Esquema del PL del micro ③, para generar **por archivo** (sin datasource) |
| `torre-control/` | Pantalla Next.js de la torre de control |
| `img/` | Capturas de esta guía |

## Puertos

| Pieza | Puerto | Notas |
|---|---|---|
| Odoo | 8069 | `docker-compose.yml` de esta carpeta |
| PostgreSQL de Odoo | 5433 | usuario `odoo` / `odoo` |
| ① `DemoOdoo` (REST) | 8085 | recibe el webhook en `/api/odooPedidoEvento` |
| ② `LogisticaPedidos` (listener) | 8086 | sin endpoints públicos: consume la cola |
| ③ `TorreControl` (WebSocket) | 8087 | servidor STOMP en `/torrecontrol` (SockJS) |
| Torre de control (Next.js) | 3040 | `torre-control/` |
| RabbitMQ | 5672 / 15672 | AMQP / consola web |
| Oracle | 1521 | service name `XE` (Oracle XE 11g en las pruebas) |

## Qué usa de Odoo (ventas)

Se usa la aplicación **Ventas** y las **reglas de automatización** de Odoo (módulo
`base_automation`, incluido en Community). No se usa la API externa de Odoo para leer: es Odoo
quien **avisa** a Generate Service en el momento.

**Modelo:** `sale.order` (Orden de venta).

**Estados del pedido** (`state`), los eventos que puede disparar:

| `state` | En Odoo | En logística (Oracle) |
|---|---|---|
| `draft` | Cotización | PRE-REGISTRO |
| `sent` | Cotización enviada | PRE-REGISTRO |
| `sale` | Orden de venta (confirmada) | PROGRAMADO (prioridad, ruta y fecha de despacho) |
| `cancel` | Cancelado | CANCELADO (despacho liberado) |

**Estado de la factura** (`invoice_status`): `no` (nada que facturar), `to invoice` (por
facturar), `invoiced` (facturado), `upselling` (venta adicional).

**Webhook de salida:** la acción «Enviar notificación webhook» de una regla de automatización
hace un `POST` con `Content-Type: application/json` y los campos elegidos. Odoo agrega siempre
`_action`, `_id` y `_model`; las relaciones (cliente, vendedor, moneda) llegan **solo como
número**:

```json
{
  "_action": "Enviar notificación webhook(#3)",
  "_id": 27,
  "_model": "sale.order",
  "id": 27,
  "name": "S00027",
  "state": "sale",
  "amount_total": 2700.0,
  "currency_id": 1,
  "date_order": "2026-11-29 05:03:00",
  "invoice_status": "to invoice",
  "partner_id": 10,
  "user_id": 2
}
```

El contrato del micro ① (`schemas/odooPedidoEvento.json`) no incluye `_action`, `_id` ni
`_model`: la API generada los ignora. Odoo espera la respuesta muy poco tiempo y no la usa; por
eso el ① solo deja el evento en la cola y responde de inmediato.

> Para mostrar el **nombre del cliente** habría que consultarlo a Odoo con su API externa
> JSON-2 (`POST /json/2/res.partner/read`, encabezados `Authorization: bearer <API key>` y
> `X-Odoo-Database: <base>`), o mantener un catálogo en Oracle. La documentación de los modelos
> está en `http://<odoo>/doc`. En Odoo Online la API externa solo está en el plan Custom.

## Paso 1. Odoo

```bash
docker compose up -d          # http://localhost:8069
```

1. La primera vez, crear la base de datos desde esa pantalla y marcar **datos de demostración**
   (clientes, productos y pedidos de ejemplo).
2. Instalar la aplicación **Ventas**.
3. Activar el modo desarrollador: `http://localhost:8069/odoo?debug=1`.
4. **Aplicaciones** → quitar el filtro «Aplicaciones» del buscador → buscar `automat` →
   **Reglas de automatización** (`base_automation`) → **Activar**.

![Pedidos de venta en Odoo](img/01-odoo-ventas.png)

## Paso 2. Oracle

```sql
-- como SYSTEM
@oracle/01_usuario.sql
-- como ODOO_DEMO / OdooDemo2026
@oracle/02_logistica.sql
```

Objetos creados en `ODOO_DEMO`:

| Objeto | Qué es |
|---|---|
| `LG_PEDIDO`, `LG_PEDIDO_EVENTO` | Pedido según logística e historial de eventos |
| `LG_RUTA_OBJ` | Ruta: código, nombre, zona y transportista |
| `LG_EVENTO_OBJ` / `LG_EVENTO_TAB` | Un evento del historial / la colección |
| `LG_PEDIDO_OBJ` / `LG_PEDIDO_TAB` | Pedido con `RUTA` (objeto) e `HISTORIAL` (colección) / el tablero |
| `LG_REGISTRAR_PEDIDO` | **Micro ②.** Entrada: los campos del webhook, uno por parámetro. Salida: `PEDIDO_ID` y `RESULTADO` (`LG_PEDIDO_OBJ`) |
| `LG_TABLERO_PEDIDOS` | **Micro ③.** Salida: `PEDIDOS` (`LG_PEDIDO_TAB`), los últimos 50, el más reciente primero |

![Procedimiento LG_REGISTRAR_PEDIDO en SQL Developer](img/02-oracle-sqldeveloper.png)

Reglas del operador (en `LG_REGISTRAR_PEDIDO`):

- prioridad **ALTA** si el total es ≥ 1.000, si no **NORMAL**;
- despacho en 1 día hábil (ALTA) o 2 (NORMAL), sin sábados ni domingos;
- ruta Norte, Centro o Sur según el cliente.

Dos detalles de diseño para que Generate Service los genere bien:

- Los parámetros de entrada van **sin prefijo** (`AMOUNT_TOTAL`, no `P_AMOUNT_TOTAL`): Generate
  Service los convierte a camelCase (`amountTotal`) y así coinciden con el mensaje de la cola.
- Las fechas con hora de los tipos de salida son `TIMESTAMP`: Generate Service genera `DATE` como
  fecha sin hora.

## Paso 3. Datasource en Generate Service

**Datasources → Oracle → Agregar datasource:** host de Oracle, puerto `1521`, service name `XE`,
usuario `ODOO_DEMO`, contraseña `OdooDemo2026`. Probar conexión: debe listar el esquema
`ODOO_DEMO`.

Si no hay acceso a la base desde Generate Service, los micros ② y ③ se pueden generar **por
archivo** con los esquemas de `schemas/Procedure/`.

> **Con esquemas, la conexión a Oracle se configura en el cliente local.** Generar por archivo no
> envía la conexión a Generate Service: las APIs que usan Oracle (② y ③) toman su conexión del
> cliente local. En el cliente (`http://localhost:8082/clg_service`) → **Configuración →
> Conexiones de datos**, fila **ORACLE**: host, puerto `1521`, servicio `XE`, usuario `ODOO_DEMO`,
> contraseña, marcar **Activo** y **Guardar**. Esta configuración es **local**: las credenciales
> se quedan en tu red y sirven para todas las APIs que despliega el cliente.

![Conexiones de datos en el cliente local](img/03-cliente-conexiones.png)

## Paso 4. Micros en Generate Service

Generarlos en este orden (el ② necesita la dirección del ③). En todos: servidor `EMBEDDED`,
entrega «Código fuente» (o la que se prefiera) y el mismo paquete (por ejemplo `com.test.demo`).

### ③ TorreControl (pestaña WebSocket)

| Campo | Valor |
|---|---|
| Proyecto | `TorreControl` |
| Origen | Base de datos → Oracle → datasource `ODOO_DEMO` → esquema `ODOO_DEMO` |
| Procedimiento | `LG_TABLERO_PEDIDOS` (solo ese) |

El nombre del método sale del PL: **`lgTableroPedidos`**. Rutas que genera:

- servidor STOMP: `/torrecontrol` (nombre del proyecto en minúsculas, con SockJS);
- los clientes envían a `/app/lgTableroPedidos`;
- el tablero se publica en `/topic/lgTableroPedidos`.

`.env`: `PORT='8087'`.

**En imágenes (por archivo, Local test):** pestaña **WebSocket**, origen `API_SOURCES`, base
`ORACLE`; en la fila, **Upload file** con `schemas/Procedure/LG_TABLERO_PEDIDOS.json`.

![Adjuntar el esquema LG_TABLERO_PEDIDOS](img/03-torre-1-adjuntar-esquema.png)

El nombre del método sale del esquema: `lgTableroPedidos`.

![Método lgTableroPedidos](img/03-torre-2-metodo.png)

Con la fila lista, elegir **Local test** y **Generate API**.

![Generar TorreControl](img/03-torre-3-generar.png)

### ② LogisticaPedidos (Multi Tech)

| Paso del asistente | Valor |
|---|---|
| Método | Tecnología `RABBIT_MQ`, nombre `registrarPedido` |
| Entrega | `WEB_SOCKET`, **Response** (envía la respuesta del PL), sin autenticación |
| Url | `http://<host del ③>:8087/torrecontrol` |
| Endpoint | `/app/lgTableroPedidos` |
| Origen | Base de datos → datasource `ODOO_DEMO` → Procedure → `LG_REGISTRAR_PEDIDO` |

`.env`:

```
AMQP_HOST='<host de RabbitMQ>'
AMQP_PORT='5672'
AMQP_USER='<usuario>'
AMQP_PASSWORD='<contraseña>'
SPRING_RABBITMQ_VIRTUALHOST='<vhost, si no es />'
RABBIT_QUEUE_REGISTRARPEDIDO='odoo.ventas'
REGISTRARPEDIDO_SEND_WSOK='http://<host del ③>:8087/torrecontrol'
PORT='8086'
```

**En imágenes (por archivo, Local test):** **Multi Tech → Add method**.

1. Método `registrarPedido`, tecnología `RABBIT_MQ`, origen `DATABASE`, integrar: **Yes**.

   ![Método registrarPedido](img/02-listener-1-metodo.png)

2. Entrega `WEB_SOCKET` con **Response**, sin autenticación; Url y endpoint del ③.

   ![Entrega por WebSocket](img/02-listener-2-envio-websocket.png)

3. Origen `ORACLE` con **Upload schema file**.

   ![Origen por archivo](img/02-listener-3-origen-archivo.png)

4. **Upload file** con `schemas/Procedure/LG_REGISTRAR_PEDIDO.json`.

   ![Adjuntar LG_REGISTRAR_PEDIDO](img/02-listener-4-adjuntar-esquema.png)

   ![Esquema adjunto](img/02-listener-5-esquema.png)

5. Revisar el resumen y **To register**.

   ![Resumen del listener](img/02-listener-6-resumen.png)

6. **Local test** y **Generate API**.

   ![Generar LogisticaPedidos](img/02-listener-7-generar.png)

El ② **declara su propia cola** `odoo.ventas` (con un exchange para reintentos). No crear la
cola a mano antes: RabbitMQ rechazaría la declaración por argumentos distintos
(`PRECONDITION_FAILED - inequivalent arg 'x-dead-letter-exchange'`). Por eso conviene arrancar
el ② antes que el ①.

### ① DemoOdoo (Multi Tech)

| Paso del asistente | Valor |
|---|---|
| Método | Tecnología `REST`, nombre `odooPedidoEvento` |
| Entrega | `RABBIT_MQ`, path `odoo.ventas`, **Request** (reenvía el JSON recibido) |
| Origen | REST **sin endpoint**: el micro solo reenvía lo que recibe |
| Contrato | adjuntar `schemas/odooPedidoEvento.json` |

`.env`:

```
AMQP_HOST='<host de RabbitMQ>'
AMQP_PORT='5672'
AMQP_USER='<usuario>'
AMQP_PASSWORD='<contraseña>'
SPRING_RABBITMQ_VIRTUALHOST='<vhost, si no es />'
ODOOPEDIDOEVENTO_SEND_QUEUE='odoo.ventas'
ODOOPEDIDOEVENTO_SEND_NAMING='camel'
PORT='8085'
```

`ODOOPEDIDOEVENTO_SEND_NAMING='camel'` publica el mensaje en camelCase (`amountTotal`,
`partnerId`…), igual que los nombres que Generate Service da a los parámetros del PL. Sin la
variable se envía como el contrato (`snake_case`) y el ② también lo lee, porque la biblioteca
acepta ambas convenciones al recibir. Requiere `llince-call-api` 2.0 publicada desde el
29-nov-2026: si se compiló antes, borrar `~/.m2/repository/com/llince/call/api/llince-call-api/2.0`
o compilar con `mvn -U`.

La variable se crea una sola vez en **Environment** de la plataforma (en `.env`) y se escribe en
cada proyecto que la usa; el `.env` del ① debe quedar con `ODOOPEDIDOEVENTO_SEND_NAMING='camel'`.

![Variable ODOOPEDIDOEVENTO_SEND_NAMING en Environment](img/04-env-send-naming.png)

**En imágenes (Local test):** **Multi Tech → Add method**.

1. Método `odooPedidoEvento`, tecnología `REST`, origen `REST`, integrar: **Yes**.

   ![Método odooPedidoEvento](img/01-webhook-1-metodo.png)

2. En **Source details**, **Upload file** con `schemas/odooPedidoEvento.json`.

   ![Adjuntar el contrato del webhook](img/01-webhook-2-adjuntar-contrato.png)

   ![Contrato adjunto](img/01-webhook-3-contrato.png)

3. Resumen: envío `RABBIT_MQ` a `odoo.ventas`; **To register**.

   ![Resumen del webhook](img/01-webhook-4-resumen.png)

4. **Local test** y **Generate API**.

   ![Generar DemoOdoo](img/01-webhook-5-generar.png)

### Cómo se levantan

Cada proyecto generado trae `.env`, `docker-compose.yml`, `Dockerfile`, `runJar.sh` y `runJar.bat`:

```bash
mvn clean package -DskipTests
docker compose up -d --build      # usa PORT del .env
# o sin Docker:
./runJar.sh
```

Orden recomendado: Oracle y RabbitMQ → ③ → ② → ① → torre de control → regla en Odoo.

## Paso 5. Regla de automatización en Odoo

Con el modo desarrollador: **Ajustes → Técnico → Automatización → Reglas de automatización →
Nuevo**.

| Campo | Valor |
|---|---|
| Modelo | Orden de venta (`sale.order`) |
| Activar | El estado está establecido como → **Orden de venta** |
| Acción | **Enviar notificación webhook** |
| URL | `http://<host del ①>:8085/api/odooPedidoEvento` (si Odoo corre en Docker y el ① en el mismo equipo: `http://host.docker.internal:8085/api/odooPedidoEvento`) |
| Campos | Referencia de la orden, Estado, Cliente, Total, Fecha de la orden, Estado de la factura, Vendedor, Moneda |

Mientras se elige cada campo, Odoo muestra la «Carga útil de ejemplo» con el JSON que enviará.

![Acción Enviar notificación webhook](img/05-odoo-webhook.png)

Para ver todo el ciclo en la torre de control, crear dos reglas más con la **misma acción y la
misma URL**:

- **Activar:** El estado está establecido como → **Cotización** → la cotización aparece como
  PRE-REGISTRO en cuanto se guarda (Odoo guarda solo al cambiar de pestaña o salir del
  formulario). Agregar los productos antes de guardar: mientras sigue en cotización, los cambios
  no se reenvían porque el estado no cambia;
- **Activar:** El estado está establecido como → **Cancelado** → la tarjeta pasa a CANCELADO.

![Las tres reglas de automatización](img/05-odoo-reglas.png)

En cada regla, **Aplicar en** debe tener el mismo estado que **Activar** (al duplicar una regla
se copia el filtro anterior y la regla nunca se dispara). «Enviar» no genera eventos: en una
orden de venta solo abre el correo, y en una cotización la pasa a `sent`, que no tiene regla.

## Paso 6. Torre de control

```bash
cd torre-control
cp .env.example .env.local
# NEXT_PUBLIC_TORRE_WS_URL=http://<host del ③>:8087/torrecontrol
# NEXT_PUBLIC_TORRE_METODO=lgTableroPedidos
npm install
npm run dev                       # http://localhost:3040
# producción: npx next build && npx next start -H 0.0.0.0 -p 3040
```

Al abrir, la pantalla se suscribe a `/topic/lgTableroPedidos` y pide el tablero a
`/app/lgTableroPedidos`. Cada evento que procesa el ② vuelve a publicar el tablero en todas las
pantallas abiertas.

![Torre de control esperando pedidos](img/06-torre-vacia.png)

## Probar

1. En Odoo: **Ventas → Nuevo**, elegir un cliente y agregar productos (con total ≥ 1.000 sale
   prioridad ALTA).
2. **Confirmar**. En segundos aparece la tarjeta en la torre de control con su estado,
   prioridad, ruta, transportista, fecha de despacho e historial.
3. Con las reglas de cotización y cancelación, **Cancelar** el pedido: la tarjeta pasa a rojo y
   el historial muestra los tres pasos.

Entre ensayos: `@oracle/03_limpiar_demo.sql` (como `ODOO_DEMO`).

## Si algo falla

| Síntoma | Causa probable |
|---|---|
| Odoo confirma pero nada llega a la cola | URL del webhook: desde un contenedor, `localhost` es el propio contenedor; usar la IP del equipo o `host.docker.internal` |
| El ② no arranca: `PRECONDITION_FAILED … x-dead-letter-exchange` | La cola `odoo.ventas` se creó a mano; borrarla y dejar que la declare el ② |
| El ① responde 200 pero la cola queda vacía | `llince-call-api` 2.0 anterior al 29-nov en el caché de Maven; compilar con `mvn -U` |
| El historial no muestra la hora | El ③ o el ② se generaron antes de pasar `RECIBIDO_EN` / `ACTUALIZADO_EN` a `TIMESTAMP`; regenerarlos |
| La pantalla dice «Conectando…» | `NEXT_PUBLIC_TORRE_WS_URL` debe ser alcanzable desde el **navegador** (IP del servidor, no `localhost` si se abre desde otro equipo) |
| 400 en el ① con un pedido sin vendedor | Odoo envía `false` en campos vacíos; usar pedidos con cliente, vendedor y moneda |
