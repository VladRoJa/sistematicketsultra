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
