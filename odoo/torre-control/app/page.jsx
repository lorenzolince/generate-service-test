"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { conectarTorre, campo, fechaHora, soloFecha, WS_URL } from "./torre";

const ESTADOS = {
  PROGRAMADO: { clase: "programado", texto: "Programado" },
  "PRE-REGISTRO": { clase: "preregistro", texto: "Pre-registro" },
  CANCELADO: { clase: "cancelado", texto: "Cancelado" },
};

const ODOO = {
  draft: "Cotización",
  sent: "Cotización enviada",
  sale: "Orden de venta",
  cancel: "Cancelada",
};

const FACTURA = {
  no: "Nada que facturar",
  "to invoice": "Por facturar",
  invoiced: "Facturado",
  upselling: "Venta adicional",
};

const moneda = new Intl.NumberFormat("es-PA", { style: "currency", currency: "USD" });
const hora = new Intl.DateTimeFormat("es-PA", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const dia = new Intl.DateTimeFormat("es-PA", { weekday: "short", day: "numeric", month: "short" });

function clavePedido(p) {
  return `${campo(p, "id")}|${campo(p, "actualizadoEn")}|${(campo(p, "historial") || []).length}`;
}

export default function TorreControl() {
  const [pedidos, setPedidos] = useState([]);
  const [estado, setEstado] = useState("conectando");
  const [nuevos, setNuevos] = useState(new Set());
  const [pulso, setPulso] = useState(0);
  const [actualizado, setActualizado] = useState(null);
  const [refrescando, setRefrescando] = useState(false);
  const vistos = useRef(null);
  const conexion = useRef(null);

  useEffect(() => {
    conexion.current = conectarTorre({
      onEstado: setEstado,
      onTablero: (lista) => {
        const claves = new Map(lista.map((p) => [campo(p, "id"), clavePedido(p)]));
        if (vistos.current) {
          const cambiados = new Set(
            [...claves].filter(([id, k]) => vistos.current.get(id) !== k).map(([id]) => id)
          );
          if (cambiados.size) {
            setNuevos(cambiados);
            setPulso((n) => n + 1);
            setTimeout(() => setNuevos(new Set()), 6000);
          }
        }
        vistos.current = claves;
        setPedidos(lista);
        setActualizado(new Date());
        setRefrescando((manual) => {
          if (manual) setPulso((n) => n + 1); // pedido manual: la cadena se ilumina aunque no haya cambios
          return false;
        });
      },
    });
    return () => conexion.current?.cerrar();
  }, []);

  const kpi = useMemo(() => {
    const por = (e) => pedidos.filter((p) => campo(p, "estadoLogistico") === e);
    const programados = por("PROGRAMADO");
    return {
      total: pedidos.length,
      programados: programados.length,
      alta: programados.filter((p) => campo(p, "prioridad") === "ALTA").length,
      cancelados: por("CANCELADO").length,
      monto: programados.reduce((s, p) => s + Number(campo(p, "total") || 0), 0),
    };
  }, [pedidos]);

  const ultimo = pedidos[0];

  return (
    <main>
      <header className="cabecera">
        <div>
          <p className="marca">Logística Andina</p>
          <h1>Torre de control</h1>
          <p className="sub">Pedidos de Odoo procesados en Oracle y publicados en vivo por Generate Service</p>
        </div>
        <div className="acciones">
          <span className={`conexion ${estado}`}>
            <span className="punto" />
            {estado === "conectado" ? "En vivo" : estado === "error" ? "Error de conexión" : "Conectando…"}
          </span>
          <button
            onClick={() => {
              setRefrescando(true);
              conexion.current?.refrescar();
              setTimeout(() => setRefrescando(false), 8000); // si el ③ no responde, el botón se libera
            }}
            disabled={estado !== "conectado" || refrescando}
          >
            {refrescando ? "Actualizando…" : "Actualizar"}
          </button>
        </div>
      </header>

      <Flujo pulso={pulso} />

      <section className="kpis">
        <Kpi titulo="Pedidos" valor={kpi.total} />
        <Kpi titulo="Programados" valor={kpi.programados} tono="programado" />
        <Kpi titulo="Prioridad alta" valor={kpi.alta} tono="alta" />
        <Kpi titulo="Cancelados" valor={kpi.cancelados} tono="cancelado" />
        <Kpi titulo="Monto programado" valor={moneda.format(kpi.monto)} />
      </section>

      {ultimo && (
        <section key={clavePedido(ultimo)} className="ultimo">
          <span className="etiqueta">Último evento</span>
          <span className="texto">{campo(ultimo, "mensaje")}</span>
          {fechaHora(campo(ultimo, "actualizadoEn")) && (
            <span className="cuando">{hora.format(fechaHora(campo(ultimo, "actualizadoEn")))}</span>
          )}
        </section>
      )}

      {pedidos.length === 0 ? (
        <section className="vacio">
          <h2>Esperando pedidos de Odoo</h2>
          <p>Confirma una cotización en Odoo: aparecerá aquí en segundos.</p>
          <p className="tecnico">Conectado a {WS_URL}</p>
        </section>
      ) : (
        <section className="tarjetas">
          {pedidos.map((p) => (
            <Pedido key={campo(p, "id")} p={p} nuevo={nuevos.has(campo(p, "id"))} />
          ))}
        </section>
      )}

      <footer>
        {actualizado && <span>Tablero recibido a las {hora.format(actualizado)}</span>}
        <span>Odoo · Generate Service · Oracle · WebSocket STOMP</span>
      </footer>
    </main>
  );
}

function Kpi({ titulo, valor, tono }) {
  return (
    <div className={`kpi ${tono || ""}`}>
      <span className="valor">{valor}</span>
      <span className="titulo">{titulo}</span>
    </div>
  );
}

function Flujo({ pulso }) {
  const pasos = [
    ["Odoo", "Cotización, venta o cancelación"],
    ["① Webhook REST", "Recibe y encola"],
    ["RabbitMQ", "odoo.ventas"],
    ["② Listener", "Lee la cola"],
    ["Oracle", "PL: ruta y despacho"],
    ["③ WebSocket", "Publica el tablero"],
    ["Torre de control", "Esta pantalla"],
  ];
  return (
    <section className="flujo" key={pulso}>
      {pasos.map(([t, s], i) => (
        <div className={`paso ${pulso ? "activo" : ""} ${t === "Oracle" ? "oracle" : ""}`} style={{ animationDelay: `${i * 0.18}s` }} key={t}>
          <strong>{t}</strong>
          <span>{s}</span>
        </div>
      ))}
    </section>
  );
}

function Pedido({ p, nuevo }) {
  const estado = ESTADOS[campo(p, "estadoLogistico")] || { clase: "", texto: campo(p, "estadoLogistico") };
  const ruta = campo(p, "ruta") || {};
  const historial = campo(p, "historial") || [];
  const despacho = soloFecha(campo(p, "fechaDespacho"));
  const prioridad = campo(p, "prioridad");

  return (
    <article className={`pedido ${estado.clase} ${nuevo ? "nuevo" : ""}`}>
      <div className="fila">
        <h3>{campo(p, "referencia")}</h3>
        <span className={`estado ${estado.clase}`}>{estado.texto}</span>
      </div>
      <div className="fila datos">
        <span className="total">{moneda.format(Number(campo(p, "total") || 0))}</span>
        {prioridad && estado.clase !== "cancelado" && <span className={`prioridad ${prioridad === "ALTA" ? "alta" : ""}`}>Prioridad {prioridad.toLowerCase()}</span>}
      </div>
      <p className="mensaje">{campo(p, "mensaje")}</p>

      <div className="ruta">
        <div>
          <span className="rotulo">Ruta</span>
          <strong>{campo(ruta, "nombre") || "—"}</strong>
          <span>{campo(ruta, "zona")}</span>
        </div>
        <div>
          <span className="rotulo">Transportista</span>
          <strong>{campo(ruta, "transportista") || "—"}</strong>
        </div>
        <div>
          <span className="rotulo">Despacho</span>
          <strong>{despacho ? dia.format(despacho) : "Por definir"}</strong>
        </div>
      </div>

      <ol className="historial">
        {historial.map((e, i) => {
          const cuando = fechaHora(campo(e, "recibidoEn"));
          return (
            <li key={i} className={(ESTADOS[campo(e, "estadoLogistico")] || {}).clase}>
              <span className="hito">{ODOO[campo(e, "estadoOdoo")] || campo(e, "estadoOdoo")}</span>
              <span className="detalle">
                {(ESTADOS[campo(e, "estadoLogistico")] || {}).texto || campo(e, "estadoLogistico")}
                {cuando ? ` · ${hora.format(cuando)}` : ""}
              </span>
            </li>
          );
        })}
      </ol>
      <p className="pie">
        Pedido Odoo #{campo(p, "id")} · Cliente #{campo(p, "clienteId")} · Factura: {FACTURA[campo(p, "estadoFactura")] || campo(p, "estadoFactura") || "—"}
      </p>
    </article>
  );
}
