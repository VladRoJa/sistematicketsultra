# Pausas GASCA — protección de recuperación semanal (V1)

## Estado y alcance

Incluye recuperación semanal `reports.churn_mensual_iventas`, cobranza recurrente,
retención, audiencias EXPIRED_MEMBERS e importaciones V2 de reactivación/Winback.
Los caminos históricos externos a Campaign V2 no quedan certificados.
La fuente se validó por POST autenticado con 714 registros, 691 IDs y 26 sucursales
para 2026-01-01 a 2026-12-14. El reporte usa ISO-8859-1. Una reactivación prevista
pasada no libera al socio del filtro.

Regla de negocio confirmada el 2026-12-15: el reporte es la fuente de exclusión.
Si un IDSocio aparece como Pausa en la captura válida más reciente, no se le envía
mensaje, sin importar la fecha prevista de reactivación. No se exige comprobar
el estado individual del contrato. Si deja de aparecer, cesa esta exclusión
específica; las demás reglas de elegibilidad siguen siendo obligatorias.
La regla es de supresión, no una certificación del ciclo de vida del contrato.

Consulta ampliada 2025-01-01 a 2026-12-14: 994 filas y 945 IDs el 14 de diciembre;
951 IDs el 15 de diciembre. Cruce de esta última captura contra vencidos del
1 al 14 de diciembre: 9,769 IDs únicos, 86 coincidencias en 24 sucursales.
Son coincidencias brutas, no destinatarios finales ni mensajes históricos enviados.
La consulta de activos no terminó; no es requisito de esta regla de supresión.

## Contrato

- RAW exacto, privado y auditable, registrado como `contratos_pausados`.
- Índice en `contract_pause_captures`: IDs únicos, rango, hashes, fecha, actor y
  referencia al upload. Sin nombres, teléfonos, motivos, PIN ni fechas individuales.
- Capturas repetidas conservan evidencia temporal aun si el RAW es idéntico.
- El scheduler captura antes de seleccionar las cohortes, excluye coincidencias
  por ID global y aparta identidades inválidas. Audita conteos por sucursal y motivo.
- Antes de congelar y en el worker se revalida la misma evidencia reciente, actor,
  rango, hashes y membresía. Un cambio bloquea el child completo; no edita campañas
  congeladas, no autoriza reintentos ni hace HTTP bajo el contact gate.
- La frescura usa el límite vigente de churn, no certifica estado en tiempo real.
- La captura sola no autoriza a un socio ausente: conserva todas las reglas churn.
- Si falla la actualización, el flujo protegido no congela ni encola.
- Rutas documentales genéricas sin acceso al reporte interno. No se agrega UI ni
  se amplían permisos. Verificar accesos al volumen y política de retención antes de producción.

## Rollout (no activado)

Variables compartidas por reports-scheduler y campaign-v2-dispatch-worker:
- `CHURN_CONTRACT_PAUSE_MODE=OFF` por defecto, comportamiento histórico intacto.
- `PREVIEW` exige churn en PREVIEW; calcula exclusiones y no envía.
- `ENFORCE` exige `CONTRACT_PAUSE_HISTORY_START`. Aplica la regla de negocio
  confirmada; no requiere certificación individual de reactivaciones.
- `CONTRACT_PAUSE_HISTORY_START` es inicio explícito de cobertura, no año móvil.
  Se comprobó que 2026-01-01 omite registros: usar un inicio al menos tan antiguo
  como 2025-01-01 y ampliar si existe historial anterior. No afirmar cobertura
  anterior al inicio consultado.
- Los pilotos aprobados previamente no se reutilizan con el nuevo guard.

Antes de ENFORCE: definir rango operativo, prueba PostgreSQL y control de acceso,
cruzar audiencia de PREVIEW por sucursal, revisar el límite de frescura, revisar
CI, autorizar despliegue y flags por separado. La semántica individual de
reactivaciones ya no es un bloqueo.
La protección permanece OFF; una operación urgente debe suspender el flujo
afectado mediante el control operativo existente con autorización explícita.

## Extensión compartida (OFF por defecto)

- `MARKETING_CONTRACT_PAUSE_MODE=OFF|ENFORCE`, independiente del rollout de churn.
  Usa el mismo rango `CONTRACT_PAUSE_HISTORY_START` y actor técnico
  `WAREHOUSE_AUTOMATION_USER_ID`. Captura de la fecha local y antigüedad máxima 120 min
  en cobranza y retención.
- Reactivación manual (EXPIRED_MEMBERS y Excel/CSV) acepta la captura válida más
  reciente de hoy o de ayer. Excluye las pausas al validar y guardar, y conserva a los demás.
- Cobranza recurrente refresca una vez, con su sesión GASCA abierta, antes de
  preparar sucursales (también en la ruta general). El IDSocio es obligatorio aunque la plantilla no lo solicite.
- Retención refresca antes del plan y revalida en el freeze y worker.
- El builder EXPIRED_MEMBERS y el importador Excel/CSV de REACTIVATION/Winback
  leen la última captura; no hacen HTTP en el request. Si no hay una captura
  válida de hoy o de ayer, bloquean con un mensaje explícito. Los jobs dedicados de churn y conversión automática de
  pases conservan sus controles específicos.
- La admisión común V2 verifica los teléfonos exactos del child y las
  identidades congeladas, incluso si el envío fue preparado antes de habilitar
  el filtro. Una coincidencia bloquea el child completo; no cambia campañas.
- Para campañas manuales fuera de la ventana de frescura será necesario
  refrescar desde una entrada operativa interna autorizada; no se crea un
  scheduler adicional ni se habilita ninguna variable productiva aquí.

### Refresco manual (sin envíos)

Con la configuración autorizada y migración aplicada, ejecutar desde el contenedor
`reports-scheduler`, con la fecha del día en America/Tijuana:

`python -m scripts.refresh_contract_pauses --date-to AAAA-MM-DD`

No prepara campañas ni llama a iVentas. Requiere modo ENFORCE del filtro compartido
y actor técnico configurado. No ejecutar en producción antes de aprobar el rollout.
