# Prevencion de desercion - despacho gobernado V1

## Estado de esta entrega

Codigo de preparacion y worker, NO autorizacion de produccion.
El modo OFF sigue siendo predeterminado. PREVIEW conserva el flujo anterior.
SEND requiere configuracion separada y evidencia real. No se crean tablas ni
migraciones: se reutilizan el ledger de deteccion, warehouse_audit_logs y
las campanas, aprobaciones, manifest, children y jobs de Campaign V2.

## Politica de contacto y fuente de bajas

El responsable operativo confirma que Ultra Gym cuenta con autorizacion
para las comunicaciones que ya realiza y que las solicitudes de baja se
gestionan en la lista negra de Campaign V2. Reutilizar ese proceso.
No se exige un archivo adicional ni se crean permisos ficticios.

La lista negra es una fuente de exclusion, NO prueba de consentimiento
individual. El mandato registra CONTACT_POLICY y
individual_consent_verified=false. La organizacion sigue siendo responsable
de mantener vigentes las autorizaciones y registrar las bajas oportunamente.

El planner excluye los telefonos de la lista negra. El PREVIEW reforzado,
la preparacion del mandato, el freeze y el worker reconsultan la misma
fuente. Si un destinatario se agrega a la lista despues de preparar el
grupo, el grupo se bloquea para revision antes de SUBMITTING; no reducir
silenciosamente la audiencia ni cambiar su huella. Un fallo de consulta
tambien bloquea. Una baja posterior a la admision durable de una solicitud
ya iniciada no puede deshacer esa solicitud.

El reporte Gasca de estadisticas de asistencias admite la fecha actual;
falta verificar una descarga real del mismo dia y su cobertura. La
captura se parsea en memoria y se descarta, sin ingerir el dia abierto
en la tabla historica. El informe parcial no certifica ausencia de
visitas en tiempo real ni completitud por parte del proveedor.

Configuracion necesaria (NO activar en este paquete):
- RETENTION_IVENTAS_MAX_RUN_USD: limite aprobado por corrida, sin default.
- RETENTION_IVENTAS_START_CUTOFF y RETENTION_IVENTAS_OPERATOR_ID.
- RETENTION_IVENTAS_MODE: OFF / PREVIEW / SEND.
- RETENTION_IVENTAS_DISPATCH_ENABLED: false por defecto, switch adicional.
- RETENTION_IVENTAS_AUTO_SEND_ENABLED: false por defecto. Mantener false
  para piloto manual. El scheduler solo envia si ambos switches y SEND.
- Los cuatro switches existentes de Campaign V2 deben estar activos en
  scheduler y worker; no cambiarlos por este desarrollo.

No hay autorizacion por fecha pasada fuera de ventana: CLI de cola solo
acepta los dos dias siguientes al corte; scheduler automatico solo el
primer dia posterior (dias 1 y 16). No rellena envios perdidos. Si existe
mandato de ese corte, no vuelve a congelar ni encolar, aunque haya
quedado parcial. Requiere revision humana.

## QA de fuentes, sin enviar

Antes de modificar flags, con backend desplegado:
    docker compose exec -T reports-scheduler python -m scripts.dispatch_retention --actor-id 47 --attendance-only

Devuelve solo agregados, sha256 y cobertura observada. Rechazos de
parseo, falta de PIN SOCIO o sucursal no resuelta bloquean todo el informe;
una sucursal sin registros SOCIO queda omitida (si ninguna tiene cobertura,
se bloquea todo el informe) (las visitas pueden ocurrir en
sucursales distintas de la titular). Frescura de captura: 15 minutos
desde inicio de descarga; decision conservadora para el despacho, no
garantia de tiempo real. Fuente cerrada y activos del dia se revalidan,
activos max 120 minutos; SEND puede refrescar activos con el servicio
existente si falta o esta vencido. No promover asistencia parcial.

Con corte persistido, lista negra disponible y activos frescos, el CLI por defecto hace un PREVIEW reforzado:
    docker compose exec -T reports-scheduler python -m scripts.dispatch_retention --actor-id 47 --cutoff YYYY-MM-DD

Debe informar candidatos, exclusiones por lista negra y visitas del
dia, grupos, cuota, presupuesto y cero campanas/jobs/solicitudes de
envio. No persiste mandato ni crea audiencia. El reporte de asistencia
se descarga de Gasca, no de iVentas.

## Despacho gobernado

Solo con autorizacion posterior y configuracion real, el operador puede
invocar el CLI con --queue y --confirm-cutoff YYYY-MM-DD (fecha identica
al corte), o activar scheduler automatico separado. No ejecutar durante
QA. El operador y sus permisos globales se revalidan. El limite USD usa
la referencia versionada vigente y cubre todo el potencial, incluidos
grupos retenidos. Se evalua capacidad conjunta, se omite una sucursal
con plantilla sin evidencia y se conserva su etapa.

La auditoria RETENTION_DISPATCH_MANDATE, unica por corte bajo lock
existente, contiene fuentes exactas, politica de contacto, hash del reporte
de visitas, alcance, presupuesto, huellas de grupo y cantidad. No PII
en ese registro. El importador real congela cada grupo con vinculacion
a run y mandato dentro de la misma transaccion, verificando identidad
exacta. Reutiliza enqueue_verified_campaign para reservar, materializar
y encolar con controles existentes. No HTTP de envio desde el scheduler.

El worker solo admite un claim de background real. Antes de SUBMITTING:
- verifica mandato, actor, modo, switches, fecha, presupuesto conjunto,
  unicidad de campana, plantilla exacta, canal y destinatarios;
- reconsulta snapshots canonicos y cobertura cerrada, lista negra
  vigente, asistencia capturada (15 min), identidad, KPI,
  vigencia, antiguedad, telefono compartido, rotacion y cooldown
  excluyendo solo la campana que reclama;
- verifica de nuevo el lease y vencimiento de la ejecucion;
- conserva blacklist, manifiesto, cuota, idempotencia y reconciliacion
  de Campaign V2. Nunca habilita submit manual, retry legacy o retry
  automatico de resultado incierto.

Si cualquier fuente vence/cambia o la campana no coincide, bloqueo
del grupo antes de solicitar HTTP. No reenviar por ver un error o
un timeout. Mandato y audiencia deben revisarse; no crear duplicados.

## Conciliacion

    docker compose exec -T reports-scheduler python -m scripts.dispatch_retention --actor-id 47 --cutoff YYYY-MM-DD --observe

Solo lee evidencia persistida de Campaign V2 (estado de jobs, children,
identidad provider y clasificacion de contactos). Aceptado por proveedor
no es entregado; incierto bloquea cooldown/rotacion y requiere
conciliacion oficial V2. El seguimiento 7/15/30 dias permanece separado
de la evidencia de contacto. No afirmar efecto causal ni entrega sin
datos de proveedor. Desactivar switches de retencion si hay incidente.


### Cobertura parcial por sucursal

El reporte de asistencias del dia puede carecer de registros SOCIO en una
sucursal (cierre operativo, contingencia o falta de datos). No se interpreta
como cero visitas verificadas. Con un reporte valido y al menos una sucursal
autorizada observada, la captura devuelve la particion exacta del alcance:
`covered_branch_ids`, `omitted_branch_ids`, `coverage_status` y
`coverage_policy=OBSERVED_MEMBER_BRANCHES_V1`. El PREVIEW excluye los candidatos
de las sucursales omitidas antes de preparar grupos, y muestra su ID, motivo y
conteo de candidatos excluidos despues de los demas filtros. Los PIN observados
en cualquier sucursal siguen excluyendo visitas del dia.

El mandato conserva el alcance nacional original, la particion y las omisiones.
La preparacion y el worker comprueban que todos los grupos esten dentro del
subconjunto cubierto. Un reporte invalido, sin ninguna sucursal cubierta,
identidades SOCIO inv?lidas o evidencia vencida sigue bloqueando todo. No se
relajan los controles sobre fuentes historicas/padron actual, presupuesto,
lista negra, autorizacion, cuotas o duplicados. Una omision no autoriza un
segundo mandato ni un reenvio automatico del mismo corte.


### Operacion recurrente y monitoreo

El job reports.retention_iventas se publica en el heartbeat de reports-scheduler
con horario nominal y modo automatico o solo preview. Control de Automatizaciones
lee mandatos, simulaciones y bloqueos observados; las solicitudes aceptadas por
iVentas no acreditan entrega. El horario de envio es condicional a fuentes,
autorizacion, prioridad Track y ventana. El seguimiento 7/15/30 corresponde al
corte de deteccion, no al dia de contacto. Los mandatos anteriores conservan
sus agregados, sin inventar detalle de grupos retenidos que no se guardo.

Configuracion persistente para scheduler y worker (solo tras autorizacion y QA):
RETENTION_IVENTAS_MODE=SEND, RETENTION_IVENTAS_DISPATCH_ENABLED=true,
RETENTION_IVENTAS_AUTO_SEND_ENABLED=true, RETENTION_IVENTAS_START_CUTOFF=2026-11-15
(incluye seguimiento de la primera cohorte), RETENTION_IVENTAS_OPERATOR_ID=47,
RETENTION_IVENTAS_MAX_RUN_USD=150, RETENTION_IVENTAS_RUN_HOUR=10,
RETENTION_IVENTAS_RUN_MINUTE=0. Mantener flags Campaign V2 vigentes.
No hay catch-up de SEND fuera del dia posterior al corte.
