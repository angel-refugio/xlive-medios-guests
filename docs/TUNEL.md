# Acceso remoto temporal (ngrok + Google)

Comparte la app que corre en la laptop. No es un despliegue: solo funciona con la laptop encendida.

## Una sola vez
1. Token de ngrok (del panel de ngrok): `ngrok config add-authtoken TU_TOKEN`.
2. Copiar `tunnel\policy.example.yml` como `tunnel\policy.yml` y poner los correos de Google
   autorizados, en minúsculas. `policy.yml` no se sube a Git.
3. Sesión de la app: `JWT_EXPIRE_MINUTES=1440` en `.env` (24 horas).
4. Usar una contraseña de administrador larga mientras el túnel esté en uso. Para cambiarla, con la
   base de datos encendida, desde `backend/`:
   `.venv\Scripts\python.exe -m scripts.change_admin_password` (la pide dos veces sin mostrarla,
   mínimo 12 caracteres). Las sesiones ya abiertas siguen válidas hasta que expiran.

## Encender
Desde la raíz del proyecto:

```powershell
powershell -ExecutionPolicy Bypass -File .\tunnel\start_tunnel.ps1
```

Enciende la base de datos, hace un respaldo (`backend\data\backups\pre_tunel_*.sql`), levanta el
backend, compila y sirve el frontend y abre ngrok. El enlace aparece en la línea `Forwarding`.

Para probar sin túnel: agregar `-SinTunel`.

## Apagar
`Ctrl+C` en la ventana del script: el acceso se corta al momento y se apagan backend y frontend.
Si se cerró la ventana con la X o algo quedó encendido:

```powershell
powershell -ExecutionPolicy Bypass -File .\tunnel\start_tunnel.ps1 -Apagar
```

La base de datos sigue en Docker; para apagarla: `docker compose stop db`.

## Prueba antes de mandar el enlace
1. Desde el celular, con un correo autorizado: pide Google y después el login de la app.
2. Con un correo no autorizado: debe negar el acceso.
3. Si se entró con el correo equivocado: abrir `<enlace>/ngrok/logout` o usar incógnito.

## Para quien recibe el enlace
Abrirlo en Chrome o Safari (no en el navegador interno de WhatsApp) y entrar con el correo de
Google autorizado. El usuario y la contraseña de la app se comparten por separado.

## Límites
- Laptop conectada a la corriente, con la tapa abierta. El script evita la suspensión por
  inactividad, no la de cerrar la tapa ni los reinicios de Windows.
- Quien entra a la app tiene permisos de administrador.
- El login de la app no limita intentos (pendiente de la fase 8): no abrir el túnel sin la regla de Google.
- ngrok gratis tiene cuotas mensuales; revisarlas en su panel.
- No usar el botón de ingesta si Ollama no está encendido.
