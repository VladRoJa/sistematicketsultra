# Prevencion de desercion ? PREVIEW v1

## Contrato

- Cortes de deteccion: dia 15 y ultimo dia calendario del mes, America/Tijuana.
- La asistencia diaria se captura al dia siguiente; no se usa el dia abierto.
- Reutiliza RETENTION_CANDIDATE de Salud de la base: 1?3 visitas, al menos 14 dias sin asistir y 30 dias de antiguedad, ventana inclusiva de 30 dias.
- Toda la red dentro del alcance global deportivo y de marketing del operador configurado.
- El 100% de candidatos se registra, sin grupo de control; los excluidos tambien quedan identificados.
- PREVIEW no implica contacto ni autorizacion. No crea campanas, reservas de envio, jobs de despacho ni llamadas al proveedor.
- Se requiere migracion retprev120126 para persistencia; no ejecutar en produccion sin autorizacion.

## Operacion manual

Desde backend, con PYTHONPATH=. y el entorno de Suite Ultra:

    python -m scripts.preview_retention --cutoff 2026-11-30 --actor-id 47

Consulta de solo lectura. Para guardar explicitamente la cohorte de simulacion:

    python -m scripts.preview_retention --cutoff 2026-11-30 --actor-id 47 --persist

Para evaluar una cohorte guardada una vez cerrado el dia correspondiente:

    python -m scripts.preview_retention --cutoff 2026-11-15 --actor-id 47 --persist --followup 15

Los comandos imprimen evidencia agregada sin nombres, PIN ni telefonos. Las tablas guardan ID de socio, sucursal, visitas, ultima visita, exclusion y resultados de seguimiento. No guardar numeros de telefono en la bitacora.

## Scheduler (OFF por defecto)

Configuracion opt-in de reports-scheduler, no habilitar por este PR:

    RETENTION_IVENTAS_MODE=PREVIEW
    RETENTION_IVENTAS_START_CUTOFF=2026-12-15
    RETENTION_IVENTAS_OPERATOR_ID=47
    RETENTION_IVENTAS_RUN_HOUR=10
    RETENTION_IVENTAS_RUN_MINUTE=0

El primer corte del ejemplo se procesa desde el 16 de diciembre tras disponibilidad de fuentes. El trabajo intenta el corte programado cerrado mas reciente y las evaluaciones de 7, 15 y 30 dias. Los cortes antiguos no ejecutados pueden reconstruirse manualmente como simulaciones; no se crean envios atrasados. Las evaluaciones pendientes de cohortes de mas de 60 dias requieren ejecucion manual. Un bloqueo de fuentes se reintenta; PREVIEW persistente es idempotente por fecha mediante restriccion unica y bloqueo transaccional PostgreSQL.

## Controles y limites

- Snapshot diario canonico exacto de Socios Activos, conteo valido, identidad vigente en ese corte, KPI, fuentes de asistencia SUCCESS por dia y presencia de visitas por sucursal en la ventana. No se afirma certificacion de completitud por cada sucursal/dia; se reportan filas rechazadas y cobertura de identidad.
- Excluye ausentes del snapshot exacto, identidad ambigua/no verificada, contacto invalido/cambiado, telefono compartido y blacklist.
- Si cambian las fuentes verificadas durante el calculo, se bloquea la persistencia.
- Una cohorte persistida es evidencia historica inmutable; no es una audiencia aprobada para despacho.
- Resultados a 7/15/30 dias son comportamiento observado sin contacto de esta automatizacion; fuera de la base exacta no implica vencimiento confirmado.
- Sin envio ni costos. No se implementa SEND, congelamiento en Campaign V2, revalidacion en tiempo real, verificacion de consentimiento, cooldown de envios ni certificacion de plantilla. Esos controles deben completarse y probarse antes de autorizar el primer envio. No hay inferencia de consentimiento por tener telefono o no estar en blacklist.
- El estado del scheduler se registra en logs y tablas PREVIEW; no se incorpora una nueva pantalla ni catalogo de Automation Control en este paquete.


## Paquete 2 ? Plantilla y plan de Campaign V2

Plantilla preparada: PREVENCION_DESERCION_PLANTILLA_V1.json, nombre
prevencion_desercion_v1, categoria MARKETING, proposito ACTIVE_MEMBERS,
variables first_name y branch. Sin descuentos, botones ni imagen. El payload
se valida con el cargador oficial y tiene fingerprint exacto de contenido.
No se ha cargado ni aprobado en iVentas.

Consulta de solo lectura para identificar canales efectivos y preparar el
payload de carga del modulo existente de plantillas:

    python -m scripts.plan_retention_campaign --actor-id 47 --template-only

La salida payload incluye los branch_ids de las cuentas de carga configuradas
para los canales efectivos, sin duplicar canal compartido. Verificar las
sucursales sin canal, canales sin destino de carga y el fingerprint. Usar el
cargador existente con ese contenido y sus variables; no crear asociaciones
manuales sin evidencia de aprobacion. El registro del catalogo se verifica
por contenido, estado, variables, proposito y canal explicito, no wildcard.

Plan historico de Campaign V2 sin escrituras:

    python -m scripts.plan_retention_campaign --actor-id 47 --cutoff 2026-11-30

Plan actualizado (solo hasta dos dias despues del corte y con el snapshot
canonico de activos de hoy capturado en los ultimos 120 minutos):

    python -m scripts.plan_retention_campaign --actor-id 47 --cutoff 2026-11-30 --live

El segundo modo intersecta la cohorte congelada con el clasificador de
retencion de la ultima asistencia diaria cerrada y la membresia vigente
de hoy; excluye cambios de identidad, telefono, sucursal, contactos compartidos
y blacklist. No verifica asistencia del dia abierto. Las exclusiones
historicas se conservan. Los canales con plantilla compatible pasan por
preview_excel_campaign, con CSV exclusivamente en memoria y conteos exactos.
No se devuelve PII de socios ni se persiste una campana. El resultado
IMPORT_PREVIEW_MATCH no autoriza despacho. No sustituye el futuro gate de
consentimiento, cooldown y revalidacion final; no existe SEND en este paquete.
No hay migracion adicional ni activacion del scheduler.


## Paquete 3: rotacion y cooldown de prevencion (solo preview)

Los cuatro textos coinciden con los payloads registrados y sus fingerprints.
La opcion --template-only --stage 1|2|3|4 comprueba cada uno por canal.
Las solicitudes 52-55 fueron registradas en produccion; no implican aprobacion
de todos los canales.

La planeacion consulta el historial persistente de Campaign V2 (campana,
destinatarios y child provider), incluyendo cualquier uso de estas cuatro
plantillas, sin duplicar tablas. La aceptacion exige SUBMITTED, referencia
provider, fecha valida, snapshot de peticion y correspondencia exacta de
telefonos e identidades congeladas. No equivale a entrega o lectura.
Un rechazo determinista confirmado no avanza la secuencia. Los intentos
inciertos y los congelados no resueltos bloquean la identidad correspondiente
hasta conciliar. No se debe purgar este historial mientras sea fuente de
rotacion. Una plantilla ausente o canal sin aprobacion bloquea ese grupo
sucursal/etapa, sin sustituir mensaje ni impedir planificar otros grupos.

Cooldown de 30 dias completos desde max(submitted_at, scheduled_for), por
id socio o telefono, entre contactos de prevencion. Un cambio de sucursal
o telefono no reinicia la etapa del mismo socio. La secuencia por socio
es 1,2,3,4 y vuelve a 1; inconsistencias quedan bloqueadas. El historial
se evalua a la hora actual incluso al consultar una cohorte historica.
La salida agregada incluye stage, template_id y estado por grupo.
cooldown_preview_checked no representa una autorizacion concurrente de
envio. cooldown_verified y send_authorized siguen false.

El gate comun de salida bloquea las campanas identificadas como prevencion
y cualquier uso de sus plantillas mientras no exista un mandato de worker
con revalidacion final. No hay congelacion, reservas, despacho ni cambios
de flags en este paquete. El siguiente paquete necesita admission bajo
el lock comun, consentimiento y fuentes actuales, persistencia de vinculo
cohorte-campana y reconciliacion del resultado; no activar SEND antes.


## Paquete 4: ensayo operativo de Campaign V2 (sin enviar)

La opcion --operational ejecuta el compilador real del importador y el mismo
calculo interno de preflight de despacho, sobre una proyeccion sintetica en
memoria (campaign_id=0). Los guards del preflight publico permanecen intactos.
No congela campanas, no crea aprobaciones, reservas, children ni jobs; no
produce un fingerprint utilizable para autorizacion. Revalida variables,
telefonos y ruta de emisor. Suma la demanda de todas las etapas y sucursales
antes de consultar la politica vigente de cuota de Campaign V2; capacidad
estimada de Suite no equivale a saldo real de Meta.

Presupuesto: configurar RETENTION_IVENTAS_MAX_RUN_USD si existe un limite
autorizado por corrida. Sin configuracion o con valor invalido, el presupuesto
queda bloqueado. El estimado de maxima exposicion cubre todos los candidatos
potenciales incluso si una plantilla esta pendiente; tambien se informa
estimado de grupos que pasan preflight y cupo. Usa la referencia USD versionada
existente, no confirma cobro. No presupone limite autorizado.

    docker compose exec -T backend python -m scripts.plan_retention_campaign --actor-id 47 --cutoff 2026-11-30 --operational

Agregar --live solo dentro de los dos dias posteriores al corte con snapshot
de activos actual de maximo 120 minutos. La consulta CLI es solo lectura.

En PREVIEW, el reports-scheduler invoca el ensayo operativo dentro de esa
ventana, una sola evidencia por corte (lock existente), con reintentos si
faltan fuentes. Persiste agregados en warehouse_audit_logs con accion
RETENTION_OPERATIONAL_PREVIEW y referencia a run_id; no guarda PII. No altera
el ledger de deteccion ni seguimiento de 7/15/30 dias. Permite ejecutar los
seguimientos aunque el ensayo operativo falle. Mantener MODE=OFF hasta
autorizacion expresa de PREVIEW; SEND sigue no soportado.

Pendientes reales antes de autorizar el worker: fuente de consentimiento
verificable por socio/telefono, evidencia de asistencia del mismo dia (no
inferirla del corte cerrado), mandato de presupuesto y fuente de autorizacion,
vinculo persistente cohorte-campana, reserva concurrente y gate final de envio.
La conciliacion de contactos sigue leyendo la evidencia Campaign V2; no se
crean intentos en el ensayo. No sustituir ninguno de estos controles por
un flag global de consentimiento. El gate comun mantiene bloqueado el envio.


Paquete siguiente (despacho gobernado, no activado): ver PREVENCION_DESERCION_DESPACHO_V1.md. Las restricciones SEND documentadas anteriormente corresponden a PREVIEW; la nueva ruta exige fuentes reales y switches independientes.

Decision operativa posterior del PR #1304: reutilizar autorizaciones corporativas existentes y lista negra de Campaign V2 como mecanismo de bajas, segun confirmacion del responsable. No se exige export adicional de consentimiento; la ausencia en lista negra no certifica permiso individual. Ver el runbook de despacho para controles finales.
