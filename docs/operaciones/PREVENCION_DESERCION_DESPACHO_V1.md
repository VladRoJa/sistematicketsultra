# Prevencion de desercion - despacho gobernado V1

## Estado de esta entrega

Codigo de preparacion y worker, NO autorizacion de produccion.
El modo OFF sigue siendo predeterminado. PREVIEW conserva el flujo anterior.
SEND requiere configuracion separada y evidencia real. No se crean tablas ni
migraciones: se reutilizan el ledger de deteccion, warehouse_audit_logs y
las campanas, aprobaciones, manifest, children y jobs de Campaign V2.

## Dependencias externas (no suplir con datos ficticios)

1. Identificar la fuente corporativa autoritativa de consentimiento de
   marketing por WhatsApp. Confirmar con el responsable la procedencia de
   cada permiso y revocacion. Estar activo, tener telefono o no estar en
   blacklist NO implica consentimiento.
2. Exportar el estado vigente y completo de cada par socio/telefono, no
   solo una lista historica de positivos. El generador de este export no
   existe hasta identificar la fuente. No usar una planilla fabricada.
3. El reporte Gasca de estadisticas de asistencias admite la fecha actual;
   falta verificar una descarga real del mismo dia y su cobertura. La
   captura se parsea en memoria y se descarta, sin ingerir el dia abierto
   en la tabla historica. El informe parcial no certifica ausencia de
   visitas en tiempo real ni completitud por parte del proveedor.

## Contrato de export de consentimiento

JSON version 1. Campos raiz:
- version: entero 1
- source: identificador de la fuente confirmado por el negocio
- channel: WHATSAPP
- purpose: MARKETING
- observed_at: ISO 8601 con zona horaria, fecha local de hoy, max 120 minutos
- records: lista de objetos, uno por par exacto socio/telefono con estado
  vigente; member_id (texto, conservar ceros), phone (MX10 canonico),
  status (GRANTED o REVOKED), status_at (ISO 8601 con zona horaria, no
  posterior a observed_at), evidence_ref (referencia verificable a
  consentimiento o revocacion original).

Sin archivo, sin fuente configurada, formato invalido, duplicados o
export vencido: bloqueo. Sin GRANTED para par exacto: exclusion. Cambios
de archivo luego de preparar: bloqueo del worker, incluso si el cambio
aparenta ampliar permisos. No se acepta un flag global como consentimiento.
El sistema valida estructura, identidad, frescura y consistencia del
export; su veracidad depende de la fuente confirmada y protegida.

El archivo debe estar fuera de /uploads y fuera del repositorio, con
permisos restringidos en el host, actualizacion atomica por el proceso
autorizado. El overlay opcional docker-compose.retention-evidence.yml
monta la misma carpeta de solo lectura en reports-scheduler y
campaign-v2-dispatch-worker. No aplicar el overlay sin una fuente real.
No imprimir el archivo ni registros de socios.

Configuracion necesaria (NO activar en este paquete):
- RETENTION_IVENTAS_CONSENT_SOURCE: identificador real de la fuente.
- RETENTION_IVENTAS_CONSENT_FILE: /run/secrets/retention/consent.json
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
parseo, falta de PIN SOCIO, sucursal no resuelta o alguna sucursal del
alcance ausente bloquean todo el informe (las visitas pueden ocurrir en
sucursales distintas de la titular). Frescura de captura: 15 minutos
desde inicio de descarga; decision conservadora para el despacho, no
garantia de tiempo real. Fuente cerrada y activos del dia se revalidan,
activos max 120 minutos; SEND puede refrescar activos con el servicio
existente si falta o esta vencido. No promover asistencia parcial.

Con fuente real de consentimiento montada, corte persistido y activos
frescos, el CLI por defecto hace un PREVIEW reforzado:
    docker compose exec -T reports-scheduler python -m scripts.dispatch_retention --actor-id 47 --cutoff YYYY-MM-DD

Debe informar candidatos, exclusiones por consentimiento y visitas del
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
existente, contiene fuentes exactas, hash del export, hash del reporte
de visitas, alcance, presupuesto, huellas de grupo y cantidad. No PII
en ese registro. El importador real congela cada grupo con vinculacion
a run y mandato dentro de la misma transaccion, verificando identidad
exacta. Reutiliza enqueue_verified_campaign para reservar, materializar
y encolar con controles existentes. No HTTP de envio desde el scheduler.

El worker solo admite un claim de background real. Antes de SUBMITTING:
- verifica mandato, actor, modo, switches, fecha, presupuesto conjunto,
  unicidad de campana, plantilla exacta, canal y destinatarios;
- reconsulta snapshots canonicos y cobertura cerrada, consentimiento
  vigente exacto, asistencia capturada (15 min), identidad, KPI,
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
