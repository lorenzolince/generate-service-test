-- =====================================================================
-- Demo Odoo → Generate Service → Oracle
-- 02: sistema del operador logístico (ejecutar como ODOO_DEMO)
--
-- Recibe los eventos de pedidos de venta de Odoo (vía RabbitMQ y un
-- listener generado), los registra y decide prioridad, ruta y fecha de
-- despacho. Las salidas son tipos de Oracle (objeto con objeto y colección
-- anidados) que Generate Service convierte en JSON para la torre de control.
--
-- Los parámetros de entrada NO llevan prefijo (P_): Generate Service los
-- convierte a camelCase (AMOUNT_TOTAL → amountTotal) y así coinciden con el
-- mensaje que deja el webhook de Odoo en la cola.
--
-- Volver a ejecutar este script borra y recrea los objetos de la demo.
-- =====================================================================

BEGIN
    FOR o IN (SELECT object_name, object_type FROM user_objects
               WHERE object_type IN ('PROCEDURE', 'FUNCTION', 'VIEW')
                 AND object_name LIKE 'LG\_%' ESCAPE '\') LOOP
        EXECUTE IMMEDIATE 'DROP ' || o.object_type || ' ' || o.object_name;
    END LOOP;
    FOR t IN (SELECT table_name FROM user_tables WHERE table_name IN ('LG_PEDIDO_EVENTO', 'LG_PEDIDO')) LOOP
        EXECUTE IMMEDIATE 'DROP TABLE ' || t.table_name || ' CASCADE CONSTRAINTS PURGE';
    END LOOP;
    FOR s IN (SELECT sequence_name FROM user_sequences WHERE sequence_name = 'LG_EVENTO_SEQ') LOOP
        EXECUTE IMMEDIATE 'DROP SEQUENCE ' || s.sequence_name;
    END LOOP;
    FOR ty IN (SELECT type_name FROM user_types
                WHERE type_name IN ('LG_PEDIDO_TAB', 'LG_PEDIDO_OBJ', 'LG_EVENTO_TAB', 'LG_EVENTO_OBJ', 'LG_RUTA_OBJ')
                ORDER BY DECODE(type_name, 'LG_PEDIDO_TAB', 1, 'LG_PEDIDO_OBJ', 2, 'LG_EVENTO_TAB', 3, 4)) LOOP
        EXECUTE IMMEDIATE 'DROP TYPE ' || ty.type_name || ' FORCE';
    END LOOP;
END;
/

-- ---------------------------------------------------------------------
-- Tablas
-- ---------------------------------------------------------------------

-- Pedido tal como lo ve logística (una fila por pedido de Odoo)
CREATE TABLE LG_PEDIDO (
    ID                NUMBER        NOT NULL,   -- id del pedido en Odoo
    REFERENCIA        VARCHAR2(30),             -- S00025
    CLIENTE_ID        NUMBER,
    VENDEDOR_ID       NUMBER,
    MONEDA_ID         NUMBER,
    TOTAL             NUMBER(14, 2),
    FECHA_PEDIDO      DATE,
    ESTADO_ODOO       VARCHAR2(20),             -- draft | sent | sale | cancel
    ESTADO_FACTURA    VARCHAR2(20),
    ESTADO_LOGISTICO  VARCHAR2(20),             -- PRE-REGISTRO | PROGRAMADO | CANCELADO
    PRIORIDAD         VARCHAR2(10),             -- ALTA | NORMAL
    RUTA              VARCHAR2(10),             -- N | C | S
    FECHA_DESPACHO    DATE,
    ULTIMO_MENSAJE    VARCHAR2(200),
    CREADO_EN         DATE DEFAULT SYSDATE NOT NULL,
    ACTUALIZADO_EN    DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT PK_LG_PEDIDO PRIMARY KEY (ID)
)
/

-- Historial: una fila por cada evento recibido de Odoo
CREATE TABLE LG_PEDIDO_EVENTO (
    ID                NUMBER        NOT NULL,
    PEDIDO_ID         NUMBER        NOT NULL,
    ESTADO_ODOO       VARCHAR2(20),
    ESTADO_LOGISTICO  VARCHAR2(20),
    TOTAL             NUMBER(14, 2),
    RECIBIDO_EN       DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT PK_LG_PEDIDO_EVENTO PRIMARY KEY (ID),
    CONSTRAINT FK_LG_EVENTO_PEDIDO FOREIGN KEY (PEDIDO_ID) REFERENCES LG_PEDIDO (ID)
)
/

CREATE SEQUENCE LG_EVENTO_SEQ START WITH 1 INCREMENT BY 1 NOCACHE
/

CREATE INDEX IX_LG_EVENTO_PEDIDO ON LG_PEDIDO_EVENTO (PEDIDO_ID)
/

-- ---------------------------------------------------------------------
-- Tipos de salida (JSON con objeto y colección anidados)
-- ---------------------------------------------------------------------

CREATE OR REPLACE TYPE LG_RUTA_OBJ AS OBJECT (
    CODIGO         VARCHAR2(10),
    NOMBRE         VARCHAR2(30),
    ZONA           VARCHAR2(60),
    TRANSPORTISTA  VARCHAR2(60)
)
/

CREATE OR REPLACE TYPE LG_EVENTO_OBJ AS OBJECT (
    ESTADO_ODOO       VARCHAR2(20),
    ESTADO_LOGISTICO  VARCHAR2(20),
    TOTAL             NUMBER(14, 2),
    RECIBIDO_EN       TIMESTAMP          -- TIMESTAMP: Generate Service genera DATE como fecha sin hora
)
/

CREATE OR REPLACE TYPE LG_EVENTO_TAB AS TABLE OF LG_EVENTO_OBJ
/

CREATE OR REPLACE TYPE LG_PEDIDO_OBJ AS OBJECT (
    ID                NUMBER,
    REFERENCIA        VARCHAR2(30),
    CLIENTE_ID        NUMBER,
    TOTAL             NUMBER(14, 2),
    ESTADO_ODOO       VARCHAR2(20),
    ESTADO_FACTURA    VARCHAR2(20),
    ESTADO_LOGISTICO  VARCHAR2(20),
    PRIORIDAD         VARCHAR2(10),
    FECHA_DESPACHO    DATE,
    MENSAJE           VARCHAR2(200),
    ACTUALIZADO_EN    TIMESTAMP,
    RUTA              LG_RUTA_OBJ,
    HISTORIAL         LG_EVENTO_TAB
)
/

CREATE OR REPLACE TYPE LG_PEDIDO_TAB AS TABLE OF LG_PEDIDO_OBJ
/

-- ---------------------------------------------------------------------
-- Funciones de apoyo
-- ---------------------------------------------------------------------

-- Suma días hábiles (sin sábados ni domingos) a partir de hoy
CREATE OR REPLACE FUNCTION LG_DIAS_HABILES (DIAS IN NUMBER) RETURN DATE
AS
    v_fecha    DATE := TRUNC(SYSDATE);
    v_sumados  NUMBER := 0;
BEGIN
    WHILE v_sumados < DIAS LOOP
        v_fecha := v_fecha + 1;
        IF TO_CHAR(v_fecha, 'DY', 'NLS_DATE_LANGUAGE=ENGLISH') NOT IN ('SAT', 'SUN') THEN
            v_sumados := v_sumados + 1;
        END IF;
    END LOOP;
    RETURN v_fecha;
END;
/

-- Catálogo de rutas del operador
CREATE OR REPLACE FUNCTION LG_RUTA (CODIGO IN VARCHAR2) RETURN LG_RUTA_OBJ
AS
BEGIN
    RETURN CASE CODIGO
        WHEN 'N' THEN LG_RUTA_OBJ('N', 'Ruta Norte',  'Zona industrial y puerto',   'Transportes del Istmo')
        WHEN 'C' THEN LG_RUTA_OBJ('C', 'Ruta Centro', 'Centro urbano y comercios',  'Logística Rápida S.A.')
        ELSE          LG_RUTA_OBJ('S', 'Ruta Sur',    'Zonas residenciales',        'Carga Express del Sur')
    END;
END;
/

-- Arma el objeto completo de un pedido (con su ruta y su historial)
CREATE OR REPLACE FUNCTION LG_PEDIDO_DETALLE (PEDIDO_ID IN NUMBER) RETURN LG_PEDIDO_OBJ
AS
    v_pedido     LG_PEDIDO%ROWTYPE;
    v_historial  LG_EVENTO_TAB;
BEGIN
    SELECT * INTO v_pedido FROM LG_PEDIDO WHERE ID = LG_PEDIDO_DETALLE.PEDIDO_ID;

    SELECT LG_EVENTO_OBJ(E.ESTADO_ODOO, E.ESTADO_LOGISTICO, E.TOTAL, CAST(E.RECIBIDO_EN AS TIMESTAMP))
      BULK COLLECT INTO v_historial
      FROM LG_PEDIDO_EVENTO E
     WHERE E.PEDIDO_ID = LG_PEDIDO_DETALLE.PEDIDO_ID
     ORDER BY E.ID;

    RETURN LG_PEDIDO_OBJ(
        v_pedido.ID, v_pedido.REFERENCIA, v_pedido.CLIENTE_ID, v_pedido.TOTAL, v_pedido.ESTADO_ODOO,
        v_pedido.ESTADO_FACTURA, v_pedido.ESTADO_LOGISTICO, v_pedido.PRIORIDAD, v_pedido.FECHA_DESPACHO,
        v_pedido.ULTIMO_MENSAJE, CAST(v_pedido.ACTUALIZADO_EN AS TIMESTAMP), LG_RUTA(v_pedido.RUTA), v_historial);
END;
/

-- ---------------------------------------------------------------------
-- ② Listener: procesa un evento de pedido de Odoo
--
-- Entrada: los campos del contrato del webhook, uno por parámetro.
-- Salida:  PEDIDO_ID y RESULTADO (objeto con ruta e historial).
-- Dentro del cuerpo los parámetros se usan calificados
-- (LG_REGISTRAR_PEDIDO.ID) para no confundirlos con columnas.
-- ---------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE LG_REGISTRAR_PEDIDO (
    ID                IN  NUMBER,
    NAME              IN  VARCHAR2,
    STATE             IN  VARCHAR2,
    AMOUNT_TOTAL      IN  NUMBER,
    CURRENCY_ID       IN  NUMBER,
    DATE_ORDER        IN  DATE,
    INVOICE_STATUS    IN  VARCHAR2,
    PARTNER_ID        IN  NUMBER,
    USER_ID           IN  NUMBER,
    PEDIDO_ID         OUT NUMBER,
    RESULTADO         OUT LG_PEDIDO_OBJ
)
AS
    v_estado     VARCHAR2(20);
    v_prioridad  VARCHAR2(10);
    v_ruta       VARCHAR2(10);
    v_despacho   DATE;
    v_mensaje    VARCHAR2(200);
BEGIN
    IF LG_REGISTRAR_PEDIDO.ID IS NULL THEN
        RAISE_APPLICATION_ERROR(-20001, 'El evento de Odoo no trae el id del pedido');
    END IF;

    -- Reglas del operador logístico
    v_prioridad := CASE WHEN NVL(LG_REGISTRAR_PEDIDO.AMOUNT_TOTAL, 0) >= 1000 THEN 'ALTA' ELSE 'NORMAL' END;
    v_ruta := CASE MOD(NVL(LG_REGISTRAR_PEDIDO.PARTNER_ID, 0), 3) WHEN 0 THEN 'N' WHEN 1 THEN 'C' ELSE 'S' END;

    CASE LG_REGISTRAR_PEDIDO.STATE
        WHEN 'sale' THEN
            v_estado := 'PROGRAMADO';
            v_despacho := LG_DIAS_HABILES(CASE v_prioridad WHEN 'ALTA' THEN 1 ELSE 2 END);
        WHEN 'cancel' THEN
            v_estado := 'CANCELADO';
            v_despacho := NULL;
        ELSE
            v_estado := 'PRE-REGISTRO';   -- draft, sent
            v_despacho := NULL;
    END CASE;

    v_mensaje := CASE v_estado
                     WHEN 'PROGRAMADO' THEN
                         LG_REGISTRAR_PEDIDO.NAME || ' programado para el '
                         || TO_CHAR(v_despacho, 'Dy DD-Mon', 'NLS_DATE_LANGUAGE=SPANISH')
                         || ' por ' || LG_RUTA(v_ruta).NOMBRE || ' (prioridad ' || v_prioridad || ')'
                     WHEN 'CANCELADO' THEN
                         LG_REGISTRAR_PEDIDO.NAME || ' cancelado: despacho liberado'
                     ELSE
                         LG_REGISTRAR_PEDIDO.NAME || ' pre-registrado (cotización en Odoo)'
                 END;

    MERGE INTO LG_PEDIDO P
    USING (SELECT LG_REGISTRAR_PEDIDO.ID AS PEDIDO_ID FROM DUAL) E
       ON (P.ID = E.PEDIDO_ID)
    WHEN MATCHED THEN UPDATE SET
         P.REFERENCIA       = LG_REGISTRAR_PEDIDO.NAME,
         P.CLIENTE_ID       = LG_REGISTRAR_PEDIDO.PARTNER_ID,
         P.VENDEDOR_ID      = LG_REGISTRAR_PEDIDO.USER_ID,
         P.MONEDA_ID        = LG_REGISTRAR_PEDIDO.CURRENCY_ID,
         P.TOTAL            = LG_REGISTRAR_PEDIDO.AMOUNT_TOTAL,
         P.FECHA_PEDIDO     = LG_REGISTRAR_PEDIDO.DATE_ORDER,
         P.ESTADO_ODOO      = LG_REGISTRAR_PEDIDO.STATE,
         P.ESTADO_FACTURA   = LG_REGISTRAR_PEDIDO.INVOICE_STATUS,
         P.ESTADO_LOGISTICO = v_estado,
         P.PRIORIDAD        = v_prioridad,
         P.RUTA             = v_ruta,
         P.FECHA_DESPACHO   = v_despacho,
         P.ULTIMO_MENSAJE   = v_mensaje,
         P.ACTUALIZADO_EN   = SYSDATE
    WHEN NOT MATCHED THEN INSERT
         (ID, REFERENCIA, CLIENTE_ID, VENDEDOR_ID, MONEDA_ID, TOTAL, FECHA_PEDIDO, ESTADO_ODOO,
          ESTADO_FACTURA, ESTADO_LOGISTICO, PRIORIDAD, RUTA, FECHA_DESPACHO, ULTIMO_MENSAJE)
         VALUES
         (LG_REGISTRAR_PEDIDO.ID, LG_REGISTRAR_PEDIDO.NAME, LG_REGISTRAR_PEDIDO.PARTNER_ID,
          LG_REGISTRAR_PEDIDO.USER_ID, LG_REGISTRAR_PEDIDO.CURRENCY_ID, LG_REGISTRAR_PEDIDO.AMOUNT_TOTAL,
          LG_REGISTRAR_PEDIDO.DATE_ORDER, LG_REGISTRAR_PEDIDO.STATE, LG_REGISTRAR_PEDIDO.INVOICE_STATUS,
          v_estado, v_prioridad, v_ruta, v_despacho, v_mensaje);

    INSERT INTO LG_PEDIDO_EVENTO (ID, PEDIDO_ID, ESTADO_ODOO, ESTADO_LOGISTICO, TOTAL)
    VALUES (LG_EVENTO_SEQ.NEXTVAL, LG_REGISTRAR_PEDIDO.ID, LG_REGISTRAR_PEDIDO.STATE, v_estado,
            LG_REGISTRAR_PEDIDO.AMOUNT_TOTAL);

    PEDIDO_ID := LG_REGISTRAR_PEDIDO.ID;
    RESULTADO := LG_PEDIDO_DETALLE(LG_REGISTRAR_PEDIDO.ID);
END;
/

-- ---------------------------------------------------------------------
-- ③ Torre de control: tablero completo (últimos 50 pedidos, el más
-- reciente primero), cada uno con su ruta y su historial.
-- Sin parámetros de entrada: sirve para la carga inicial de la pantalla y
-- para refrescarla cada vez que el listener procesa un evento.
-- ---------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE LG_TABLERO_PEDIDOS (
    PEDIDOS  OUT LG_PEDIDO_TAB
)
AS
BEGIN
    PEDIDOS := LG_PEDIDO_TAB();
    FOR p IN (SELECT ID FROM (SELECT ID FROM LG_PEDIDO ORDER BY ACTUALIZADO_EN DESC, ID DESC) WHERE ROWNUM <= 50) LOOP
        PEDIDOS.EXTEND;
        PEDIDOS(PEDIDOS.COUNT) := LG_PEDIDO_DETALLE(p.ID);
    END LOOP;
END;
/
