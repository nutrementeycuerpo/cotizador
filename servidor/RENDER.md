# Cotizador en Render + Supabase (gratis)

- Render (plan Free) arma la imagen del `Dockerfile` y la publica en `https://<nombre>.onrender.com`.
  Cada `git push` a `main` del repositorio se publica solo (`render.yaml`).
- Los datos viven en Supabase (Postgres), porque el disco de Render se borra en cada arranque.
  El logo y los respaldos tambien van en la base (tabla `archivos`).
- Variables (se escriben en el panel de Render, nunca en el codigo ni por chat):
  - `DATABASE_URL`: Supabase > Connect > **Session pooler** (Render gratis no tiene IPv6, la conexion
    directa no sirve). Si la contraseña de la base tiene simbolos, cambiarla por una de letras y numeros.
  - `COTIZADOR_CLAVE`: contraseña para entrar (minimo 10). Cambiarla aqui cierra las sesiones abiertas.
  - Opcional `COTIZADOR_SIN_TIENDAS=comex,costco` si se queda sin memoria (512 MB; esas abren un navegador).
- Render duerme el servicio tras 15 min sin visitas: cron-job.org llama `/api/salud` cada 10 min.
- Pasar los datos de la compu: en la compu, Configuracion > Respaldos > descargar; en el servidor,
  Respaldos > Restaurar desde archivo. Funciona en los dos sentidos (el respaldo es SQLite).
- Pruebas con Postgres: `DATABASE_URL=... python tests/test_postgres.py` (y test_basico, test_telefono).
  `servidor/prueba-github.yml` arma la imagen con 512 MB en GitHub Actions (falta el permiso "workflow").
