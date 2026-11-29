import "./globals.css";

export const metadata = {
  title: "Torre de control · Logística Andina",
  description: "Pedidos de Odoo procesados en Oracle y publicados en vivo por Generate Service",
};

export default function RootLayout({ children }) {
  return (
    <html lang="es">
      <body>{children}</body>
    </html>
  );
}
