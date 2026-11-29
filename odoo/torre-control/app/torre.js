// Conexión STOMP con el micro ③ TorreControl (generado por Generate Service).
// Al conectar se suscribe a /topic/<metodo> y pide el tablero a /app/<metodo>.
// Cada evento que procesa el listener (②) vuelve a publicar el tablero en el mismo tópico.
import { Client } from "@stomp/stompjs";
import SockJS from "sockjs-client";

export const WS_URL = process.env.NEXT_PUBLIC_TORRE_WS_URL || "http://localhost:8087/torrecontrol";
const METODO = process.env.NEXT_PUBLIC_TORRE_METODO || "lgTableroPedidos";
const FECHAS_UTC = (process.env.NEXT_PUBLIC_FECHAS_UTC || "true") === "true";

/** Abre la conexión; devuelve una función para cerrarla. */
export function conectarTorre({ onTablero, onEstado }) {
  const client = new Client({
    webSocketFactory: () => new SockJS(WS_URL),
    reconnectDelay: 3000,
    onConnect: () => {
      onEstado("conectado");
      client.subscribe(`/topic/${METODO}`, (msg) => {
        try {
          onTablero(extraerPedidos(JSON.parse(msg.body)));
        } catch (e) {
          console.error("Mensaje no válido", e);
        }
      });
      pedirTablero(client);
    },
    onWebSocketClose: () => onEstado("reconectando"),
    onStompError: (frame) => {
      console.error("STOMP", frame.headers?.message);
      onEstado("error");
    },
  });
  onEstado("conectando");
  client.activate();
  return {
    cerrar: () => client.deactivate(),
    refrescar: () => client.connected && pedirTablero(client),
  };
}

function pedirTablero(client) {
  client.publish({ destination: `/app/${METODO}`, body: "{}" });
}

/** La respuesta llega envuelta con el nombre del parámetro de salida ({"pedidos":[...]}). */
function extraerPedidos(data) {
  if (Array.isArray(data)) return data;
  if (data && typeof data === "object") {
    const lista = campo(data, "pedidos") ?? Object.values(data).find(Array.isArray);
    return Array.isArray(lista) ? lista : [];
  }
  return [];
}

/** Lee un campo sin importar la convención (estadoLogistico, estado_logistico, EstadoLogistico). */
export function campo(obj, nombre) {
  if (!obj) return undefined;
  if (nombre in obj) return obj[nombre];
  const clave = nombre.replace(/_/g, "").toLowerCase();
  const k = Object.keys(obj).find((x) => x.replace(/_/g, "").toLowerCase() === clave);
  return k === undefined ? undefined : obj[k];
}

/** Fecha y hora de Oracle ("2026-11-29 04:06:45", ISO o milisegundos). */
export function fechaHora(valor) {
  if (valor === null || valor === undefined || valor === "") return null;
  if (typeof valor === "number") return new Date(valor);
  const s = String(valor).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return null; // fecha sin hora: no se inventa una hora
  const iso = s.includes("T") ? s : s.replace(" ", "T");
  const conZona = /[zZ]|[+-]\d\d:?\d\d$/.test(iso) || !FECHAS_UTC ? iso : `${iso}Z`;
  const d = new Date(conZona);
  return isNaN(d) ? null : d;
}

/** Fecha sin hora (fecha de despacho): se muestra tal cual, sin cambio de zona. */
export function soloFecha(valor) {
  if (valor === null || valor === undefined || valor === "") return null;
  if (typeof valor === "number") return new Date(valor);
  const [a, m, d] = String(valor).slice(0, 10).split("-").map(Number);
  return a ? new Date(a, m - 1, d) : null;
}
